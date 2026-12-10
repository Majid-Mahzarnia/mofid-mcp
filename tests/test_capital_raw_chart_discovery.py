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
    def test_first_party_scope(self):
        for url in ("https://charts.mofidonline.com/x?token=hidden","https://mofidonline.com/x"):
            self.assertTrue(r.first_party_host(url))
            self.assertNotIn("hidden",str(r.frame_origin_details(url)))
        for url in ("https://mofidonline.com.evil.example","https://evil-mofidonline.com","https://charts.mofidonline.com:8443","https://x@charts.mofidonline.com","http://charts.mofidonline.com"):
            self.assertIsNone(r.first_party_host(url))
        self.assertNotIn("third.example",str(r.frame_origin_details("https://third.example/?token=hidden")))
    def test_embedded_origin_and_size_required(self):
        class Element:
            def __init__(self,d):self.d=d
            def evaluate(self,script):return self.d
        class Frame:
            def __init__(self,url,parent=None,d=None):self.url=url;self.parent_frame=parent;self.d=d
            def frame_element(self):return Element(self.d)
        parent=Frame(r.BASE)
        origin="https://charts.mofidonline.com"
        self.assertTrue(r.inspectable(Frame(origin+"/chart",parent,{"origin":origin,"visible":True})))
        self.assertFalse(r.inspectable(Frame(origin,parent,{"origin":origin,"visible":False})))
        self.assertFalse(r.inspectable(Frame(origin,parent,{"origin":r.BASE,"visible":True})))
        self.assertFalse(r.inspectable(Frame(origin,Frame("https://evil.example"),{"origin":origin,"visible":True})))
    def test_blob_scope_and_binding(self):
        blob="blob:https://tg.mofidonline.com/12345678-1234-1234-1234-123456789abc"
        class Frame:
            def __init__(self,url,parent=None,src=None,visible=True,origin=r.BASE):
                self.url=url;self.parent_frame=parent;self.src=src;self.visible=visible;self.origin=origin
            def frame_element(self):
                frame=self
                class Element:
                    def evaluate(self,script):return {"src":frame.src,"visible":frame.visible}
                return Element()
            def evaluate(self,script):return self.origin
        parent=Frame(r.BASE)
        self.assertTrue(r.same_ui_blob(blob))
        self.assertTrue(r.inspectable(Frame(blob,parent,blob)))
        self.assertFalse(r.inspectable(Frame(blob,parent,blob,origin="null")))
        self.assertFalse(r.inspectable(Frame(blob,parent,blob,visible=False)))
        self.assertFalse(r.inspectable(Frame(blob,parent,"about:blank")))
        self.assertFalse(r.inspectable(Frame(blob,Frame("https://evil.example"),blob)))
        self.assertFalse(r.same_ui_blob(blob.replace("tg.mofidonline.com","tg.mofidonline.com.evil.example")))
    def test_price_metadata_and_schema(self):
        url=r.API+r.PRICE_HISTORY
        self.assertEqual(r.price_metadata(url+"?SymbolIsin=IRO1MSMI0001&beforeDays=90&token=secret"),{"symbolisin":"IRO1MSMI0001","beforedays":"90"})
        with self.assertRaises(ValueError):r.price_metadata(url+"?SymbolIsin=IRO1MSMI0001&symbol=IRO1BMLT0001")
        with self.assertRaises(ValueError):r.price_metadata(url+"?beforeDays=90&BeforeDays=20")
        d=r.schema_only({"data":[{"price":123,"secret":"do-not-return"}]})
        self.assertNotIn("do-not-return",str(d))
        self.assertNotIn("123",str(d))
        self.assertEqual(d["fields"]["data"]["count"],1)
if __name__=="__main__":unittest.main()
