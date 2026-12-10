from pathlib import Path
import datetime as dt
import sys
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import tsetmc_catalog_refresh as r
A=r.w.t.ISIN
B="IRO1BMLT0001"
C="IRO1ABDI0001"
CODE=r.w.t.CODE
def old():
    return [{"isin":i,"symbol":s,"ins_code":c,"status":"BULK_ID_AND_SYMBOL_CANDIDATE" if c else "NOT_FOUND","verified":False}
            for i,s,c in ((A,"فملی",CODE),(B,"وبملت","123"),(C,"دعبید",None))]
def watch(*extra,code="123"):
    return {"marketwatch":[{"insCode":CODE,"lva":"فملی","insID":A},{"insCode":code,"lva":"وبملت","insID":B},*extra]}
class Tests(unittest.TestCase):
    def test_exact_existing_mapping(self):
        x=r.compare(old(),watch())
        self.assertEqual(x["mapped_unchanged"],2)
        self.assertEqual(x["status"],"MAPPING_UNCHANGED_FOR_MAPPED_SYMBOLS")
    def test_changed_mapped_code_blocks(self):
        x=r.compare(old(),watch(code="999"))
        self.assertEqual(x["status"],"MAPPING_CONFLICT_REVIEW")
        self.assertEqual(x["mapped_changes"][0]["isin"],B)
    def test_missing_symbol_appearance_is_review_only(self):
        x=r.compare(old(),watch({"insCode":"999","lva":"دعبید","insID":C}))
        self.assertEqual(x["status"],"MAPPING_UNCHANGED_FOR_MAPPED_SYMBOLS")
        self.assertEqual(x["missing_mapping_changes"][0]["isin"],C)
        self.assertIsNone(old()[2]["ins_code"])
    def test_disappearing_mapping_blocks(self):
        obj=watch();obj["marketwatch"].pop()
        self.assertEqual(r.compare(old(),obj)["status"],"MAPPING_CONFLICT_REVIEW")
    def test_refresh_due_and_expiry(self):
        t=dt.datetime(2026,12,10,22,5,tzinfo=dt.timezone.utc)
        meta={"catalog_at":t.isoformat()}
        for hours,expected in ((1,False),(24,True),(47,True)):
            with patch.object(r.w,"now",return_value=t+dt.timedelta(hours=hours)):
                self.assertEqual(r.due(meta,1),expected)
                self.assertTrue(r.due(meta,0))
        for hours in (-1,49):
            with patch.object(r.w,"now",return_value=t+dt.timedelta(hours=hours)):
                with self.assertRaisesRegex(ValueError,"CATALOG_AGE"):r.due(meta,1)
if __name__=="__main__":unittest.main()
