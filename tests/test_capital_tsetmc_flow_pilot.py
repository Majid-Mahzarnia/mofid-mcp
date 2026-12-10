from pathlib import Path
import sys
import unittest
import datetime as dt
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import tsetmc_flow_pilot as p
TODAY=dt.date(2026,12,11)
DAY="2026-12-09"
PRICE={"qTotTran5J":100,"qTotCap":10000}
def row(**kw):
    d={"insCode":p.t.CODE,"recDate":20261209,
       "buy_I_Volume":60,"buy_I_Value":6000,"buy_I_Count":3,
       "buy_N_Volume":40,"buy_N_Value":4000,"buy_N_Count":1,
       "sell_I_Volume":40,"sell_I_Value":4000,"sell_I_Count":4,
       "sell_N_Volume":60,"sell_N_Value":6000,"sell_N_Count":2}
    d.update(kw);return d
class Tests(unittest.TestCase):
    def test_exact_metrics(self):
        r=p.comparison(PRICE,p.record(row(),TODAY))
        self.assertEqual(r["status"],"EXACT_AGGREGATE_MATCH")
        self.assertEqual(r["metrics"]["buyer_power"],2)
        self.assertEqual(r["metrics"]["net_retail_money_source_value"],2000)
    def test_mismatch_and_missing(self):
        r=p.comparison(PRICE,p.record(row(buy_I_Volume=59),TODAY))
        self.assertEqual(r["status"],"AGGREGATE_MISMATCH");self.assertIsNone(r["metrics"])
        self.assertIsNone(p.comparison(PRICE,None)["metrics"])
    def test_zero_count_not_divided(self):
        r=p.comparison(PRICE,p.record(row(buy_I_Count=0),TODAY))
        self.assertEqual(r["status"],"GROUP_COUNT_VALUE_REVIEW")
    def test_integer_contract(self):
        for v in (None,True,-1,1.5,float("nan"),float("inf"),float(2**53)):
            with self.assertRaises(ValueError):p.integer(v)
        self.assertEqual(p.integer(100.0),100)
    def test_identity_date_duplicate(self):
        for r in (row(insCode="1"),row(recDate=20261212)):
            with self.assertRaises(ValueError):p.record(r,TODAY)
        with self.assertRaisesRegex(ValueError,"FLOW_DUPLICATE_DATE"):
            p.history({"clientType":[row(),row()]},TODAY,DAY,DAY)
    def test_window_no_zero_fill(self):
        items={DAY:p.comparison(PRICE,p.record(row(),TODAY))}
        d=p.windows([DAY],items)
        self.assertEqual(d["1"]["net_retail_money_source_value"],2000)
        self.assertIsNone(d["5"]["net_retail_money_source_value"])
        self.assertEqual(d["5"]["status"],"INSUFFICIENT_EVIDENCE")
    def test_all_zero_group_has_undefined_power(self):
        r=p.comparison(PRICE,p.record(row(buy_I_Volume=0,buy_I_Value=0,buy_I_Count=0,buy_N_Volume=100,buy_N_Value=10000),TODAY))
        self.assertEqual(r["status"],"EXACT_AGGREGATE_MATCH")
        self.assertIsNone(r["metrics"]["buyer_power"])
if __name__=="__main__":unittest.main()
