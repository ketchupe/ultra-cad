"""Local XY triage. All coordinates remain in WCS drawing units."""
import io
from collections import Counter
import numpy as np
from PIL import Image, ImageDraw


def dxf_snapshot(path):
    import ezdxf
    from ezdxf import units
    doc = ezdxf.readfile(path)
    counts, rows, skipped = Counter(), [], 0
    for e in doc.modelspace():
        kind = e.dxftype()
        counts[kind] += 1
        if kind == "LINE":
            a, b = e.dxf.start, e.dxf.end
            rows.append((a.x, a.y, b.x, b.y))
        elif kind in {"CIRCLE","ARC","ELLIPSE","SPLINE"} or (kind=="LWPOLYLINE" and e.has_arc):
            from ezdxf.path import make_path
            path=make_path(e)
            vertices=path.flattening(distance=1e-3,segments=8)
            prev=next(vertices,None)
            for v in vertices:
                rows.append((prev.x,prev.y,v.x,v.y))
                if len(rows)>1000000:raise ValueError("Over 1M segments")
                prev=v
        elif kind == "LWPOLYLINE":
            v = list(e.vertices_in_wcs())
            if e.closed and v:
                v.append(v[0])
            partial = len(v) < 2
            for i, (a, b) in enumerate(zip(v, v[1:])):
                if e[i][4]:
                    partial = True
                else:
                    rows.append((a.x, a.y, b.x, b.y))
            skipped += int(partial)
        else:
            skipped += 1
        if len(rows) > 1_000_000:
            raise ValueError("Select a smaller area, over 1M segments")
    return dict(total=sum(counts.values()), counts=counts, skipped=skipped,
                units=units.unit_name(doc.units)), np.asarray(rows, float).reshape(-1, 4)


def inspect(lines):
    if not np.isfinite(lines).all():
        raise ValueError("Nonfinite geometry")
    a, b = lines[:, :2], lines[:, 2:]
    delta = b - a
    length = np.hypot(*delta.T)
    valid = length > 0
    report = dict(segments=len(lines), zero_xy=int((~valid).sum()))
    if not valid.any():
        return report, []
    # Compare exact endpoints, including reversed segments. Never use for deletion.
    reverse = (delta[:, 0] < 0) | ((delta[:, 0] == 0) & (delta[:, 1] < 0))
    canon = lines.copy(order="C")
    canon[reverse] = lines[reverse][:, [2, 3, 0, 1]]
    canon[canon == 0] = 0
    report["repeated_xy"] = len(lines) - len(np.unique(canon.view("V32")))
    mid = (a + b) * .5
    theta = np.arctan2(delta[:, 1], delta[:, 0])
    # Treat two perpendicular families as structured, regardless of rotation.
    angle = np.column_stack((np.cos(4*theta), np.sin(4*theta)))
    candidates = []

    def visit(idx):
        n = len(idx)
        if n < 96:
            return
        m = mid[idx]
        span = np.ptp(m, axis=0)
        if n <= 1024:
            coherence = np.linalg.norm(angle[idx].mean(axis=0))
            if coherence >= .995:
                # Find narrow bands with irregular normal spacing. A regular
                # hatch stays text-only even if there are hundreds of strokes.
                if span.max() <= 1.1*length[idx].max():
                    direction=delta[idx[0]]/length[idx[0]]
                    normal=np.array([-direction[1],direction[0]])
                    if np.min(np.abs(delta[idx]@direction)/length[idx])>.998:
                        offsets=(m-m[0])@normal
                        low,high=np.percentile(offsets,[2,98])
                        width=high-low
                        typical=np.median(length[idx])
                        if 0<width<.15*typical:
                            gaps=np.diff(np.sort(offsets))
                            if np.percentile(gaps,90)>4*max(np.percentile(gaps,10),1e-12*typical):
                                center=m.mean(axis=0)
                                half=max(width*.85,typical*.002)
                                if np.all(np.abs((m-center)@direction)<length[idx]*.48):
                                    candidates.append((float(np.log1p(n)),dict(n=n,alignment=round(float(coherence),3),
                                        reason="uneven_spacing",box=list(map(float,[*(center-half),*(center+half)])))))
                return
            short = np.median(length[idx])
            # A median split can divide a tight island across several large
            # cells. Recenter on its dense core with lightweight local bins.
            if span.max() > 8*short:
                bins = np.floor((m-m.min(axis=0)) / (span.max()/16.01)).astype(int)
                mode = np.bincount(bins[:,0]*17+bins[:,1]).argmax()
                local = np.max(abs(bins - divmod(mode,17)),axis=1) <= 1
                if local.sum() >= 40:
                    idx = idx[local]
                    m = mid[idx]
                    center = np.median(m,axis=0)
                    radius = np.max(abs(m-center),axis=1)
                    core = radius <= max(4*np.median(radius),np.median(length[idx]))
                    idx = idx[core]
                    m = mid[idx]
                    n = len(idx)
                    span = np.ptp(m,axis=0)
                    short = np.median(length[idx])
                    coherence = np.linalg.norm(angle[idx].mean(axis=0))
            extent = max(span.max(), short)
            # Local density relative to typical stroke, plus directional disorder.
            density = n * (short / extent)**2
            if coherence < .83 or (density > 30 and coherence < .995):
                score = (1-coherence) * np.log1p(n) * (1+np.log1p(density))
                center = (m.max(axis=0)+m.min(axis=0))*.5
                half = max(extent*.72, float(np.percentile(length[idx],90))*.85)
                box = [*(center-half), *(center+half)]
                candidates.append((float(score), dict(n=n, alignment=round(float(coherence), 3),
                                                      box=list(map(float, box)))))
        if n >= 384 and span.max() > 0:
            split = n//2
            order = np.argpartition(m[:, span.argmax()], split)
            visit(idx[order[:split]])
            visit(idx[order[split:]])

    visit(np.flatnonzero(valid))
    regions = []
    for _, item in sorted(candidates, key=lambda v: -v[0]):
        x,y,X,Y = item["box"]
        if any(l <= (x+X)/2 <= r and t <= (y+Y)/2 <= u
               for l,t,r,u in (v["box"] for v in regions)):
            continue
        regions.append(item)
        if len(regions) == 3:
            break
    return report, regions


def render(lines, box=None, size=448):
    if not len(lines):
        raise ValueError("No supported segments")
    points = lines.reshape(-1, 2)
    if box is None:
        box = [*points.min(0), *points.max(0)]
    x,y,X,Y = box
    if not np.isfinite(box).all() or X<x or Y<y:
        raise ValueError("Invalid XY box")
    side = max(X-x, Y-y) or 1.
    center = np.array([(x+X)*.5, (y+Y)*.5])
    # Clip crossing strokes before rasterization, including very distant endpoints.
    if len(lines)>4096:
        x0,y0,x1,y1=lines.T
        keep=((np.maximum(x0,x1)>=center[0]-side/2)&(np.minimum(x0,x1)<=center[0]+side/2)&
              (np.maximum(y0,y1)>=center[1]-side/2)&(np.minimum(y0,y1)<=center[1]+side/2))
        lines=lines[keep]
    p = (lines.reshape(-1, 2, 2)-center) / side
    a = p[:, 0]
    v = p[:, 1]-a
    fixed = v == 0
    safe = np.where(fixed, 1, v)
    lo, hi = (-.5-a)/safe, (.5-a)/safe
    start = np.maximum(0, np.where(fixed,-np.inf,np.minimum(lo,hi)).max(axis=1))
    end = np.minimum(1, np.where(fixed,np.inf,np.maximum(lo,hi)).min(axis=1))
    ok = (start <= end) & ~np.any(fixed & (abs(a)>.5), axis=1)
    if not ok.any():
        raise ValueError("Empty region")
    coords = np.column_stack([a[ok]+v[ok]*t[ok,None] for t in (start,end)])
    coords = coords * np.array([1,-1,1,-1]) * (size-12)*2 + size
    im = Image.new("L", (size*2, size*2), 255)
    draw = ImageDraw.Draw(im)
    for row in coords.tolist():
        draw.line(row, fill=12, width=2)
    out = io.BytesIO()
    im.resize((size,size), Image.Resampling.LANCZOS).save(out, "PNG", compress_level=2)
    return out.getvalue()
