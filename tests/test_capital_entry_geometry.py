from pathlib import Path
import sys
import datetime as dt
import json
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import entry_geometry as g
NOW=dt.datetime(2026,12,10,20,tzinfo=dt.timezone.utc)
DAY="2026-12-09"
BAR=(DAY,100,110,90,100,100)
def payload():
    return {"status":"RESEARCH_SETUP","research_only":True,"candle_date":DAY,"fees_included":False,
        "slippage_included":False,"execution_verified":False,"backtested":False,"included_in_scoring":False,
        "entry_low_irr":99,"entry_high_irr":100,"stop_loss_irr":98,"target_1_irr":115,"market_price_irr":100,
        "risk_percent":2,"reward_percent":15,"risk_reward":7.5}
def row(p,stamp="2026-12-10T12:00:00+00:00"):
    return ("IRO1FOLD0001",stamp,"short",p["status"],json.dumps(p))
class Tests(unittest.TestCase):
    def test_net_cost_veto(self):
        r=g.review(row(payload()),DAY,BAR,NOW)
        self.assertEqual(r["status"],"GEOMETRY_REPLAY_ONLY")
        for cost in r["cost_scenarios"].values():
            self.assertFalse(cost["stop_net_loss_at_most_1"])
            self.assertTrue(cost["target_net_return_above_10"])
        self.assertFalse(r["ranking_eligible"])
        self.assertIsNone(r["entry_exit_recommendation"])
    def test_source_arithmetic_mismatch(self):
        p=payload();p["risk_percent"]=1
        self.assertEqual(g.review(row(p),DAY,BAR,NOW)["reason"],"SOURCE_ARITHMETIC_MISMATCH")
    def test_stale_and_wrong_date(self):
        self.assertEqual(g.review(row(payload(),"2026-12-06T12:00:00+00:00"),DAY,BAR,NOW)["reason"],"STALE_OR_INVALID_OBSERVATION")
        self.assertEqual(g.review(row(payload()),"2026-12-08",BAR,NOW)["reason"],"CANDLE_DATE_OR_VOLUME_REVIEW")
    def test_missing_never_replaced_by_zero(self):
        self.assertIsNone(g.review(None,DAY,BAR,NOW)["cost_scenarios"])
    def test_price_scale_mismatch(self):
        p=payload();p["market_price_irr"]=120
        self.assertEqual(g.review(row(p),DAY,BAR,NOW)["reason"],"ADJUSTED_PRICE_SCALE_REVIEW")
if __name__=="__main__":unittest.main()
