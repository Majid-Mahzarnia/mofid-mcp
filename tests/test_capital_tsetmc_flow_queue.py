from pathlib import Path
from unittest.mock import patch
import datetime as dt
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import tsetmc_flow_queue as f
import tsetmc_combined_bootstrap as b
DAY="2026-12-09"
CODE="46348559193224090"
ROW={"isin":"IRO1FOLD0001","ins_code":CODE,"symbol":"فولاد"}
def fixtures():
    price=(DAY,"TRADED",90,110,90,105,108,99,100,5,10000)
    flow={"insCode":CODE,"recDate":20261209,
      "buy_I_Volume":60,"buy_I_Value":6000,"buy_I_Count":3,
      "buy_N_Volume":40,"buy_N_Value":4000,"buy_N_Count":1,
      "sell_I_Volume":40,"sell_I_Value":4000,"sell_I_Count":4,
      "sell_N_Volume":60,"sell_N_Value":6000,"sell_N_Count":2}
    req=[{"name":name,"endpoint":f.ep(CODE,name,DAY),"status":"CAPTURED","http":200,"sha256":"a"*64,"bytes":123,
        "started_at":"2026-12-10T22:24:"+sec+"+00:00"} for name,sec in (("flow-history","25"),("flow-day","31"))]
    return (ROW,{DAY:price},{DAY:price},"b"*64),flow,req
class Tests(unittest.TestCase):
    def test_budget(self):
        for n in range(7):
            self.assertEqual(b.plan(n,True),n<=4)
            self.assertFalse(b.plan(n,False))
        with self.assertRaises(ValueError):b.plan(7,True)
    def test_exact_receipt(self):
        price,flow,req=fixtures()
        with patch.object(f.w,"now",return_value=dt.datetime(2026,12,11,tzinfo=dt.timezone.utc)):
            d=f.evaluate(price,[{"clientType":[flow]},{"clientType":flow}],req,True)
        self.assertEqual(d["status"],"FLOW_CANDIDATES_ONLY")
        self.assertFalse(d["ranking_eligible"])
        self.assertFalse(d["flow_finality_verified"])
    def test_mismatch_retained_not_promoted(self):
        price,flow,req=fixtures();flow["buy_I_Volume"]=59
        with patch.object(f.w,"now",return_value=dt.datetime(2026,12,11,tzinfo=dt.timezone.utc)):
            d=f.evaluate(price,[{"clientType":[flow]},{"clientType":flow}],req,False)
        self.assertEqual(d["status"],"FLOW_AGGREGATE_REVIEW")
        self.assertIsNone(d["daily_comparisons"][0]["metrics"])
    def test_single_conflict_and_time_gate(self):
        price,flow,req=fixtures()
        with patch.object(f.w,"now",return_value=dt.datetime(2026,12,11,tzinfo=dt.timezone.utc)):
            with self.assertRaisesRegex(ValueError,"FLOW_SINGLE_REPLAY"):
                f.evaluate(price,[{"clientType":[flow]},{"clientType":dict(flow,buy_I_Count=4)}],req,False)
            req[1]["started_at"]=req[0]["started_at"]
            with self.assertRaisesRegex(ValueError,"FLOW_CAPTURE_TIMES"):
                f.evaluate(price,[{"clientType":[flow]},{"clientType":flow}],req,False)
if __name__=="__main__":unittest.main()
