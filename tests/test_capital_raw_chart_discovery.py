from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import raw_chart_discovery as r
URL=r.API+r.CHART
class Tests(unittest.TestCase):
    def test_metadata_only(self):
        q=r.metadata(URL+"?symbol=IRO1MSMI0001&resolution=D&adjusted=false&token=secret")
        self.assertEqual(q,{"symbol":"IRO1MSMI0001","resolution":"D","adjusted":"false"})
    def test_duplicate_and_invalid(self):
        for suffix in ("?adjusted=true&adjusted=false","?symbol=secret","?resolution=weird%20value"):
            with self.assertRaises(ValueError):r.metadata(URL+suffix)
    def test_origin(self):
        for url in ("http://mofidonline.com"+r.CHART,"https://mofidonline.com.evil.test"+r.CHART,"https://x@mofidonline.com"+r.CHART,r.BASE+r.CHART):
            with self.assertRaises(ValueError):r.metadata(url)
    def test_ui_api_origin_separation(self):
        self.assertTrue(r.trusted(r.BASE))
        self.assertFalse(r.trusted(r.API))
        self.assertTrue(r.trusted(r.API,"mofidonline.com"))
        self.assertFalse(r.trusted(r.BASE,"mofidonline.com"))
    def test_frame_origin_and_inheritance(self):
        class Frame:
            def __init__(self,url,parent=None):
                self.url=url;self.parent_frame=parent
        ui=Frame(r.BASE+"/chart?secret=hidden")
        api=Frame(r.API+"/chart",ui)
        other=Frame("https://third.example/chart?token=hidden",ui)
        self.assertEqual(r.frame_origin(other.url),"OTHER_HTTPS_ORIGIN")
        self.assertTrue(r.inspectable(ui))
        self.assertTrue(r.inspectable(api))
        self.assertTrue(r.inspectable(Frame("about:blank",api)))
        self.assertFalse(r.inspectable(Frame("about:srcdoc",other)))
        self.assertFalse(r.inspectable(Frame("about:blank")))
        self.assertFalse(r.inspectable(other))
        self.assertFalse(r.inspectable(Frame("blob:https://tg.mofidonline.com/unknown")))
if __name__=="__main__":unittest.main()
