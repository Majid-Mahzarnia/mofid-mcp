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
if __name__=="__main__":unittest.main()
