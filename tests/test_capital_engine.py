import datetime as dt
import importlib.util
import json
import math
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
def load(path,name):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module
capital=load(ROOT/"production-src/portfolio-capital/engine.py","capital")
baseline=load(ROOT/"production-src/portfolio-capital/baseline.py","baseline")
NOW=dt.datetime(2026,1,1,12,tzinfo=dt.timezone.utc)
TODAY=NOW.astimezone(capital.TEHRAN).date()

def raw_series(n=350,zeros=()):
    rows=[]
    for i in range(n):
        day=TODAY-dt.timedelta(days=n-i)
        t=int(dt.datetime.combine(day,dt.time(12),tzinfo=capital.TEHRAN).timestamp())
        price=1000*(1.001**i)*(1+0.03*math.sin(i/9))
        rows.append((t,price,price*1.03,price*.97,price*1.002,0 if i in zeros else 1000+i))
    return rows

class CapitalTests(unittest.TestCase):
    def test_calendar_vs_sessions_and_month_end(self):
        self.assertEqual(capital.three_months_before(dt.date(2024,5,31)),dt.date(2024,2,29))
        rows=capital.validated_rows(raw_series(350),TODAY)
        stats=capital.daily_windows(rows,TODAY-dt.timedelta(days=1))
        self.assertEqual(stats["90"]["observations"],90)
        self.assertTrue(stats["calendar_3_months"]["history_covers_start"])
        self.assertEqual(stats["60"]["observations"],60)
        self.assertEqual(stats["20"]["observations"],20)
        for k in ("all","90","30","10","240","5"):
            a=capital.legacy.return_statistics(rows)["windows"][k]
            self.assertEqual(stats[k]["positive_percent"],a["positive_percent"])
            self.assertEqual(stats[k]["cumulative_return_percent"],a["cumulative_return_percent"])

    def test_price_math_and_costs(self):
        for cost in capital.COSTS.values():
            self.assertLess(capital.net_return(100,100,cost),0)
            for k in (0,1,3,5,10,15,20):
                target=capital.target_math(100,cost,k)
                self.assertAlmostEqual(capital.net_return(100,target,cost),k,places=10)

    def test_reject_invalid_ohlc_duplicates_and_future(self):
        r=raw_series(2)
        for bad in ([r[0],r[0]],[(r[0][0],100,99,95,101,100)],[(int((NOW+dt.timedelta(days=3)).timestamp()),100,105,95,101,100)]):
            with self.assertRaises(ValueError):capital.validated_rows(bad,TODAY)
        self.assertEqual(len(capital.validated_rows(r+[(int(NOW.timestamp()),100,105,95,101,100)],TODAY)),2)

    def test_non_overlap_no_lookahead_and_unresolved(self):
        rows=capital.validated_rows(raw_series(350,zeros=(60,)),TODAY)
        samples=capital.historical_proxy(rows,22,capital.COSTS["HIGH_COST"])
        self.assertGreater(len(samples),0)
        self.assertEqual(samples[0]["status"],"UNRESOLVED")
        for a,b in zip(samples,samples[1:]):
            self.assertLess(a["exit_date"],b["signal_date"])
        a=capital.features(rows,59)
        modified=rows[:60]+[(x[0],x[1]*3,x[2]*3,x[3]*3,x[4]*3,x[5]) for x in rows[60:]]
        self.assertEqual(a,capital.features(modified,59))
        summary=capital.summarize_proxy(samples)
        self.assertGreater(summary["unresolved"],0)
        self.assertIsNone(summary["events"]["above_10"]["observed_frequency_percent"])
        self.assertFalse(summary["execution_verified"])

    def test_touch_not_realized_exit(self):
        s=[{"status":"ADJUSTED_PRICE_PROXY","net_return_percent":-2,"mae_percent":-3,"mfe_percent":15,"target10_touch":True,"first_touch_session":3}]
        a=capital.summarize_proxy(s)
        self.assertEqual(a["target10_intrabar_touch_count"],1)
        self.assertEqual(a["target10_exit_above_count"],0)
        self.assertIsNone(a["events"]["above_10"]["nominal_wilson_95_percent"])

    def test_complete_universe_and_readonly(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);db=p/"market.db"
            with sqlite3.connect(db) as c:
                c.execute("CREATE TABLE market_universe(isin TEXT PRIMARY KEY,symbol TEXT,asset_group TEXT)")
                c.executemany("INSERT INTO market_universe VALUES(?,?,?)",[("DEMO00000001","A","EQUITY"),("DEMO00000002","B","FUND"),("DEMO00000003","C","EQUITY")])
                c.execute("CREATE TABLE daily_candles(isin TEXT,candle_time INTEGER,adjusted INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL)")
                c.executemany("INSERT INTO daily_candles VALUES(?,?,1,?,?,?,?,?)",[("DEMO00000001",*r) for r in raw_series(350)])
                c.execute("INSERT INTO daily_candles VALUES(?,?,1,100,90,80,100,100)",("DEMO00000003",raw_series(2)[0][0]))
            before=db.read_bytes()
            r=capital.analyze(db,p/"missing.json",NOW)
            self.assertEqual(r["data_quality"]["universe"],3)
            self.assertEqual(r["decision"],"NO_TRADE")
            self.assertEqual(r["final_ranking"],[])
            self.assertEqual(r["symbols"]["DEMO00000002"]["decision"],"INSUFFICIENT_DATA")
            self.assertIn("INVALID_HISTORY",r["symbols"]["DEMO00000003"]["reasons"][0])
            self.assertTrue(all(v is None for v in r["symbols"]["DEMO00000001"]["future_probabilities"]["22"].values()))
            self.assertEqual(before,db.read_bytes())
            self.assertEqual(r["source_fingerprint"],capital.analyze(db,p/"missing.json",NOW)["source_fingerprint"])
            out=p/"capital-latest.json";capital.atomic_write(out,r)
            self.assertEqual(json.loads(out.read_text())["decision"],"NO_TRADE")
            self.assertEqual(out.stat().st_mode&0o777,0o600)

    def test_old_ranking_identical_full_output(self):
        path=ROOT/"production-src/portfolio-status/statistical_ranking.py"
        before=Path(os.environ.get("LEGACY_RANKING_BASELINE",str(path)))
        rows=[("DEMO00000001","A","Company A","EQUITY",10000,100000000000),
              ("DEMO00000003","A3","Company A","EQUITY",10000,100000000000),
              ("DEMO00000011","B","Company B","EQUITY",10000,100000000000)]
        def item(key,symbol,rsi):
            w={k:{"status":"VALID","positive_percent":60,"cumulative_return_percent":8,"daily_profit_factor":1.5,"maximum_drawdown_percent":-6} for k in ("all","1","3","10","30","90")}
            return {"isin":key,"symbol":symbol,"asset_group":"EQUITY","research":{"status":"VALID","last_candle_date":"2025-12-31","return_statistics":{"available_candles":300,"windows":w},"technical_fields":{"indicators.rsi14":rsi,"indicators.trend":"UPTREND","indicators.volume_ratio":1.5}},"financial_fields":{"eps":100,"pe":10,"gpe":11},"financial_cache_fresh":True}
        symbols={r[0]:item(r[0],r[1],60 if r[1]!="B" else 85) for r in rows}
        result=baseline.compare(before,path,symbols,rows)
        self.assertTrue(result["identical_full_output"])
        self.assertEqual(result["before_git_blob"],result["after_git_blob"])
        self.assertEqual(result["output_candidates"],1)
        print("LEGACY_RANKING_FIXTURE:",json.dumps(result))

if __name__=="__main__":
    unittest.main()
