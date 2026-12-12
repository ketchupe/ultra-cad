"""Compact drafting vocabulary and local architecture recipes, in drawing units."""
from math import isfinite, hypot, atan2, degrees, acos, tan, sin
import re

PENS = {"A-HATCH":5, "A-DETAIL":9, "A-SECONDARY":13, "A-MAIN":18,
        "A-CUT":20, "A-DIMS":13, "A-NOTE":13}
WEIGHTS = {0,5,9,13,15,18,20,25,30,35,40,50,53,60,70,80,90,100,106,120,140,158,200,211}
HELP = {
    "style":"layer(layer,weight) create/update, weight(layer,weight) existing only, pens() architectural layers. 13 means 0.13mm.",
    "draw":"line p=[x,y,X,Y]; rect same; circle [x,y,r]; arc [x,y,r,startDeg,endDeg]; poly [x,y,...] closed=false; insert [x,y,scale,deg] name. Give layer for each.",
    "annotate":"text p=[x,y,height] text; dim [x,y,X,Y,dimX,dimY] aligned; hatch p=polygon pattern=ANSI31 scale=1. Give layer.",
    "edit":"h=hex handle or hs=list or hs='selection' live. move/copy dx dy; rotate x y degrees; assign layer; trimline/extendline distance from end; offset distance for XY LINE (+left) or CIRCLE (+out). fillet layer p=[ax,ay,cornerX,cornerY,bx,by,r] creates two tangent lines and arc.",
    "recipe":"wall p=[x,y,X,Y,thickness]; door [x,y,width] right=false; stair [x,y,width,going] count; detail [x,y,length] bands=[thickness,...] patterns=[...]; grid [x,y,dx,dy] nx ny layer. Wall,door,stair,detail need pens first. Schematic plan geometry only.",
    "batch":"Each item is an object with op plus fields listed. WCS XY. Layers must exist or be declared first. Angles in degrees. Example [{\"op\":\"pens\"},{\"op\":\"rect\",\"layer\":\"A-MAIN\",\"p\":[0,0,1200,600]},{\"op\":\"dim\",\"layer\":\"A-DIMS\",\"p\":[0,0,1200,0,0,-120]}]"
}

def require(ok, message):
    if not ok:
        raise ValueError(message)

def number(x):
    require(type(x) in (float,int) and isfinite(x) and abs(x)<1e12,"Invalid coordinate or number")
    return x

def name(x):
    require(isinstance(x,str) and 0<len(x)<=255 and x.strip()==x and
            not re.search(r'[<>/\\":;?*|=,\x00-\x1f]',x),"Invalid CAD name")
    return x

def expand(items):
    out=[]
    def add(op,**kw):
        require(len(out)<10000,"Batch exceeds 10000 operations")
        out.append(dict(op=op,**kw))
    def run(o):
        k=o["op"]
        def allowed(fields):
            require(not set(o)-{"op",*fields.split()},f"Unexpected fields for {k}")
        def draw(kind,p,layer,**kw):
            run(dict(op=kind,p=p,layer=layer,**kw))
        def layer():
            v=name(o["layer"])
            require(v.lower() not in {"section1","section2"},"Protected layer")
            return v
        if k=="pens":
            allowed("")
            for l,w in PENS.items(): add("layer",layer=l,weight=w)
            return
        if k in ("layer","weight"):
            allowed("layer weight")
            require(type(o["weight"]) is int and o["weight"] in WEIGHTS,"Unsupported pen")
            add(k,layer=layer(),weight=o["weight"])
            return
        fields={"move":"dx dy","copy":"dx dy","rotate":"x y degrees","assign":"layer",
                "trimline":"distance","extendline":"distance","offset":"distance"}
        if k in fields:
            allowed("h hs "+fields[k])
            require(("h" in o) != ("hs" in o),"Provide h or hs")
            hs=o.get("hs",[o.get("h")])
            require(isinstance(hs,list) and hs and all(isinstance(h,str) for h in hs) and len(set(h.upper() for h in hs))==len(hs),"Invalid handle set")
            data={f:layer() if f=="layer" else number(o[f]) for f in fields[k].split()}
            require(data["distance"]!=0 if k=="offset" else data.get("distance",1)>0,"Invalid distance")
            for h in hs:
                require(re.fullmatch("[a-fA-F0-9]{1,16}",h),"Invalid handle")
                add(k,h=h.upper(),**data)
            return
        p=[number(x) for x in o["p"]]
        n={"line":4,"rect":4,"circle":3,"text":3,"dim":6,"arc":5,"insert":4,"fillet":7,
           "door":3,"stair":4,"wall":5,"detail":3,"grid":4}
        require(len(p)==n.get(k,len(p)) and 2<=len(p)<=20000,"Check p length")
        x,y=p[:2]
        if k=="fillet":
            allowed("p layer")
            cx,cy,X,Y,r=p[2:]
            a,b=hypot(x-cx,y-cy),hypot(X-cx,Y-cy)
            require(min(a,b,r)>0,"Invalid fillet")
            ux,uy=(x-cx)/a,(y-cy)/a
            vx,vy=(X-cx)/b,(Y-cy)/b
            theta=acos(max(-1,min(1,ux*vx+uy*vy)))
            require(abs(ux*vy-uy*vx)>1e-8,"Collinear fillet")
            along=r/tan(theta/2)
            require(along<min(a,b),"Radius exceeds available leg")
            ta=(cx+ux*along,cy+uy*along)
            tb=(cx+vx*along,cy+vy*along)
            f=r/sin(theta/2)/hypot(ux+vx,uy+vy)
            ox,oy=cx+(ux+vx)*f,cy+(uy+vy)*f
            start,end=[degrees(atan2(t[1]-oy,t[0]-ox))%360 for t in (ta,tb)]
            if (end-start)%360>180:start,end=end,start
            draw("line",[x,y,*ta],layer())
            draw("arc",[ox,oy,r,start,end],layer())
            return draw("line",[*tb,X,Y],layer())
        if k=="rect":
            allowed("p layer")
            X,Y=p[2:]
            require(x!=X and y!=Y,"Empty rectangle")
            return draw("poly",[x,y,X,y,X,Y,x,Y],layer(),closed=True)
        if k=="wall":
            allowed("p")
            X,Y,t=p[2:]
            m=hypot(X-x,Y-y)
            require(m>0 and t>0,"Empty wall")
            a,b=(y-Y)*t/m,(X-x)*t/m
            return draw("poly",[x,y,X,Y,X+a,Y+b,x+a,y+b],"A-CUT",closed=True)
        if k=="door":
            allowed("p right")
            r=p[2]; right=o.get("right",False)
            require(r>0 and type(right)==bool,"Invalid door")
            h=x+r if right else x
            draw("line",[h,y,h,y+r],"A-MAIN")
            return draw("arc",[h,y,r,90 if right else 0,180 if right else 90],"A-DETAIL")
        if k in ("grid","stair"):
            allowed("p nx ny layer" if k=="grid" else "p count")
            dx,dy=p[2:]
            nx,ny=(o["nx"],o["ny"]) if k=="grid" else (1,o["count"])
            require(dx>0 and dy>0 and all(type(i)==int and 1<=i<=4000 for i in [nx,ny]),"Invalid grid")
            l=layer() if k=="grid" else "A-SECONDARY"
            for i in range(nx+1): draw("line",[x+i*dx,y,x+i*dx,y+ny*dy],l)
            for i in range(ny+1): draw("line",[x,y+i*dy,x+nx*dx,y+i*dy],l)
            return
        if k=="detail":
            allowed("p bands patterns")
            require(p[2]>0 and 0<len(o["bands"])==len(o["patterns"])<=50,"Invalid bands")
            X=x+p[2]
            draw("line",[x,y,X,y],"A-CUT")
            for i,(t,pattern) in enumerate(zip(o["bands"],o["patterns"])):
                require(number(t)>0,"Invalid thickness")
                Y=y+t
                draw("line",[x,Y,X,Y],"A-CUT" if i+1==len(o["bands"]) else "A-DETAIL")
                for xx in [x,X]:draw("line",[xx,y,xx,Y],"A-CUT")
                if pattern:draw("hatch",[x,y,X,y,X,Y,x,Y],"A-HATCH",pattern=pattern,scale=max(1,t/10))
                y=Y
            return
        extra={"poly":"closed","hatch":"pattern scale","text":"text","insert":"name"}
        require(k in {"line","poly","hatch","dim","arc","text","circle","insert"},"Unknown op "+str(k))
        allowed("p layer "+extra.get(k,""))
        data={}
        if k in {"circle","arc","text","insert"}:require(p[2]>0,"Expected positive size")
        if k=="arc":require((p[4]-p[3])%360!=0,"Use circle for a full turn")
        if k in {"line","dim"}:require(p[:2]!=p[2:4],"Zero length")
        if k in {"poly","hatch"}:
            closed=o.get("closed",k=="hatch")
            require(type(closed)==bool and len(p)%2==0,"Invalid polyline")
            if closed and p[:2]==p[-2:]:p=p[:-2]
            require(len(p)>=(6 if closed else 4) and all(p[i:i+2]!=p[i+2:i+4] for i in range(0,len(p)-2,2)),"Bad vertices")
            if k=="poly":data["closed"]=closed
            else:
                data.update(pattern=name(o.get("pattern","ANSI31")).upper(),scale=number(o.get("scale",1)))
                require(data["scale"]>0 and data["pattern"] in {"ANSI31","ANSI32","ANSI33","SOLID","ANSI37","AR-CONC","BRICK"},"Unsupported hatch or scale")
        if k=="text":
            require(isinstance(o["text"],str) and 0<len(o["text"])<=512 and not re.search(r"[\r\n]|%<",o["text"]),"Invalid text")
            data["text"]=o["text"]
        if k=="insert":data["name"]=name(o["name"])
        add(k,layer=layer(),p=p,**data)
    require(isinstance(items,list) and items,"Empty plan")
    for item in items:run(item)
    return out
