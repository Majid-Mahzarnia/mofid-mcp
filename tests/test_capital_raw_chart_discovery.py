from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import raw_chart_discovery as r
URL=r.BASE+r.CHART
class Tests(unittest.TestCase):
    def test_metadata_only(self):
        q=r.metadata(URL+"?symbol=IRO1MSMI0001&resolution=D&adjusted=false&token=secret")
        self.assertEqual(q,{"symbol":"IRO1MSMI0001","resolution":"D","adjusted":"false"})
    def test_duplicate_and_invalid(self):
        for suffix in ("?adjusted=true&adjusted=false","?symbol=secret","?resolution=weird%20value"):
            with self.assertRaises(ValueError):r.metadata(URL+suffix)
    def test_origin(self):
        for url in ("http://tg.mofidonline.com"+r.CHART,"https://tg.mofidonline.com.evil.test"+r.CHART,"https://x@tg.mofidonline.com"+r.CHART):
            with self.assertRaises(ValueError):r.metadata(url)
if __name__=="__main__":unittest.main()
