from pathlib import Path
import datetime as dt
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import tsetmc_evidence_audit as p
class Tests(unittest.TestCase):
    def test_last_not_closing(self):
        day="2026-12-09"
        raw=(day,"TRADED",100,110,90,105,108,99,1000,5,105000)
        result,_=p.compare({day:raw},{day:(100,110,90,108,1000)}, {},["2026-07-25"])
        self.assertEqual(result["close_equals_last"],1)
        self.assertEqual(result["close_equals_closing"],0)
        self.assertEqual(result["after_latest_event_ohl_last_exact"],1)
    def test_missing_not_matching(self):
        day="2026-12-09"
        raw=(day,"TRADED",100,110,90,105,108,99,1000,5,105000)
        result,latest=p.compare({day:raw},{},{},[])
        self.assertEqual(result["traded"],1)
        self.assertEqual(result.get("common_candles",0),0)
        self.assertIsNone(latest["mofid_candle_close"])
    def test_snapshot_exact(self):
        day="2026-12-09"
        raw=(day,"TRADED",100,110,90,105,108,99,1000,5,105000)
        result,_=p.compare({day:raw},{},{day:(dt.datetime.now(dt.timezone.utc),105,108,105000)},[])
        self.assertEqual(result["snapshot_all_exact"],1)
    def test_request_filename_scope(self):
        row={"isin":"IRO1MSMI0001"}
        req={"isin":row["isin"],"purpose":"daily","status":"CAPTURED","http":200,"reason":None,"id":1,"evidence_file":"../bad","sha256":"a"*64}
        with self.assertRaisesRegex(ValueError,"REQUEST_FILENAME"):p.capture(Path("/tmp"),row,req,"daily",[0])
if __name__=="__main__":unittest.main()
