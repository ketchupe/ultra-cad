from collections import Counter
from pathlib import Path
from math import atan2, degrees, hypot, radians, dist
from io import StringIO
import hashlib
import os
import tempfile
import ezdxf
from ezdxf.math import Matrix44, Vec3
from plans import require

def local(path,suffix):
    p=Path(path)
    require(p.is_absolute() and not p.drive.startswith("\\") and p.suffix.lower()==suffix,"Expected absolute local "+suffix)
    return p

def publish(path,content):
    require(not path.exists(),"Destination already exists")
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as file:
        tmp=Path(file.name)
        try:file.write(content)
        except Exception:
            file.close()
            tmp.unlink(missing_ok=True)
            raise
    try:(os.rename if os.name=="nt" else os.link)(tmp,path)
    finally:tmp.unlink(missing_ok=True)

def writable(doc,l):
    require(l.casefold() not in ("section1","section2"),"Protected layer")
    layer=doc.layers.get(l)
    require(not (layer.is_locked() or layer.is_frozen() or layer.is_off() or "|" in l),"Unavailable layer "+l)

def apply(doc,ops):
    m=doc.modelspace()
    ids=[]
    for op in ops:
        k=op["op"]
        l=op.get("layer")
        if k=="layer" and l not in doc.layers:doc.layers.add(l)
        if l:writable(doc,l)
        if k in ("weight","layer"):
            doc.layers.get(l).dxf.lineweight=op["weight"]
            continue
        if "h" in op:
            e=doc.entitydb.get(op["h"])
            require(e is not None and e.is_alive and e.dxf.owner==m.layout_key,"Missing model handle")
            writable(doc,e.dxf.layer)
            if k in ("copy","offset"):
                e=e.copy();m.add_entity(e)
            if k=="offset":
                value=op["distance"]
                if e.dxftype()=="CIRCLE":
                    require(e.dxf.radius+value>0,"Offset collapses circle")
                    e.dxf.radius+=value
                else:
                    require(e.dxftype()=="LINE","Offset supports LINE and CIRCLE")
                    v=e.dxf.end-e.dxf.start
                    require(v.z==0 and v.magnitude>0,"Expected planar line")
                    e.translate(-v.y*value/v.magnitude,v.x*value/v.magnitude,0)
            elif k=="assign":e.dxf.layer=l
            elif k in ("copy","move"):e.translate(op["dx"],op["dy"],0)
            elif k=="rotate":
                x,y=op["x"],op["y"]
                e.transform(Matrix44.chain(Matrix44.translate(-x,-y,0),Matrix44.z_rotate(radians(op["degrees"])),Matrix44.translate(x,y,0)))
            else:
                require(e.dxftype()=="LINE","Expected LINE")
                v=e.dxf.end-e.dxf.start
                new=v.magnitude+(1 if k=="extendline" else -1)*op["distance"]
                require(new>0,"Trim exceeds length")
                e.dxf.end=e.dxf.start+v.normalize(new)
        else:
            p=op["p"];a=p[:2];b=p[2:4];attr={"layer":l}
            pts=list(zip(p[::2],p[1::2]))
            if k=="line": e=m.add_line(a,b,dxfattribs=attr)
            elif k=="poly":e=m.add_lwpolyline(pts,close=op["closed"],dxfattribs=attr)
            elif k=="circle":e=m.add_circle(a,p[2],dxfattribs=attr)
            elif k=="arc":e=m.add_arc(a,*p[2:],dxfattribs=attr)
            elif k=="text":e=m.add_text(op["text"],height=p[2],dxfattribs=attr).set_placement(a)
            elif k=="insert":
                require(op["name"] in doc.blocks,"Missing block")
                e=m.add_blockref(op["name"],a,dxfattribs=dict(attr,xscale=p[2],yscale=p[2],zscale=p[2],rotation=p[3]))
            elif k=="dim":
                dx,dy=b[0]-a[0],b[1]-a[1]
                delta=((p[5]-a[1])*dx-(p[4]-a[0])*dy)/hypot(dx,dy)
                style="EZDXF" if "EZDXF" in doc.dimstyles else "Standard"
                dim=m.add_aligned_dim(a,b,delta,dimstyle=style,dxfattribs=attr)
                dim.render();e=dim.dimension
            elif k=="hatch":
                e=m.add_hatch(color=256,dxfattribs=attr)
                if op["pattern"]!="SOLID":e.set_pattern_fill(op["pattern"],scale=op["scale"],color=256)
                e.paths.add_polyline_path(pts,is_closed=True)
            else:raise ValueError("Unsupported op")
        ids.append(e.dxf.handle)
    return ids

def duplicate_lines(doc,remove=False):
    # Only plain, individual, unlinked LINEs. No projected or fuzzy matching.
    seen=set();duplicates=[]
    m=doc.modelspace()
    for e in m.query("LINE"):
        try:writable(doc,e.dxf.layer)
        except ValueError:continue
        if e.has_extension_dict or e.xdata or e.appdata or e.has_reactors():continue
        if e.dxf.get("thickness",0)!=0 or e.dxf.get("extrusion",Vec3(0,0,1))!=Vec3(0,0,1):continue
        attrs=e.dxfattribs(drop={"handle","owner","start","end"})
        key=(tuple(sorted((tuple(e.dxf.start),tuple(e.dxf.end)))),tuple(sorted(attrs.items())))
        if key in seen:duplicates.append(e)
        seen.add(key)
    if remove:
        for e in duplicates:m.delete_entity(e)
    return len(duplicates)

def quality(doc):
    from ezdxf import bbox
    counts=Counter(); overrides=0; boxes=[];hidden=0
    for e in doc.modelspace():
        k=e.dxftype();counts[k]+=1
        if e.dxf.lineweight!=-1:overrides+=1
        if k=="DIMENSION" and e.dxf.get("text","") not in ("","<>"):hidden+=1
        if k in ("TEXT","MTEXT","DIMENSION") and len(boxes)<2000:
            ext=bbox.extents([e],fast=True)
            if ext.has_data:boxes.append((ext.extmin.x,ext.extmax.x,ext.extmin.y,ext.extmax.y,e.dxf.handle))
    collisions=[]
    active=[]
    for x,X,y,Y,h in sorted(boxes):
        active=[b for b in active if b[0]>x]
        for _,a,b,j in active:
            if min(Y,b)>max(y,a):collisions.append([h,j])
            if len(collisions)>=10:break
        if len(collisions)>=10:break
        active.append((X,y,Y,h))
    return dict(total=sum(counts.values()),top=dict(counts.most_common(6)),lineweight_overrides=overrides,
                dimension_overrides=hidden,annotation_boxes_checked=len(boxes),possible_overlaps=collisions,
                duplicate_candidates=duplicate_lines(doc))

def create(source,ops,output,cleanup=False):
    dest=local(output,".dxf")
    require(not dest.exists(),"Refusing overwrite")
    doc=ezdxf.readfile(local(source,".dxf")) if source else ezdxf.new("R2018",setup=True,units=4)
    require(doc.dxfversion>="AC1015","Use DXF 2000 or newer")
    ids=apply(doc,ops)
    removed=duplicate_lines(doc,True) if cleanup else 0
    return verified_output(doc,ops,dest,ids,removed)

def verified_output(doc,ops,dest,ids,removed,verify=None):
    require(not dest.exists(),"Refusing overwrite")
    m=doc.modelspace()
    expected={e.dxf.handle:(e.dxftype(),e.dxf.layer) for e in m}
    f=StringIO();doc.write(f)
    data=f.getvalue().encode(doc.output_encoding,errors="dxfreplace")
    with tempfile.NamedTemporaryFile(dir=dest.parent,suffix=".dxf",delete=False) as tmp:
        tmp.write(data)
    try:
        check=ezdxf.readfile(tmp.name)
        audit=check.audit()
        require(not audit.errors and not audit.fixes,"DXF needs repairs, output withheld")
        require(expected=={e.dxf.handle:(e.dxftype(),e.dxf.layer) for e in check.modelspace()},"Readback mismatch")
        if verify:verify(check)
        for op in ops:
            if op["op"] in ("weight","layer"):
                require(check.layers.get(op["layer"]).dxf.lineweight==doc.layers.get(op["layer"]).dxf.lineweight,"Weight mismatch")
        qa=quality(check)
        (os.rename if os.name=="nt" else os.link)(tmp.name,dest)
    finally:Path(tmp.name).unlink(missing_ok=True)
    return dict(path=str(dest),sha256=hashlib.sha256(data).hexdigest(),ops=len(ops),removed=removed,handles=ids[:12],qa=qa)

