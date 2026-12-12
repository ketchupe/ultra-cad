import tempfile, unittest, math, os
from pathlib import Path
import ezdxf
from offline import create
from plans import expand
from repair import repair
from architecture import layout_copy,analyze
from test_workflow import sample

class Repairs(unittest.TestCase):
    def test_jitter(self):
        from geometry import inspect
        import numpy as np
        seq=np.arange(500)*.001
        def strokes(y):return np.column_stack((y*0,y,y*0+100,y))
        self.assertFalse(inspect(strokes(seq))[1])
        region=inspect(strokes(np.random.default_rng(18).normal(0,.1,500)))[1][0]
        self.assertEqual(region["reason"],"uneven_spacing")

    def test_history(self):
        from history import patterns,log,history
        from unittest.mock import patch
        with patch.dict(os.environ,{"ULTRACAD_HISTORY":str(self.src.with_suffix(".sqlite3"))}):
            self.d.saveas(self.src)
            self.assertFalse(patterns(self.src,analyze,False)["cached"])
            self.assertTrue(patterns(self.src,analyze,False)["cached"])
            self.m.add_line((0,0),(100,0))
            self.d.saveas(self.src)
            self.assertFalse(patterns(self.src,analyze,False)["cached"])
            log("job","id","submitted",500)
            self.assertEqual(history("job")["rows"][0]["status"],"submitted")
            log("job","id","committed",0)
            self.assertEqual(history()["rows"][0]["count"],500)
            self.assertEqual(history()["rows"][0]["status"],"committed")
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.src=Path(self.tmp.name)/"in.dxf"
        self.out=self.src.with_name("out.dxf")
        self.d=ezdxf.new("R2018",units=4)
        self.m=self.d.modelspace()
    def tearDown(self):self.tmp.cleanup()
    def chain(self,pts,l="0"):
        for a,b in zip(pts,pts[1:]):self.m.add_line(a,b,dxfattribs={"layer":l})
    def arc(self):
        pts=[(1234567+500*math.cos(math.pi*i/128),87654+500*math.sin(math.pi*i/128),10) for i in range(65)]
        self.chain(list(reversed(pts)))
        return pts
    def test_arc(self):
        pts=self.arc();self.d.saveas(self.src)
        content=self.src.read_bytes()
        self.assertFalse(repair(self.src,.01,mode="arcs")["replacements"])
        preview=repair(self.src,.05,mode="arcs")
        self.assertEqual(preview["replacements"],{"arc":1})
        report=repair(self.src,.05,output=self.out,preview=preview["preview"],mode="arcs")
        e=ezdxf.readfile(self.out).modelspace().query("ARC")[0]
        self.assertAlmostEqual(e.dxf.radius,500,places=6)
        self.assertLess(math.dist(e.start_point,pts[0]),1e-6)
        self.assertLess(math.dist(e.end_point,pts[-1]),1e-6)
        self.assertEqual(self.src.read_bytes(),content)
        self.assertLess(report["max_deviation_bound"],.05)
    def test_reject(self):
        self.d.layers.add("Section2")
        self.chain([(0,0),(1,0),(2,0)],"Section2")
        self.chain([(0,1),(1,1),(2,1)])
        self.chain([(1,1),(1,3)])
        self.chain([(0,4),(1,4),(2,4.00001)])
        self.chain([(0,6),(1,6),(1,7),(0,7),(0,6)])
        self.chain([(0,8,0),(1,8,0),(2,8,1)])
        self.d.saveas(self.src)
        self.assertEqual(repair(self.src,.05,mode="both")["source_lines"],0)
    def test_stale(self):
        self.chain([(0,0),(10,0),(20,0)])
        self.d.saveas(self.src)
        p=repair(self.src,.05)
        self.assertEqual(p["source_lines"],2)
        self.m.add_line((10,0),(10,5))
        self.d.saveas(self.src)
        with self.assertRaises(ValueError):repair(self.src,.05,output=self.out,preview=p["preview"])
        self.assertFalse(self.out.exists())
    def test_lines(self):
        self.chain([(0,0),(10,0),(30,0),(40,0)])
        self.chain([(0,0.01),(10,.01)])
        self.d.saveas(self.src)
        p=repair(self.src,.02)
        self.assertEqual(len(p["near_pairs_review_only"]),1)
        repair(self.src,.02,output=self.out,preview=p["preview"])
        self.assertEqual(len(ezdxf.readfile(self.out).modelspace()),2)
    def test_arch(self):
        create("",expand(sample),self.src)
        a=analyze(ezdxf.readfile(self.src))
        self.assertEqual(a["hypotheses"]["stair_run"],1)
        self.assertEqual(a["hypotheses"]["door_swing"],1)
        self.assertIn(200,[v for _,v in a["examples_mm"]["parallel_wall_edges"]])
        with self.assertRaises(ValueError):layout_copy(self.src,self.out,"Proof","A3",1,10,False,None)
        layout_copy(self.src,self.out,"Proof","A3",20,10,False,None)
        d=ezdxf.readfile(self.out)
        self.assertEqual(d.layouts.get("Proof").dxf.paper_width,420)
        self.assertEqual(len(d.modelspace()),len(ezdxf.readfile(self.src).modelspace()))
    def test_metric(self):
        self.d.units=6
        self.chain([(0,0),(10,0),(10,5)])
        self.d.saveas(self.src)
        res=layout_copy(self.src,self.out,"Proof","A3",50,10,False,None)
        v=ezdxf.readfile(self.out).entitydb[res["viewport"]]
        self.assertAlmostEqual(v.dxf.height/v.dxf.view_height,20)
if __name__=="__main__":unittest.main()
