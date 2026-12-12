"""Exercise the installed MCP over stdio. No live writes."""
import asyncio,sys,tempfile,json,os
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client

async def main():
    env={k:os.environ[k] for k in ["ULTRACAD_HISTORY"] if k in os.environ}
    params=StdioServerParameters(command=sys.executable,args=["-B",str(Path(__file__).with_name("draft.py"))],env=env)
    with tempfile.TemporaryDirectory() as tmp:
        async with stdio_client(params) as (r,w):
            async with ClientSession(r,w) as client:
                await client.initialize()
                tools=(await client.list_tools()).tools
                print("Discovered",len(tools),"tools")
                async def call(name,**kwargs):
                    result=await client.call_tool(name,kwargs)
                    if result.isError:raise RuntimeError(result.content[0].text)
                    return result
                out=str(Path(tmp)/"proof.dxf")
                ops=[{"op":"pens"},{"op":"rect","layer":"A-MAIN","p":[0,0,1200,600]},
                     {"op":"dim","layer":"A-DIMS","p":[0,0,1200,0,0,-100]}]
                await call("cad_dxf",output=out,ops=ops)
                await call("cad_check",source=out)
                await call("cad_patterns",source=out)
                if env:
                    stats=await call("cad_patterns",source=out)
                    assert (stats.structuredContent or json.loads(stats.content[0].text))["cached"]
                    print("PASS - persistent summary cache")
                await call("cad_repair",source=out,tolerance=.05)
                await call("cad_layout",source=out,output=str(Path(tmp)/"layout.dxf"),title="Detail",scale=10)
                await call("cad_sheet",source=out,output=str(Path(tmp)/"proof.pdf"),scale=10)
                first=await call("cad_scan",source=out,visual="overview")
                assert first.content[-1].type=="image"
                cached=await call("cad_scan",source=out,visual="off")
                assert json.loads(cached.content[0].text)["cached"]
                print("PASS - DXF, QA, 1:10 plot, preview and cache")
                if "--offline" not in sys.argv:
                    result=await call("cad_session")
                    states=(result.structuredContent or {}).get("result")
                    if states is None:
                        states=[]
                        for piece in result.content:
                            parsed=json.loads(piece.text)
                            states.extend(parsed if isinstance(parsed,list) else [parsed])
                    if not states:raise RuntimeError("No active plugin. Run NETLOAD with the matching DLL and open a drawing.")
                    ready=False
                    for state in states:
                        print(state)
                        if "source" in state and not state["busy"]:
                            await call("cad_query",source=state["source"],what="layers",limit=1)
                            ready=True
                            print("PASS - read layer from live drawing")
                    if not ready:raise RuntimeError("No ready document. Check messages above and end active commands.")
if __name__=="__main__":asyncio.run(main())
