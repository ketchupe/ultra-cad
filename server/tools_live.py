"""Only stored, previewed plans can be submitted. Never retry a write."""
import json
import re
import secrets
import time
from collections import Counter
from threading import RLock
from typing import Literal
from plans import expand, HELP, require
from history import log,history,patterns

def register(mcp,exchange):
    cache={}
    mutex=RLock()

    def split(source):
        require(re.fullmatch(r"\d+:[0-9a-f]{32}-[0-9A-Fa-f]+",source),"Provide PID:target")
        pid,target=source.split(":")
        return int(pid),target

    def rpc(source,mode,**params):
        pid,target=split(source)
        return exchange(pid,json.dumps(dict(target=target,mode=mode,**params),separators=(",",":"),allow_nan=False))[0]

    @mcp.tool()
    def cad_help(topic:Literal["draw","annotate","edit","recipe","style","batch","all"]="batch")->str:
        """Return only requested op syntax. Use with cad_plan and cad_dxf."""
        return "\n".join(HELP.values()) if topic=="all" else HELP[topic]

    @mcp.tool()
    def cad_query(source:str,what:Literal["selection","layers","entities","handles"]="selection",
                  layer:str="",handles:list[str]|None=None,offset:int=0,limit:int=12)->dict:
        """Live pages of layers or entity properties with handles. Filter by layer. Weight in hundredths of mm."""
        require(1<=limit<=100 and offset>=0 and len(handles or [])<=100,"Page limit 100")
        return rpc(source,"query",what=what,layer=layer,handles=handles or [],offset=offset,limit=limit)

    @mcp.tool()
    def cad_plan(source:str,ops:list[dict])->dict:
        """Preview a live batch by aborting its transaction. Check target, units and changes before cad_commit."""
        pid,target=split(source)
        state=exchange(pid,"session")[0]
        require(state.get("protocol")==2 and state["target"]==target and not state["busy"],"Target changed, busy or outdated")
        require(state["enabled"],"Check smoke, undo and read-only state. Use DBENABLE if manually disabled.")
        selected=None
        if any(o.get("hs")=="selection" for o in ops):
            selected=rpc(source,"selection_ids")
            require(selected["revision"]==state["revision"],"Selection changed, preview again")
            ops=[dict(o,hs=selected["handles"]) if o.get("hs")=="selection" else o for o in ops]
        cooked=expand(ops)
        key=secrets.token_hex(16)
        payload=dict(id=key,revision=state["revision"],units=state["units"],ops=cooked)
        reply=rpc(source,"preview",**payload)
        require(reply.get("status")=="preview" and reply["id"]==key,"Invalid preview")
        payload["revision"]=reply["revision"]
        now=time.monotonic()
        with mutex:
            for k,(until,_,_) in list(cache.items()):
                if until<now:cache.pop(k)
            if len(cache)>=8:cache.pop(next(iter(cache)))
            cache[key]=(now+180,source,(payload,selected))
        reply["result"].pop("handles",None)
        return dict(reply,name=state["name"],units=state["units"],expires_s=180,selected=len(selected["handles"]) if selected else 0,
                    ops=dict(Counter(x["op"] for x in cooked)),layers=sorted({x["layer"] for x in cooked if "layer" in x})[:16])

    @mcp.tool()
    def cad_commit(source:str,id:str)->dict:
        """Apply exactly one preview to its original active drawing. No save. On transport failure use cad_receipt."""
        with mutex:
            require(id in cache,"Unknown, expired or already submitted. Check receipt.")
            until,target,(payload,selected)=cache[id]
            require(source==target and time.monotonic()<until,"Wrong target or expired plan")
            del cache[id]
        try:
            if selected and set(selected["handles"])!=set(rpc(source,"selection_ids")["handles"]):
                return dict(id=id,status="cancelled",reason="Selection changed")
            log(id,source,"submitted",len(payload["ops"]))
            reply=rpc(source,"apply",**payload)
            require(reply.get("status")=="committed" and reply.get("id")==id,"Unknown result")
            log(id,source,"committed",len(payload["ops"]))
            return reply
        except Exception as e:
            return dict(id=id,status="check receipt before further edits",reason=str(e))

    @mcp.tool()
    def cad_receipt(source:str,id:str)->dict:
        """Read live operation status for this document session. Unknown never means safe to replay."""
        reply=rpc(source,"receipt",id=id)
        if reply.get("status")=="committed":log(id,source,"committed",0)
        return reply

    @mcp.tool()
    def cad_history(id:str="")->dict:
        """Last 12 local write records or one id. Submitted means uncertain. Check live receipt and drawing before further edits."""
        return history(id)

    @mcp.tool()
    def cad_dxf(output:str,ops:list[dict],source:str="",remove_exact_lines:bool=False)->dict:
        """Create a NEW local DXF, optionally from another DXF. Blank source uses mm. Explicit dedupe only on a copy."""
        from offline import create
        require(source or ops,"Missing source and operations")
        return create(source,expand(ops) if ops else [],output,remove_exact_lines)

    @mcp.tool()
    def cad_check(source:str)->dict:
        """Check DXF annotations, repeated lines, and pen overrides. Read only."""
        import ezdxf
        from offline import quality,local
        return quality(ezdxf.readfile(local(source,".dxf")))

    @mcp.tool()
    def cad_repair(source:str,tolerance:float,mode:Literal["lines","arcs","both"]="lines",layer:str="",
                   output:str="",preview:str="")->dict:
        """Preview DXF joins and arc fits in model units. Repeat with preview ID and a new DXF output to apply all listed classes. Near pairs stay untouched."""
        from repair import repair
        return repair(source,tolerance,layer,output,preview,mode)

    @mcp.tool()
    def cad_patterns(source:str,refresh:bool=False)->dict:
        """Read DXF layers, pens and possible doors, stairs, wall edges and gaps. Hypotheses only."""
        from architecture import analyze
        from offline import local
        return patterns(local(source,".dxf"),analyze,refresh)

    @mcp.tool()
    def cad_layout(source:str,output:str,title:str,scale:int=50,paper:Literal["A0","A1","A2","A3","A4"]="A3",
                   portrait:bool=False,margin_mm:float=10,window:list[float]|None=None)->dict:
        """Add a locked paper-space viewport in a new DXF. Optional model bounds [xmin,ymin,xmax,ymax] center the view."""
        from architecture import layout_copy
        return layout_copy(source,output,title,paper,scale,margin_mm,portrait,window)

    @mcp.tool()
    def cad_sheet(source:str,output:str,scale:int=50,paper:Literal["A0","A1","A2","A3","A4"]="A3",
                  portrait:bool=False,margin_mm:float=10)->dict:
        """DXF model space to new monochrome vector PDF or SVG. Refuse overflow, never silently fit."""
        from sheet import sheet
        return sheet(source,output,scale,paper,portrait,margin_mm)
