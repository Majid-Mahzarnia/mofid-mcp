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
                c.executemany("INSERT INTO market_universe VALUES(?,?,?)",[("DEMO00000001","A","EQUITY"),("DEMO00000002","B","FUND"),("DEMO00000003","C","EQUITY"),("DEMO00000004","NEW","EQUITY"),("DEMO00000005","ONE","EQUITY")])
                c.execute("CREATE TABLE daily_candles(isin TEXT,candle_time INTEGER,adjusted INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL)")
                c.executemany("INSERT INTO daily_candles VALUES(?,?,1,?,?,?,?,?)",[("DEMO00000001",*r) for r in raw_series(350)])
                c.execute("INSERT INTO daily_candles VALUES(?,?,1,100,90,80,100,100)",("DEMO00000003",raw_series(2)[0][0]))
                c.executemany("INSERT INTO daily_candles VALUES(?,?,1,?,?,?,?,?)",[("DEMO00000004",*r) for r in raw_series(7)])
                c.executemany("INSERT INTO daily_candles VALUES(?,?,1,?,?,?,?,?)",[("DEMO00000005",*r) for r in raw_series(1)])
            before=db.read_bytes()
            r=capital.analyze(db,p/"missing.json",NOW)
            self.assertEqual(r["data_quality"]["universe"],5)
            self.assertEqual(r["history_scope"]["maximum_calendar_months"],6)
            self.assertLess(r["symbols"]["DEMO00000001"]["valid_completed_bars"],200)
            self.assertEqual(r["symbols"]["DEMO00000001"]["stored_candles_total"],350)
            self.assertEqual(r["symbols"]["DEMO00000004"]["valid_completed_bars"],7)
            self.assertEqual(r["symbols"]["DEMO00000004"]["opportunity_watch"]["status"],"NEW_OPPORTUNITY_WATCHLIST")
            self.assertEqual(r["symbols"]["DEMO00000005"]["opportunity_watch"]["observed_returns"],0)
            self.assertEqual(r["new_opportunity_watchlist"]["count"],2)
            self.assertEqual(r["symbols"]["DEMO00000004"]["opportunity_intelligence"]["path"],"EMERGING_RESEARCH")
            self.assertEqual(sum(r["opportunity_research"]["path_counts"].values()),5)
            self.assertEqual(r["opportunity_lifecycle"]["status"],"BASELINE_ONLY")
            self.assertFalse(r["symbols"]["DEMO00000004"]["calendar_filter"]["passed"])
            self.assertFalse(r["symbols"]["DEMO00000004"]["opportunity_watch"]["actionable"])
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

    def test_shared_time_blocks_not_independent_rows(self):
        rows=capital.validated_rows(raw_series(180),TODAY)
        days=[x[0] for x in rows]
        c=capital.cross
        self.assertEqual(capital.months_before(dt.date(2024,8,31),6),dt.date(2024,2,29))
        self.assertIsNone(c.group_key("EQUITY",1,"DEMO00000003"))
        self.assertIsNone(c.group_key("EQUITY",None,"DEMO00000001"))
        samples=c.collect(rows,days,22,capital.COSTS["HIGH_COST"],capital.features,capital.net_return)
        self.assertGreater(len(samples),0)
        self.assertTrue(all(x["status"]=="ADJUSTED_PRICE_PROXY" for x in samples))
        members={str(i):samples for i in range(100)}
        r=c.evaluate({22:{("EQUITY",1):members}},days)["horizons"]["22"]
        g=r["groups"][0]
        self.assertEqual(g["scheduled_rows"],100*len(samples))
        self.assertEqual(g["distinct_market_time_blocks"],len(samples))
        self.assertFalse(g["evidence_floor_met"])
        self.assertFalse(r["fitted_model"])
        self.assertEqual(r["forecast_status"],"UNKNOWN")
        self.assertFalse(set(r["split"]["train"]) & set(r["split"]["final"]))
        missing=c.collect(rows[1:60],days,22,capital.COSTS["HIGH_COST"],capital.features,capital.net_return)
        self.assertTrue(all(x["status"]=="UNRESOLVED" for x in missing))
        r2=c.evaluate({22:{("EQUITY",1):{"A":samples,"B":missing}}},days)["horizons"]["22"]["groups"][0]
        self.assertGreater(r2["unresolved_rows"],0)

    def test_opportunity_paths_and_liquidity(self):
        o=capital.opportunities
        rows=capital.validated_rows(raw_series(7),TODAY)
        asof=rows[-1][0]
        record=(NOW.isoformat(),100,101,5000000,asof,70)
        r={"isin":"DEMO00000001","asset_group":"EQUITY","calendar_filter":{"passed":False},
           "opportunity_watch":{"status":"NEW_OPPORTUNITY_WATCHLIST"}}
        result=o.inspect(r,rows,asof,[x[0] for x in rows],record,NOW,capital.legacy.parse_date)
        self.assertEqual(result["path"],"EMERGING_RESEARCH")
        self.assertEqual(result["identity"],"PRIMARY_EQUITY_CANDIDATE")
        self.assertEqual(result["liquidity"]["status"],"OBSERVED_SNAPSHOT_ONLY")
        self.assertIsNone(result["momentum"]["returns_percent"]["20"])
        self.assertIsNotNone(result["momentum"]["returns_percent"]["5"])
        self.assertIsNone(result["entry_quality"]["ideal_entry_irr"])
        self.assertFalse(result["actionable"])
        self.assertEqual(result["decision"],"NO_TRADE")
        stale=((NOW-dt.timedelta(days=2)).isoformat(),100,101,5000000,asof,70)
        self.assertEqual(o.liquidity(stale,asof,NOW,capital.legacy.parse_date)["status"],"UNKNOWN")
        self.assertEqual(o.classification("DEMO00000003","EQUITY"),"EQUITY_IDENTITY_REVIEW")
        self.assertEqual(o.classification("DEMO00000001","UNCLASSIFIED_UNIT_18"),"OTHER_ASSET_IDENTITY_REVIEW")
        r["calendar_filter"]["passed"]=True
        self.assertEqual(o.inspect(r,rows,asof,[x[0] for x in rows],record,NOW,capital.legacy.parse_date)["path"],"ESTABLISHED_RESEARCH")
        self.assertEqual(o.inspect(r,rows[:-1],asof,[x[0] for x in rows],record,NOW,capital.legacy.parse_date)["path"],"DATA_REVIEW")
        old={"schema_version":"capital.1","model_version":"0.3.0-research","decision":"NO_TRADE","symbols":{"A":{"opportunity_intelligence":{"path":"DATA_REVIEW"}}}}
        self.assertEqual(o.transitions({"A":{"opportunity_intelligence":result}},old)["changes"][0]["after"],"EMERGING_RESEARCH")
        self.assertEqual(o.transitions({},None)["status"],"BASELINE_ONLY")

    def test_capital_policy_cannot_approve(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"policy.json"
            p.write_text(json.dumps({"loss_limit_percent":0.5,"max_probability_any_loss_percent":5,"max_probability_loss_above_limit_percent":1,"max_expected_shortfall95_loss_percent":1,"min_probability_profit_above_10_percent":80}))
            policy=capital.policy.load_policy(p)
            self.assertEqual(policy["loss_limit_percent"],0.5)
            self.assertEqual(capital.policy.gate(policy,{"status":"OK","system_health":"OK"},True)["decision"],"NO_TRADE")
            p.write_text('{"strategy_approved":true}')
            with self.assertRaises(ValueError):capital.policy.load_policy(p)
            p.write_text('{"loss_limit_percent":-1}')
            with self.assertRaises(ValueError):capital.policy.load_policy(p)

    def test_temporal_frozen_holdout_and_unresolved(self):
        from unittest.mock import patch
        v=capital.validation
        samples=[]
        start=dt.date(2010,1,1)
        for i in range(75):
            signal=start+dt.timedelta(days=i*25)
            samples.append({"signal_date":signal.isoformat(),"exit_date":(signal+dt.timedelta(days=22)).isoformat(),
                "status":"ADJUSTED_PRICE_PROXY","net_return_percent":-4 if i%3==0 else 12,
                "features":{k:float(i)*(j+1)+math.sin(i/5+j) for j,k in enumerate(capital.FEATURES)}})
        seen=[]
        original=v.fit_predict
        def spy(train,features):
            seen.append((len(train),max(x["exit_date"] for x in train),features))
            return original(train,features)
        with patch.object(v,"fit_predict",side_effect=spy):
            r=v.evaluate(samples)
        self.assertEqual(r["initial_train"],45)
        self.assertEqual(r["final_segment"],15)
        self.assertEqual(r["frozen_final_segment"]["evaluated"],15)
        self.assertEqual(r["frozen_final_segment"]["status"],"RETROSPECTIVE_PROXY_ONLY")
        self.assertTrue(all(x[0]==60 for x in seen[-15:]))
        self.assertTrue(all(x[1]<samples[60]["signal_date"] for x in seen[-15:]))
        self.assertFalse(r["independent_holdout_verified"])
        self.assertFalse(r["production_strategy_approved"])
        self.assertFalse(r["frozen_final_segment"]["calibration_verified"])
        samples[-1]["status"]="UNRESOLVED"
        q=v.evaluate(samples)
        self.assertEqual(q["frozen_final_segment"]["unresolved"],1)
        self.assertIsNone(q["frozen_final_segment"]["events"]["above_10"]["brier_matched"])
        samples[0]["exit_date"]=samples[1]["signal_date"]
        with self.assertRaises(ValueError):v.evaluate(samples)

    def test_private_portfolio_review_no_automatic_exit_or_leak(self):
        module=load(ROOT/"production-src/portfolio-capital/portfolio_review.py","private_review")
        report={"status":"OK","provider":"MOFID","mode":"REAL_CACHED_REPORT","currency":"IRR",
                "generated_at":dt.datetime.now(dt.timezone.utc).isoformat(),
                "portfolio":[{"symbol":"كيان","quantity":100,"market_price":1000,
                              "average_price":900,"break_even_price":920,"unrealized_profit":8000}]}
        research={"source_timestamp":"2025-12-31","symbols":{"DEMO00000001":{"symbol":"کیان","calendar_filter":{"passed":True}}}}
        result=module.review(report,research)
        self.assertEqual(result["status"],"RESEARCH_ONLY")
        self.assertEqual(result["holdings"][0]["match_status"],"EXACT_NORMALIZED_SYMBOL")
        self.assertEqual(result["holdings"][0]["action"],"WAIT_FOR_CONFIRMATION")
        self.assertIsNone(result["holdings"][0]["probability_profit_above_10"])
        self.assertEqual(result["replacement_candidates"],[])
        self.assertEqual(result["orders"],[])
        research["symbols"]["DEMO00000002"]={"symbol":"کیان"}
        self.assertEqual(module.review(report,research)["holdings"][0]["match_status"],"AMBIGUOUS_OR_UNAVAILABLE")
        report["generated_at"]="2020-01-01T00:00:00+00:00"
        self.assertEqual(module.review(report,research)["status"],"STALE_PORTFOLIO")
        self.assertEqual(module.review(report,research)["holdings"],[])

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
