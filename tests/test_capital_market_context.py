from pathlib import Path
import sys
import datetime as dt
import json
import sqlite3
import tempfile
from contextlib import closing
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import market_context as m
NOW=dt.datetime(2026,12,10,20,tzinfo=dt.timezone.utc)
ISIN="IRO1FOLD0001"
def flow(day="2026-12-09",time="2026-12-09T15:00:00+00:00",net=10):
    p=dict(zip(m.FIELDS,(200,100,2.0,net)));p["source_precision"]="DISPLAY_ROUNDED"
    return (ISIN,time,day,"MOFID","VALID",200,100,2.0,net,json.dumps(p))
class Tests(unittest.TestCase):
    def test_latest_observation_not_summed(self):
        rows=[flow(net=5),flow(time="2026-12-09T16:00:00+00:00",net=20)]
        chosen,conf,_=m.newest(rows,NOW,lambda r:m.iso_day(r[2]))
        w=m.flow_windows(ISIN,["2026-12-09"],chosen,conf,NOW)
        self.assertEqual(w["1"]["net_retail_money_irr_observed_sum"],20)
        self.assertIsNone(w["5"]["net_retail_money_irr_observed_sum"])
        self.assertFalse(w["1"]["session_final_verified"])
    def test_conflict_and_invalid_power(self):
        chosen,conf,_=m.newest([flow(net=5),flow(net=20)],NOW,lambda r:m.iso_day(r[2]))
        self.assertIn((ISIN,"2026-12-09"),conf)
        self.assertIsNone(m.flow_windows(ISIN,["2026-12-09"],chosen,conf,NOW)["1"]["net_retail_money_irr_observed_sum"])
        row=list(flow());row[7]=3.0
        self.assertEqual(m.flow_value(row,NOW)[1],"BUYER_POWER_MISMATCH")
    def test_breadth_missing_not_flat(self):
        u=[(ISIN,"TEST"),("IRO1BMLT0001","TEST2")]
        maps={(ISIN,1):{"2026-12-08":("2026-12-08",100,100,100,100,1),"2026-12-09":("2026-12-09",110,110,110,110,1)},("IRO1BMLT0001",1):{}}
        r=m.breadth_window(u,maps,["2026-12-08","2026-12-09"],1)
        self.assertEqual(r["positive_fraction_bounds_percent"],[50,100])
        self.assertEqual(r["unavailable"],1);self.assertEqual(r["flat"],0)
    def test_price_match_not_execution(self):
        day="2026-12-09";bar=(day,100,100,100,100,1)
        snap=(ISIN,"2026-12-10T12:00:00+00:00",100,100,1000,day,50)
        r=m.execution({day:bar},{day:bar},snap,day,NOW)
        self.assertEqual(r["status"],"MATCHED_PRICE_EVIDENCE_ONLY")
        self.assertFalse(r["execution_verified"]);self.assertIsNone(r["entry_price"])
    def test_readonly_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"market.db"
            with closing(sqlite3.connect(path)) as db,db:
                db.executescript("CREATE TABLE market_universe(isin TEXT,symbol TEXT,asset_group TEXT); CREATE TABLE daily_candles(isin TEXT,adjusted INTEGER,candle_time INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL);")
                db.execute("INSERT INTO market_universe VALUES(?, 'TEST','EQUITY')",(ISIN,))
                for i in range(25):
                    t=int((dt.datetime(2026,11,1,tzinfo=dt.timezone.utc)+dt.timedelta(days=i)).timestamp())
                    for adj in (0,1):db.execute("INSERT INTO daily_candles VALUES(?,?,?,100,100,100,100,1)",(ISIN,adj,t))
            before=path.read_bytes()
            r=m.run(path,NOW)
            self.assertEqual(r["scope"]["observed_calendar_dates"],25)
            self.assertEqual(r["breadth"]["20"]["flat"],1)
            self.assertEqual(r["flow_complete_observed_windows"]["1"],0)
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(r["market_regime"],"UNKNOWN")
if __name__=="__main__":unittest.main()
