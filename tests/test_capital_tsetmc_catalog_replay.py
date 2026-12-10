from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import tsetmc_catalog_replay as r
def anchor(**kwargs):
    d={"insCode":r.t.CODE,"lva":"فملي","lvc":"ملی صنایع مس ایران","insID":r.t.ISIN}
    d.update(kwargs);return d
class Tests(unittest.TestCase):
    def test_real_alias_candidate(self):
        obj,e=r.normalize({"marketwatch":[anchor()]})
        self.assertEqual(e["symbol_field"],"lva")
        self.assertEqual(e["isin_field"],"insID")
        rows,_=r.c.map_universe([(r.t.ISIN,r.t.SYMBOL)],obj)
        self.assertEqual(rows[0]["status"],"BULK_ID_AND_SYMBOL_CANDIDATE")
        self.assertFalse(rows[0]["verified"])
    def test_no_isin_remains_symbol_only(self):
        obj,e=r.normalize({"marketwatch":[anchor(insID="123")]})
        self.assertIsNone(e["isin_field"])
        rows,_=r.c.map_universe([(r.t.ISIN,r.t.SYMBOL)],obj)
        self.assertEqual(rows[0]["status"],"SYMBOL_ONLY_CANDIDATE")
        self.assertFalse(rows[0]["verified"])
    def test_anchor_missing_or_ambiguous(self):
        for rows in ([anchor(insCode="1")],[anchor(),anchor()],[anchor(lvc="فملی")],[anchor(lva="other")],[anchor(id=r.t.ISIN)]):
            with self.assertRaises(ValueError):r.normalize({"marketwatch":rows})
    def test_other_rows_not_normalized_by_guess(self):
        obj,_=r.normalize({"marketwatch":[anchor(),{"insCode":"555","lvc":"وبملت","id":"IRO1BMLT0001"}]})
        rows,_=r.c.map_universe([("IRO1BMLT0001","وبملت")],obj)
        self.assertEqual(rows[0]["status"],"NOT_FOUND")
if __name__=="__main__":unittest.main()
