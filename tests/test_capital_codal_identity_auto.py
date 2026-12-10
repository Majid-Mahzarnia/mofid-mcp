import datetime as dt
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
import identity_auto as a
import discovery as d
class Tests(unittest.TestCase):
    def test_due_by_oldest_source(self):
        now=dt.datetime(2026,12,10,tzinfo=dt.timezone.utc)
        def mapping(age,age2):
            return {"market_export_at":(now-dt.timedelta(seconds=age)).isoformat(),
                    "catalog_discovery_at":(now-dt.timedelta(seconds=age2)).isoformat()}
        self.assertEqual(a.status(mapping(0,a.DUE-1),now)[0],"NOT_DUE")
        self.assertEqual(a.status(mapping(0,a.DUE),now)[0],"DUE")
        self.assertEqual(a.status(mapping(a.DUE+1,0),now)[0],"DUE")
        self.assertEqual(a.status(mapping(0,a.DUE),now,True)[0],"REVIEW_REQUIRED")
        with self.assertRaisesRegex(d.Stop,"CLOCK_REVIEW"):a.status(mapping(-1,0),now)
    def test_stale_map_still_requires_refresh(self):
        now=dt.datetime(2026,12,10,tzinfo=dt.timezone.utc)
        old=(now-dt.timedelta(days=8)).isoformat()
        self.assertEqual(a.status({"market_export_at":old,"catalog_discovery_at":old},now)[0],"DUE")
if __name__=="__main__":unittest.main()
