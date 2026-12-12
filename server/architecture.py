from collections import Counter,defaultdict
from math import hypot,isfinite
from pathlib import Path
import ezdxf
from ezdxf import units,bbox
from ezdxf.lldxf.const import VSF_VIEWPORT_ZOOM_LOCKING
from offline import local,verified_output
from plans import require,name
from sheet import PAPER

def layout_copy(source,output,title,paper,scale,margin,portrait,window):
    src=local(source,".dxf");dest=local(output,".dxf")
    doc=ezdxf.readfile(src)
    require(doc.dxfversion>="AC1015" and doc.units>0,"Set drawing units in a DXF 2000 or newer")
    require(1<=scale<=5000 and 0<=margin<=100,"Invalid scale or margin")
    name(title)
    require(title not in doc.layouts,"Layout exists")
    w,h=PAPER[paper]
    if portrait:w,h=h,w
    factor=units.conversion_factor(doc.units,units.MM)/scale
    if window:
        require(len(window)==4 and all(isfinite(i) for i in window),"Expected [xmin,ymin,xmax,ymax]")
        x,y,X,Y=window
    else:
        ext=bbox.extents(doc.modelspace(),fast=False)
        require(ext.has_data,"No model bounds")
        x,y=ext.extmin.x,ext.extmin.y
        X,Y=ext.extmax.x,ext.extmax.y
    W,H=w-2*margin,h-2*margin
    require(X>=x and Y>=y and (X-x)*factor<=W+1e-8 and (Y-y)*factor<=H+1e-8,
            f"Overflow at 1:{scale}. Available area {W} x {H} mm")
    page=doc.layouts.new(title)
    page.page_setup(size=(w,h),margins=(margin,)*4,units="mm",scale=(1,1),name=paper,device="DWG To PDF.pc3")
    layer="DB-VPORT"
    while layer in doc.layers:layer+="_"
    doc.layers.add(layer,plot=False)
    viewport=page.add_viewport(center=(W/2,H/2),size=(W,H),view_center_point=((x+X)/2,(y+Y)/2),
                               view_height=H/factor,dxfattribs={"layer":layer})
    viewport.dxf.flags|=VSF_VIEWPORT_ZOOM_LOCKING
    def check(d):
        v=d.entitydb[viewport.dxf.handle]
        require(v.dxf.owner==d.layouts.get(title).layout_key and v.dxf.flags&VSF_VIEWPORT_ZOOM_LOCKING
                and not d.layers.get(layer).dxf.plot and abs(v.dxf.height/v.dxf.view_height-factor)<1e-10,
                "Viewport readback failed")
    out=verified_output(doc,[],dest,[],0,check)
    return dict(path=out["path"],layout=title,paper_mm=[w,h],scale=scale,locked=True,viewport=viewport.dxf.handle)

def analyze(doc):
    # Use drawing-unit conversion only for dimensions, never infer missing units.
    mm=units.conversion_factor(doc.units,units.MM) if doc.units else None
    axes=defaultdict(list);layers=Counter();pens=Counter();cuts=Counter()
    examples=defaultdict(list);counts=Counter();truncated=0
    def flag(k,handles,dim):
        counts[k]+=1
        if len(examples[k])<3:examples[k].append([handles,round(dim,2)])
    for e in doc.modelspace():
        l=e.dxf.layer;layers[l]+=1
        layer=doc.layers.get(l) if l in doc.layers else None
        if layer and (layer.is_off() or layer.is_frozen()):continue
        pen=e.dxf.lineweight
        if pen==-1 and layer:pen=layer.dxf.lineweight
        pens[str(pen)]+=1
        if any(s in l.upper() for s in ("CUT","KESIT","KESİT","SECTION","POCH")) and pen>=18:cuts[l]+=1
        if not mm:continue
        if e.dxftype()=="ARC":
            sweep=(e.dxf.end_angle-e.dxf.start_angle)%360
            if abs(sweep-90)<1 and 600<=e.dxf.radius*mm<=1500:
                flag("door_swing",e.dxf.handle,e.dxf.radius*mm)
        if e.dxftype()=="LINE":pts=[e.dxf.start,e.dxf.end]
        elif e.dxftype()=="LWPOLYLINE" and not e.has_arc:
            pts=list(e.vertices_in_wcs())
            if e.closed:pts+=pts[:1]
        else:continue
        for a,b in zip(pts,pts[1:]):
            if a.z!=b.z:continue
            if a.y==b.y:axis,start,end,pos=0,a.x,b.x,a.y
            elif a.x==b.x:axis,start,end,pos=1,a.y,b.y,a.x
            else:continue
            low,high=sorted((start*mm,end*mm))
            if high-low>=500:axes[(axis,a.z,l)].append((pos*mm,low,high,e.dxf.handle))
    for rows in axes.values():
        rows.sort()
        runs=defaultdict(list)
        for i,(p,a,b,h) in enumerate(rows):
            runs[round(a,1),round(b,1)].append((p,h))
            for q,c,d,j in rows[i+1:i+33]:
                gap=q-p
                if gap>500:break
                overlap=min(b,d)-max(a,c)
                prev=rows[i-1] if i else None
                after=rows[i+2] if i+2<len(rows) else None
                repeated=any(t and abs(t[1]-a)<2 and abs(t[2]-b)<2 and abs(t[0]-pos)<2
                             for t,pos in ((prev,p-gap),(after,q+gap)))
                if 60<=gap<=500 and not repeated and overlap>=max(1000,.85*max(b-a,d-c)) and (q,c,d,j)==rows[i+1]:
                    flag("parallel_wall_edges",[h,j],gap)
                if gap<.01 and overlap>.01:flag("collinear_overlap",[h,j],overlap)
                if gap<.01 and 600<=c-b<=1800:flag("opening_gap",[h,j],c-b)
            if i+33<len(rows) and rows[i+33][0]-p<=500:truncated+=1
        for run in runs.values():
            start=0
            for i in range(1,len(run)+1):
                if i<len(run):
                    step=run[i][0]-run[i-1][0]
                    if 200<=step<=400 and (i==start+1 or abs(step-(run[start+1][0]-run[start][0]))<=2):continue
                if i-start>=5:flag("stair_run",[run[start][1],run[i-1][1]],run[start+1][0]-run[start][0])
                start=i
    return dict(units=units.unit_name(doc.units),layers=dict(layers.most_common(8)),weights_001mm=dict(pens.most_common(8)),
                possible_cut_layers=dict(cuts.most_common(4)),hypotheses=dict(counts),examples_mm=dict(examples),
                dense_windows_limited=truncated,scope="visible axis-aligned same-layer pairs and quarter arcs" if mm else "unitless: style only")
