from pathlib import Path
import datetime as dt
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import tsetmc_multi_flow_pilot as p
TODAY=dt.date(2026,12,11)
CODE="46348559193224090"
DAY="2026-12-09"
def flow(**kw):
    d={"insCode":CODE,"recDate":20261209,
       "buy_I_Volume":60,"buy_I_Value":6000,"buy_I_Count":3,
       "buy_N_Volume":40,"buy_N_Value":4000,"buy_N_Count":1,
       "sell_I_Volume":40,"sell_I_Value":4000,"sell_I_Count":4,
       "sell_N_Volume":60,"sell_N_Value":6000,"sell_N_Count":2}
    d.update(kw);return d
class Tests(unittest.TestCase):
    def test_generic_identity(self):
        r=p.f.record(flow(),TODAY,CODE)
        self.assertEqual(r["date"],DAY)
        with self.assertRaises(ValueError):p.f.record(flow(),TODAY)
        with self.assertRaises(ValueError):p.f.Client(Path("/tmp"),"../other")
    def test_generic_history(self):
        rows,n=p.f.history({"clientType":[flow()]},TODAY,DAY,DAY,CODE)
        self.assertEqual(n,1);self.assertEqual(rows[DAY]["buy_I_Value"],6000)
    def test_price_tuple_and_missing(self):
        raw=(DAY,"TRADED",90,110,90,105,108,99,100,5,10000)
        d=p.compare({DAY:raw},{DAY:raw},{DAY:p.f.record(flow(),TODAY,CODE)})
        self.assertEqual(d["comparison_counts"],{"EXACT_AGGREGATE_MATCH":1})
        self.assertEqual(d["windows"]["1"]["net_retail_money_source_value"],2000)
        self.assertEqual(p.compare({DAY:raw},{DAY:raw},{})["comparison_counts"],{"FLOW_MISSING":1})
if __name__=="__main__":unittest.main()
