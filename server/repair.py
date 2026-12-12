"""Conservative DXF linework analysis. Never write into the source file."""
import hashlib, math
from collections import Counter,defaultdict
import numpy as np
import ezdxf
from ezdxf.math import Vec3
from plans import require
from offline import local,writable,verified_output

def shape(points,tol):
    """Exact joins, or a monotone arc through both endpoints with bounded chord error."""
    xy=np.array(points,dtype=float)[:,:2]
    u=xy[-1]-xy[0]
    length=math.hypot(*u)
    if not length:return
    u/=length
    v=np.array([-u[1],u[0]])
    p=xy-xy[0]
    # Do not turn a shallow curve into a line just because the fit tolerance is large.
    if np.max(np.abs(p@v))<=min(tol,1e-11*length) and np.all(np.diff(p@u)>0):
        return "line",dict(start=points[0],end=points[-1]),float(np.max(np.abs(p@v)))
    if len(points)<7:return
    mid=(xy[-1]-xy[0])*.5
    p-=mid
    row=2*(p@v)
    den=row@row
    if not den:return
    c=mid+v*((row@((p*p).sum(axis=1)-length**2/4))/den)
    r=math.hypot(*c)
    if not math.isfinite(r) or r<=tol:return
    rays=xy-xy[0]-c
    radii=np.linalg.norm(rays,axis=1)
    ang=np.unwrap(np.arctan2(rays[:,1],rays[:,0]))
    diff=np.diff(ang)
    if not (np.all(diff>0) or np.all(diff<0)):return
    sweep=abs(ang[-1]-ang[0])
    if sweep<math.radians(15) or sweep>math.radians(345) or max(abs(diff))>math.pi/6:return
    # Radial error of fitted vertices plus the worst chord sagitta bounds the deviation.
    err=float(max(abs(radii-r))+r*(1-math.cos(max(abs(diff))/2)))
    if err>tol:return
    a,b=(ang[0],ang[-1]) if diff[0]>0 else (ang[-1],ang[0])
    return "arc",dict(center=(*map(float,c+xy[0]),points[0][2]),radius=r,
                      start_angle=math.degrees(a)%360,end_angle=math.degrees(b)%360),err

def candidates(doc,tol,layer):
    adj=defaultdict(list);parts={};styles={};near=[];buckets=defaultdict(list)
    inaccessible=set()
    for l in doc.layers:
        try:writable(doc,l.dxf.name)
        except ValueError:inaccessible.add(l.dxf.name.casefold())
    for e in doc.modelspace().query("LINE"):
        a,b=tuple(e.dxf.start),tuple(e.dxf.end)
        if a==b:continue
        h=e.dxf.handle
        for p in (a,b):adj[p].append(h)
        if (a[2]!=b[2] or e.dxf.layer.casefold() in inaccessible or
            (layer and layer.casefold()!=e.dxf.layer.casefold()) or
            e.has_extension_dict or e.xdata or e.appdata or e.has_reactors() or
            e.dxf.get("thickness",0)!=0 or e.dxf.get("extrusion",Vec3(0,0,1))!=Vec3(0,0,1)):continue
        attr=e.dxfattribs(drop={"handle","owner","start","end"})
        if set(attr)-{"layer","color","true_color","lineweight","linetype","ltscale","transparency","invisible","extrusion","thickness"}:continue
        parts[h]=(a,b,e);styles[h]=attr
        # Midpoint grid only produces review pairs. It never selects lines to remove.
        if len(near)<8:
            x,y=(math.floor((a[i]+b[i])/(2*tol)) for i in (0,1))
            for u in (x-1,x,x+1):
                for v in (y-1,y,y+1):
                    for j in buckets.get((u,v,a[2],e.dxf.layer),()):
                        c,d,_=parts[j]
                        gap=min(max(math.dist(a,c),math.dist(b,d)),max(math.dist(a,d),math.dist(b,c)))
                        if 0<gap<=tol and len(near)<8:near.append([j,h,round(gap,8)])
            cell=buckets[x,y,a[2],e.dxf.layer]
            if len(cell)<16:cell.append(h)
    seen=set();plans=[]
    for key,(a,b,e) in parts.items():
        if key in seen:continue
        seen.add(key)
        def grow(p,old):
            pts=[];hs=[]
            while len(adj[p])==2:
                i,j=adj[p];nxt=j if old==i else i
                if nxt in seen or nxt not in parts or styles[nxt]!=styles[key]:break
                c,d,_=parts[nxt]
                p=d if c==p else c
                seen.add(nxt);hs.append(nxt);pts.append(p);old=nxt
            return pts,hs
        left,l=grow(a,key);right,r=grow(b,key)
        if not l and not r:continue
        pts=left[::-1]+[a,b]+right
        fitted=shape(pts,tol)
        if fitted:
            kind,params,err=fitted
            plans.append((kind,params,err,l[::-1]+[key]+r,styles[key]))
    return plans,near

def repair(source,tolerance,layer="",output="",preview="",mode="lines"):
    require(math.isfinite(tolerance) and tolerance>0 and mode in ("lines","arcs","both"),"Provide a positive tolerance in model units and valid mode")
    path=local(source,".dxf")
    digest=lambda:hashlib.sha256(path.read_bytes()).hexdigest()
    sha=digest()
    tag=hashlib.sha256(repr((sha,float(tolerance),layer,mode,"v3")).encode()).hexdigest()[:24]
    if output:require(preview==tag,"Source or options changed. Preview again.")
    doc=ezdxf.readfile(path)
    require(doc.dxfversion>="AC1015","Use DXF 2000 or newer")
    plans,near=candidates(doc,tolerance,layer)
    plans=[p for p in plans if mode=="both" or p[0]+"s"==mode]
    info=dict(preview=tag,units=ezdxf.units.unit_name(doc.units),tolerance=tolerance,
              replacements=dict(Counter(p[0] for p in plans)),source_lines=sum(len(p[3]) for p in plans),
              max_deviation_bound=max((p[2] for p in plans),default=0),near_pairs_review_only=near,
              examples=[dict(type=k,first=h[0],last=h[-1],count=len(h),layer=attr["layer"]) for k,_,_,h,attr in plans[:4]])
    require(sha==digest(),"Source changed during read")
    if not output:return info
    require(plans,"No qualifying chains")
    m=doc.modelspace()
    ids=[]
    for kind,params,err,handles,attr in plans:
        e=getattr(m,"add_"+kind)(**params,dxfattribs=attr)
        ids.append(e.dxf.handle)
        for h in handles:m.delete_entity(doc.entitydb[h])
    def check(other):
        for h,(kind,params,_,_,_) in zip(ids,plans):
            e=other.entitydb[h]
            for key,value in params.items():
                actual=getattr(e.dxf,key)
                if isinstance(value,tuple):require(math.dist(actual,value)<=tolerance,"Endpoint readback failed")
                else:require(math.isclose(actual,value,rel_tol=1e-12,abs_tol=1e-12),"Arc readback failed")
    info["copy"]=verified_output(doc,[],local(output,".dxf"),ids,0,check)
    return info
