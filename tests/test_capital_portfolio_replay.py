from pathlib import Path
import sys
import datetime as dt
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import portfolio_replay as p
def fixture():
    cal=[(dt.date(2025,1,1)+dt.timedelta(days=i)).isoformat() for i in range(180)]
    maps={}
    for isin in ("A","B","C"):
        maps[isin]={day:(day,100+i,100+i,100+i,100+i,1) for i,day in enumerate(cal)}
    return maps,cal
class Tests(unittest.TestCase):
    def test_future_changes_do_not_change_selection(self):
        maps,cal=fixture()
        first=p.signal_candidates(maps,cal,100)
        maps["A"][cal[101]]=(cal[101],1,1,1,1,1)
        self.assertEqual(p.signal_candidates(maps,cal,100),first)
    def test_missing_selected_outcome_not_dropped(self):
        maps,cal=fixture();del maps["A"][cal[102]]
        x=p.basket(["A","B"],maps,cal[100],cal[101:106],(0,0,0))
        self.assertEqual(x["unresolved"],1)
        self.assertIsNone(x["terminal_return_percent"])
        self.assertIsNone(p.summarize([{"x":x}],"x")["compound_return_percent"])
    def test_cash_proxy(self):
        maps,cal=fixture()
        self.assertEqual(p.basket([],maps,cal[100],cal[101:106],(0,0,0))["terminal_return_percent"],0)
    def test_missing_lookback_excluded_not_zero(self):
        maps,cal=fixture();del maps["B"][cal[99]]
        selected,reason,ready=p.signal_candidates(maps,cal,100)
        self.assertTrue(ready)
        self.assertEqual([x[0] for x in selected],["A","C"])
        self.assertEqual(reason["MISSING_LOOKBACK_OR_ZERO_VOLUME"],1)
    def test_chronological_split_no_approval(self):
        maps,cal=fixture();x=p.evaluate(maps,cal,22)
        self.assertGreater(x["blocks"],0)
        self.assertFalse(x["independent_holdout_verified"])
        self.assertFalse(x["sample_floor_met"])
        self.assertTrue(all(a["exit_date"]<b["signal_date"] for a,b in zip(x["observations"],x["observations"][1:])))
if __name__=="__main__":unittest.main()
