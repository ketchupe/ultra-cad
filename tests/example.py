"""Generate a small, repeatable acceptance drawing in a fresh directory."""
from pathlib import Path
from math import cos,sin,pi
import json
from test_workflow import sample
from plans import expand
from offline import create
from repair import repair
from architecture import layout_copy
from geometry import dxf_snapshot

def generate(folder):
    folder=Path(folder)
    folder.mkdir(exist_ok=False)
    raw=folder/"01-original.dxf"
    fixed=folder/"02-repaired.dxf"
    plot=folder/"03-layout.dxf"
    points=[(2200+900*cos(i*pi/128),2100+900*sin(i*pi/128)) for i in range(65)]
    ops=sample+[dict(op="layer",layer="DEMO-CHAIN",weight=18)]
    for a,b in zip(points,points[1:]):
        ops.append(dict(op="line",p=[*a,*b],layer="DEMO-CHAIN"))
    for i in range(10):
        ops.append(dict(op="line",p=[2000+100*i,3300,2100+100*i,3300],layer="DEMO-CHAIN"))
    create("",expand(ops),raw)
    r=repair(raw,.08,"DEMO-CHAIN",mode="both")
    assert r["replacements"]==dict(arc=1,line=1)
    repair(raw,.08,"DEMO-CHAIN",fixed,r["preview"],"both")
    layout_copy(fixed,plot,"A3 1-20","A3",20,10,False,None)
    print("Demo",r["source_lines"],r["replacements"],"error bound",r["max_deviation_bound"])
if __name__=="__main__":generate(Path(__file__).parent/"examples")
