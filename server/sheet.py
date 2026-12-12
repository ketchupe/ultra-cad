"""Centered monochrome proof from DXF model space. No external viewer or plot driver."""
import zlib
from pathlib import Path
import ezdxf
from ezdxf import units
from ezdxf.addons.drawing import Frontend, RenderContext, recorder, config, layout, svg
from plans import require
from offline import local,publish

PAPER={"A0":(1189,841),"A1":(841,594),"A2":(594,420),"A3":(420,297),"A4":(297,210)}

def pdf_page(width,height,stream):
    data=zlib.compress(stream.encode("ascii"))
    objects=[b"<< /Type /Catalog /Pages 2 0 R >>",b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
             f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:.6f} {height:.6f}] /Resources << >> /Contents 4 0 R >>".encode(),
             f"<< /Length {len(data)} /Filter /FlateDecode >>\nstream\n".encode()+data+b"\nendstream"]
    out=bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets=[]
    for i,obj in enumerate(objects,1):
        offsets.append(len(out))
        out.extend(f"{i} 0 obj\n".encode()+obj+b"\nendobj\n")
    xref=len(out)
    out.extend(b"xref\n0 5\n0000000000 65535 f \n")
    for pos in offsets:out.extend(f"{pos:010} 00000 n \n".encode())
    out.extend(f"trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(out)

def sheet(source,output,scale,paper,portrait,margin):
    require(1<=scale<=5000 and 0<=margin<=100,"Invalid scale or margin")
    suffix=Path(output).suffix.lower()
    require(suffix in (".pdf",".svg"),"Use PDF or SVG")
    dest=local(output,suffix)
    doc=ezdxf.readfile(local(source,".dxf"))
    require(doc.units>0,"Set DXF INSUNITS before plotting")
    mm=units.conversion_factor(doc.units,units.MM)/scale
    w,h=PAPER[paper]
    if portrait:w,h=h,w
    rec=recorder.Recorder()
    cfg=config.Configuration(color_policy=config.ColorPolicy.BLACK,background_policy=config.BackgroundPolicy.WHITE,
                             image_policy=config.ImagePolicy.IGNORE)
    ctx=RenderContext(doc)
    Frontend(ctx,rec,config=cfg).draw_layout(doc.modelspace(),filter_func=lambda e:
        e.dxf.layer not in doc.layers or doc.layers.get(e.dxf.layer).dxf.plot)
    player=rec.player()
    box=player.bbox()
    require(box.has_data,"No visible geometry")
    bw,bh=box.size.x*mm,box.size.y*mm
    pen=max((pr.lineweight for _,pr in player.recordings()),default=0)
    require(bw+pen<=w-2*margin and bh+pen<=h-2*margin,
            f"Overflow at 1:{scale}. Needs {bw+pen:.2f} x {bh+pen:.2f} mm within margins")
    if suffix==".svg":
        backend=svg.SVGBackend()
        player.replay(backend)
        data=backend.get_string(layout.Page(w,h,margins=layout.Margins.all(margin)),
            settings=layout.Settings(fit_page=False,scale=mm,min_stroke_width=0.01)).encode()
    else:
        unit=72/25.4
        cx,cy=box.center
        def xy(v):return f"{((v.x-cx)*mm+w/2)*unit:.4f} {((v.y-cy)*mm+h/2)*unit:.4f}"
        cmd=["1 J 1 j 0 G 0 g"]
        def path(pts):
            for i,v in enumerate(pts):cmd.append(xy(v)+(" l" if i else " m"))
        def curve(c):
            for sub in c.sub_paths():
                path(sub.flattening(.01/mm,4))
                if sub.is_closed:cmd.append("h")
        last=None
        for r,props in player.recordings():
            if props.lineweight!=last:
                last=props.lineweight
                cmd.append(f"{max(.01,last)*unit:.5f} w")
            if isinstance(r,recorder.PointsRecord):
                pts=r.points.vertices()
                path(pts)
                if len(pts)==1:cmd.append(xy(pts[0])+" l")
                cmd.append("f*" if len(pts)>2 else "S")
            elif isinstance(r,recorder.SolidLinesRecord):
                for i,v in enumerate(r.lines.vertices()):
                    cmd.append(xy(v)+(" l" if i%2 else " m"))
                    if i%2048==2047:cmd.append("S")
                cmd.append("S")
            elif isinstance(r,recorder.PathRecord):
                curve(r.path);cmd.append("S")
            elif isinstance(r,recorder.FilledPathsRecord):
                for p in r.paths:curve(p)
                cmd.append("f*")
            else:raise ValueError("Unsupported plot primitive")
        data=pdf_page(w*unit,h*unit,"\n".join(cmd))
    publish(dest,data)
    return dict(path=str(dest),sheet_mm=[w,h],content_mm=[round(bw,3),round(bh,3)],scale=scale,
                method="DXF model proof, no CTB, raster or external references")
