import asyncio, json, os, sys, time, tempfile
from pathlib import Path
from statistics import median
import numpy as np
import ezdxf
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from geometry import inspect, render

rng=np.random.default_rng(15)
jitter=rng.normal(0,0.4,(500,4))+5000
y=np.arange(500)
hatch=np.column_stack((y*0,y,y*0+100,y)).astype(float)
assert not inspect(hatch)[1]
assert inspect(jitter)[1]
assert inspect(np.array([[1.,2,3,4],[3,4,1,2]]))[0]["repeated_xy"]==1
assert render(np.array([[-1e7,1,1e7,1]]),[0,0,2,2]).startswith(b"\x89PNG")
for n in (10000,30000,100000):
    p=rng.uniform(0,10000,(n-500,2))
    q=p.copy()
    q[::2,0]+=75
    q[1::2,1]+=50
    rows=np.vstack((np.column_stack((p,q)),jitter))
    times=[]
    for _ in range(5):
        start=time.perf_counter()
        result,regions=inspect(rows)
        times.append((time.perf_counter()-start)*1000)
    assert regions
    x,y,X,Y=regions[0]["box"]
    assert x<=5000<=X and y<=5000<=Y
    assert 1.5 < X-x < 8, regions
    print(n, "scan median ms",round(median(times),2),"first box width",round(X-x,2),flush=True)

async def main():
    params=StdioServerParameters(command=sys.executable,args=["-B",str(Path(__file__).resolve().parents[1]/"server"/"draft.py")])
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/"example.dxf"
        async with stdio_client(params) as (r,w):
            async with ClientSession(r,w) as client:
                await client.initialize()
                print([t.name for t in (await client.list_tools()).tools])
                for rows,expected in [(hatch,1),(jitter,2)]:
                    doc=ezdxf.new()
                    m=doc.modelspace()
                    for row in rows:
                        m.add_line(row[:2],row[2:])
                    m.add_text("unsupported in stroke view",height=4)
                    doc.saveas(path)
                    response=await client.call_tool("cad_scan",{"source":str(path)})
                    print(response.content[0].text,flush=True)
                    assert not response.isError and len(response.content)==expected
                    info=json.loads(response.content[0].text)
                    assert info["skipped"]==1
                    if expected==2:
                        assert response.content[1].type=="image"
                        result=await client.call_tool("cad_crop",dict(snapshot=info["snapshot"],pixels=768))
                        assert result.content[0].type=="image"
                        result=await client.call_tool("cad_crop",dict(snapshot="bad"))
                        assert result.isError
    print("PASS")
asyncio.run(main())
