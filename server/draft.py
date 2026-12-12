import json
import os
import re
import secrets
import time
from pathlib import Path
from typing import Literal
import numpy as np
from mcp.server.fastmcp import FastMCP, Image
from geometry import inspect, render, dxf_snapshot

mcp = FastMCP("ultra-cad")
latest = None


def exchange(pid, command):
    if not 1 <= pid <= 2**32-1 or len(command.encode("utf8"))>=4194304 or "\n" in command:
        raise ValueError("Invalid bridge address or command")
    # Windows named pipe. One bounded request per connection.
    import win32file
    import msvcrt
    import pywintypes
    # Wait only for a free connection. Never resend bytes after a write.
    for delay in (.01,.02,.04,.08,.16,.32,.64,None):
        try:
            handle = win32file.CreateFile(r"\\.\pipe\UltraCad-"+str(pid),
                                      0x100003, 0, None, win32file.OPEN_EXISTING, 0x110000, None)
            break
        except pywintypes.error as exc:
            if exc.winerror not in (2,231) or delay is None:raise
            time.sleep(delay)
    fd = msvcrt.open_osfhandle(handle.Detach(), os.O_RDWR | os.O_BINARY)
    with os.fdopen(fd, "r+b", buffering=0) as f:
        message=(command+"\n").encode("utf8")
        if f.write(message)!=len(message):raise IOError("Incomplete request")
        buf = bytearray()
        while b"\n" not in buf:
            chunk = f.read(8192)
            if not chunk or len(buf)>524288:
                raise IOError("Incomplete bridge header")
            buf.extend(chunk)
        header, _, data = buf.partition(b"\n")
        meta = json.loads(header)
        length = meta.get("bytes",meta.get("segments",0)*32)
        if not 0 <= length <= 32000000:
            raise IOError("Snapshot exceeds limit")
        while len(data)<length:
            block = f.read(min(262144,length-len(data)))
            if not block:
                raise IOError("Incomplete snapshot")
            data.extend(block)
        f.write(b"+")
    if "error" in meta:
        raise ValueError(meta["error"])
    if len(data)!=length:raise IOError("Frame size mismatch")
    if "bytes" in meta:
        if not data.startswith(b"\x89PNG"):raise IOError("Invalid PNG")
        return meta,bytes(data)
    return meta, np.frombuffer(data, dtype="<f8").reshape(-1,4)


@mcp.tool()
def cad_view(source:str,pixels:int=640)->Image:
    """Live AutoCAD viewport PNG with blocks, labels and hatches. No desktop capture. May differ from last scan."""
    if not re.fullmatch(r"\d+:[0-9a-f]{32}-[0-9A-Fa-f]+",source) or not 128<=pixels<=1536:
        raise ValueError("Use a live target and 128-1536 pixels")
    pid,target=source.split(":")
    _,png=exchange(int(pid),json.dumps(dict(target=target,mode="view",pixels=pixels)))
    return Image(data=png,format="png")


@mcp.tool()
def cad_session() -> list[dict]:
    """List live AutoCAD targets. An empty list means no ready bridge."""
    result = []
    for name in os.listdir("\\\\.\\pipe\\"):
        match = re.fullmatch(r"UltraCad-(\d+)",name)
        if match:
            pid = int(match[1])
            try:
                meta,_ = exchange(pid,"session")
                result.append(dict(pid=pid,source=f"{pid}:{meta['target']}",**meta))
            except Exception as e:
                result.append(dict(pid=pid,error=str(e)))
    return result


@mcp.tool()
def cad_scan(source: str, scope: Literal["all","selection"]="all",
             visual: Literal["auto","off","overview"]="auto",refresh:bool=False) -> list:
    """Live PID:target or absolute DXF. Project curves in XY for triage. Auto sends one uncertain crop. Never infer deletions."""
    global latest
    start = time.perf_counter()
    previous=latest
    live=re.fullmatch(r"\d+:[0-9a-f]{32}-[0-9A-Fa-f]+",source)
    fingerprint=None
    if live:
        pid,target = source.split(":")
        if scope=="all" and not refresh and previous and previous[3] and previous[3][0]==source:
            state=exchange(int(pid),"session")[0]
            if state["target"]!=target or state["busy"]:raise ValueError("Drawing changed or busy")
            fingerprint=(source,state["revision"],state["units"])
    else:
        path = Path(source)
        if scope!="all" or not path.is_absolute() or path.suffix.lower()!=".dxf" or path.drive.startswith("\\"):
            raise ValueError("Use PID:target or a local absolute DXF path with scope all")
        stat=path.stat()
        fingerprint=(source,stat.st_size,stat.st_mtime_ns,stat.st_ino)
    if not refresh and fingerprint and previous and fingerprint==previous[3]:
        key,lines,regions,_,base=previous
        info=dict(base,cached=True)
    else:
        if live:
            cmd="fresh" if scope=="all" and refresh else scope
            meta,lines=exchange(int(pid),cmd+" "+target)
            if meta["target"]!=target:raise ValueError("Stale drawing")
            if scope=="all":fingerprint=(source,meta["revision"],meta["units"])
        else:
            meta,lines=dxf_snapshot(path)
        info,regions=inspect(lines)
        key=secrets.token_hex(4)
        counts=meta.pop("counts")
        info.update(meta,snapshot=key,top=dict(sorted(counts.items(),key=lambda x:-x[1])[:6]))
        latest=key,lines,regions,fingerprint,info.copy()
    if regions:
        info["review"] = [dict(n=r["n"],alignment=r["alignment"],reason=r.get("reason","mixed_angles"),
                               box=[float(f"{v:.8g}") for v in r["box"]]) for r in regions]
    images = []
    if len(lines) and (visual=="overview" or (visual=="auto" and regions)):
        box = regions[0]["box"] if visual=="auto" else None
        images.append(Image(data=render(lines,box),format="png"))
        info["image"] = "review[0]" if box else "overview"
    info["ms"] = round((time.perf_counter()-start)*1000,1)
    return [json.dumps(info,separators=(",",":")),*images]


@mcp.tool()
def cad_crop(snapshot:str, region:int=0, box:list[float]|None=None,
             pixels:int=448) -> Image:
    """Render cached XY strokes. Zero-based review region, -1 overview, or [xmin,ymin,xmax,ymax]. No CAD re-read."""
    state = latest
    if state is None or snapshot!=state[0]:
        raise ValueError("Snapshot expired. Scan again.")
    _,lines,regions = state[:3]
    if not 128<=pixels<=1536:
        raise ValueError("Use 128 to 1536 pixels")
    if box is None and region!=-1:
        if not 0<=region<len(regions):
            raise ValueError("No such region")
        box=regions[region]["box"]
    return Image(data=render(lines,box,pixels),format="png")


from tools_live import register
register(mcp,exchange)

if __name__=="__main__":
    mcp.run(transport="stdio")
