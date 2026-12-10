import datetime as dt
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import tsetmc_index_pilot as p
TODAY=dt.date(2026,12,11)
def cat():
    return {"indexB1":[{"lVal30":"شاخص كل","insCode":"123"},{"lVal30":"شاخص کل (هم\u200cوزن)","insCode":456}]}
def row(**kw):
    d={"insCode":"123","dEven":20261209,"xNivInuClMresIbs":100};d.update(kw);return d
class Tests(unittest.TestCase):
    def test_exact_live_names(self):
        d=p.catalog(cat());self.assertEqual(d["TEDPIX"]["ins_code"],"123")
        self.assertEqual(d["EQUAL_WEIGHT"]["ins_code"],"456")
    def test_ambiguity_and_missing(self):
        d=cat();d["indexB1"].append(d["indexB1"][0])
        with self.assertRaises(ValueError):p.catalog(d)
        with self.assertRaises(ValueError):p.catalog({"indexB1":[cat()["indexB1"][0]]})
    def test_history_today_excluded(self):
        values,n=p.history({"indexB2":[row(),row(dEven=20261211,xNivInuClMresIbs=1000)]},"123",TODAY)
        self.assertEqual(n,2);self.assertEqual(values,{"2026-12-09":100})
    def test_identity_duplicate_and_zero(self):
        for rows in ([row(insCode="2")],[row(),row()],[row(xNivInuClMresIbs=0)],[row(dEven=20261212)]):
            with self.assertRaises(ValueError):p.history({"indexB2":rows},"123",TODAY)
    def test_returns_no_missing_fill(self):
        d=p.describe({"2026-12-08":100,"2026-12-09":110})
        self.assertAlmostEqual(d["observed_session_returns_percent"]["1"],10)
        self.assertIsNone(d["observed_session_returns_percent"]["5"])
if __name__=="__main__":unittest.main()
