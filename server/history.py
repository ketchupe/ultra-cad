"""Small local journal, never stores raw plans, coordinates or images."""
import hashlib,json,os,sqlite3,time
from contextlib import contextmanager
from pathlib import Path

@contextmanager
def database():
    path=os.environ.get("ULTRACAD_HISTORY")
    if not path:
        yield None
        return
    db=sqlite3.connect(path,timeout=2)
    try:
        with db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("CREATE TABLE IF NOT EXISTS receipts(id TEXT PRIMARY KEY,target TEXT,ts INTEGER,status TEXT,count INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS stats(sha TEXT PRIMARY KEY,ts INTEGER,info TEXT)")
            yield db
    finally:db.close()

def log(job,source,status,count):
    with database() as db:
        if db is None:return
        if status=="submitted":
            db.execute("INSERT INTO receipts VALUES (?,?,?,?,?)",(job,source,int(time.time()),status,count))
        else:
            db.execute("UPDATE receipts SET status=? WHERE id=? AND target=?",(status,job,source))
        db.execute("DELETE FROM receipts WHERE rowid IN (SELECT rowid FROM receipts WHERE status='committed' ORDER BY ts DESC LIMIT -1 OFFSET 2048)")

def history(job=""):
    with database() as db:
        if db is None:return dict(enabled=False)
        db.row_factory=sqlite3.Row
        rows=db.execute("SELECT * FROM receipts WHERE id=? OR ?='' ORDER BY ts DESC,rowid DESC LIMIT 12",(job,job))
        return dict(enabled=True,rows=[dict(r) for r in rows])

def fingerprint(path):
    with open(path,"rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def patterns(path,analyze,refresh):
    import ezdxf
    sha=fingerprint(path)
    if not refresh:
        with database() as db:
            if db is not None:
                row=db.execute("SELECT info FROM stats WHERE sha=?",(sha,)).fetchone()
                if row:return dict(json.loads(row[0]),cached=True)
    result=analyze(ezdxf.readfile(path))
    if sha!=fingerprint(path):raise ValueError("Drawing changed during analysis")
    with database() as db:
        if db is not None:
            db.execute("INSERT OR REPLACE INTO stats VALUES (?,?,?)",(sha,int(time.time()),json.dumps(result)))
            db.execute("DELETE FROM stats WHERE rowid IN (SELECT rowid FROM stats ORDER BY ts DESC LIMIT -1 OFFSET 64)")
    return dict(result,cached=False)
