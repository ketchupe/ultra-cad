import unittest, tempfile, os, json, hashlib, re, zlib, math
from pathlib import Path
import ezdxf
from plans import expand,PENS
from offline import create,quality
from sheet import sheet
from tools_live import register

sample=[
 dict(op="pens"),dict(op="wall",p=[0,0,2400,0,200]),dict(op="door",p=[2400,0,900]),
 dict(op="stair",p=[3400,0,1200,280],count=8),
 dict(op="detail",p=[0,1300,2100],bands=[20,180,30],patterns=["ANSI31","ANSI37","SOLID"]),
 dict(op="text",p=[0,1800,100],layer="A-NOTE",text="01   /   DETAIL"),
 dict(op="dim",p=[0,0,2400,0,0,-300],layer="A-DIMS"),
 dict(op="circle",p=[2300,1800,70],layer="A-MAIN"),
 dict(op="grid",p=[0,2300,500,500],nx=3,ny=2,layer="A-DETAIL")]

class Workflow(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory()
        self.root=Path(self.t.name)
    def tearDown(self):self.t.cleanup()

    def test_proof(self):
        source=self.root/"plan.dxf"
        result=create("",expand(sample),source)
        d=ezdxf.readfile(source)
        self.assertEqual(d.units,4)
        self.assertEqual(d.layers.get("A-HATCH").dxf.lineweight,5)
        self.assertAlmostEqual(d.modelspace().query("DIMENSION")[0].get_measurement(),2400)
        for suffix in (".pdf",".svg"):
            out=self.root/("plan"+suffix)
            status=sheet(source,out,20,"A3",False,10)
            self.assertGreater(out.stat().st_size,1000)
            if suffix==".pdf":
                data=out.read_bytes()
                body=zlib.decompress(data.split(b"stream\n",1)[1].split(b"\nendstream")[0])
                self.assertIn(b" f",body.replace(b"\n",b" "))
                self.assertIn(b"0.51024 w",body)
                self.assertIn(b"0.14173 w",body)
                self.assertIn(b"1190.551181",data)
            with self.assertRaises(ValueError):sheet(source,out,20,"A3",False,10)
        with self.assertRaises(ValueError):sheet(source,self.root/"bad.pdf",1,"A3",False,10)
        self.assertFalse((self.root/"bad.pdf").exists())

    def test_copy_edits(self):
        a=self.root/"a.dxf";b=self.root/"b.dxf"
        l=dict(op="line",p=[0,0,10,0],layer="0")
        h=create("",[l],a)["handles"][0]
        before=a.read_bytes()
        ops=[dict(op="pens"),dict(op="copy",h=h,dx=0,dy=2),dict(op="move",h=h,dx=10,dy=0),
             dict(op="trimline",h=h,distance=3),dict(op="extendline",h=h,distance=2),
             dict(op="rotate",h=h,x=0,y=0,degrees=90),dict(op="assign",h=h,layer="A-MAIN")]
        create(a,expand(ops),b)
        e=ezdxf.readfile(b).entitydb[h]
        self.assertAlmostEqual(e.dxf.end.y,19)
        self.assertEqual(e.dxf.layer,"A-MAIN")
        self.assertEqual(before,a.read_bytes())
        with self.assertRaises(ValueError):create(a,[],a)
        with self.assertRaises(ValueError):create(a,expand([dict(op="trimline",h=h,distance=11)]),self.root/"bad.dxf")
        self.assertFalse((self.root/"bad.dxf").exists())

    def test_cleanup(self):
        d=ezdxf.new("R2018")
        m=d.modelspace()
        d.layers.add("Section1")
        d.layers.add("Locked").lock()
        for layer in ("0","Section1","Locked"):
            for a,b in [(1,2),(2,1)]:
                m.add_line((a,0),(b,0),dxfattribs={"layer":layer})
        m.add_line((1,0,1),(2,0,1))
        m.add_line((1,0),(2,0),dxfattribs={"color":1})
        a=self.root/"in.dxf";b=self.root/"out.dxf";d.saveas(a)
        self.assertEqual(create(a,[],b,True)["removed"],1)
        self.assertEqual(len(ezdxf.readfile(b).modelspace()),7)
        self.assertEqual(len(ezdxf.readfile(a).modelspace()),8)

    def test_input(self):
        for bad in [dict(op="line",p=[0,0,0,0],layer="0"),dict(op="weight",layer="SECTION2",weight=5),
                    dict(op="move",hs=["1","1"],dx=0,dy=2),dict(op="weight",layer="0",weight=17),
                    dict(op="circle",p=[1,2,float("nan")],layer="0")]:
            with self.assertRaises(ValueError):expand([bad])

    def test_fillet_offset(self):
        path=self.root/"corner.dxf"
        ops=expand([dict(op="fillet",layer="0",p=[0,0,100,0,100,100,10])])
        h=create("",ops,path)["handles"][0]
        arc=ezdxf.readfile(path).modelspace().query("ARC")[0]
        self.assertTrue(arc.dxf.center.isclose((90,10,0)))
        out=self.root/"offset.dxf"
        create(path,expand([dict(op="offset",h=h,distance=5)]),out)
        self.assertAlmostEqual(ezdxf.readfile(out).modelspace().query("LINE")[-1].dxf.start.y,5)
        from geometry import dxf_snapshot
        info,lines=dxf_snapshot(out)
        self.assertEqual(info["skipped"],0)
        self.assertGreater(len(lines),8)

    def test_replay(self):
        class Registry:
            def tool(self):
                def wrapper(fn):setattr(self,fn.__name__,fn);return fn
                return wrapper
        m=Registry();target="c"*32+"-2A";src="10:"+target
        applied=[]
        def fake(pid,req):
            if req=="session":return dict(protocol=2,target=target,busy=False,enabled=True,revision=1,units="mm",name="Drawing1"),None
            q=json.loads(req)
            if q["mode"]=="preview":return dict(status="preview",id=q["id"],revision=2,result={}),None
            self.assertEqual(q["revision"],2)
            applied.append(q)
            raise TimeoutError()
        register(m,fake)
        token=m.cad_plan(src,sample)["id"]
        with self.assertRaises(ValueError):m.cad_commit("11:"+target,token)
        self.assertIn("receipt",m.cad_commit(src,token)["status"])
        with self.assertRaises(ValueError):m.cad_commit(src,token)
        self.assertEqual(len(applied),1)

    def test_selection(self):
        class Registry:
            def tool(self):
                def wrapper(fn):setattr(self,fn.__name__,fn);return fn
                return wrapper
        m=Registry();target="d"*32+"-A";src="10:"+target
        handles=[format(i,"X") for i in range(1,501)]
        def fake(pid,req):
            if req=="session":return dict(protocol=2,target=target,busy=False,enabled=True,revision=1,units="mm",name="Drawing1"),None
            q=json.loads(req)
            if q["mode"]=="selection_ids":return dict(handles=handles.copy(),revision=1),None
            self.assertEqual(q["mode"],"preview")
            self.assertEqual(len(q["ops"]),500)
            return dict(status="preview",id=q["id"],revision=2,result=dict(edited=500)),None
        register(m,fake)
        r=m.cad_plan(src,[dict(op="move",hs="selection",dx=0,dy=2)])
        self.assertLess(len(json.dumps(r)),400)
        self.assertEqual(r["selected"],500)
        handles.pop()
        self.assertEqual(m.cad_commit(src,r["id"])["status"],"cancelled")

if __name__=="__main__":unittest.main()

