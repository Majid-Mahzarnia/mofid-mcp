from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import tsetmc_catalog_pilot as p
A="IRO1MSMI0001";B="IRO1BMLT0001"
def row(c="123",i=A,s="فملی"):return {"insCode":c,"instrumentID":i,"lVal18AFC":s}
def mapped(universe,*rows):return p.map_universe(universe,{"marketwatch":list(rows)})[0]
class Tests(unittest.TestCase):
    def test_exact_identity_candidate(self):
        r=mapped([(A,"فملی")],row(s="فملي"))[0]
        self.assertEqual(r["status"],"BULK_ID_AND_SYMBOL_CANDIDATE");self.assertFalse(r["verified"])
    def test_missing_isin_not_promoted(self):
        r=mapped([(A,"فملی")],row(i=None))[0]
        self.assertEqual(r["status"],"SYMBOL_ONLY_CANDIDATE");self.assertFalse(r["verified"])
    def test_name_conflict(self):
        self.assertEqual(mapped([(A,"فملی")],row(s="وبملت"))[0]["status"],"BULK_IDENTITY_CONFLICT")
        self.assertEqual(mapped([(A,"فملی")],row(i=B))[0]["status"],"SYMBOL_AMBIGUOUS_OR_CONFLICT")
    def test_multiple_codes(self):
        self.assertEqual(mapped([(A,"فملی")],row(),row(c="456"))[0]["status"],"BULK_IDENTITY_CONFLICT")
    def test_local_collision(self):
        r=mapped([(A,"فملی"),(B,"فملی")],row(i=None))
        self.assertTrue(all(x["status"]=="LOCAL_MAPPING_COLLISION" and x["ins_code"] is None for x in r))
    def test_missing_not_delisting(self):
        self.assertEqual(mapped([(A,"فملی")],row(i=B,s="وبملت"))[0]["status"],"NOT_FOUND")
    def test_info_match_and_conflict(self):
        r={"ins_code":"123","isin":A,"symbol":"فملی"}
        info=row();info.update(yVal="300",flow=1)
        self.assertEqual(p.confirm({"instrumentInfo":info},r),"EXACT_INFO_IDENTITY_MATCH")
        info["instrumentID"]=B
        self.assertEqual(p.confirm({"instrumentInfo":info},r),"INFO_IDENTITY_CONFLICT")
    def test_float_code_rejected(self):
        self.assertIsNone(p.code(123.0));self.assertIsNone(p.code(True))
if __name__=="__main__":unittest.main()
