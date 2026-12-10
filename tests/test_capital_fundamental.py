#!/usr/bin/env python3
"""Independent fundamental evidence tests with synthetic SQLite only."""
import datetime as dt
import importlib.util
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("fundamental_audit",ROOT/"production-src/portfolio-capital/fundamental/audit.py")
a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a)
NOW=dt.datetime(2026,12,10,12,tzinfo=dt.timezone.utc)
class FundamentalTests(unittest.TestCase):
    def test_identity_freshness_and_ratio(self):
        isin="DEMO00000001"
        raw=json.dumps({"isSuccess":True,"data":{"symbolIsin":isin,"eps":100,"pe":5,"gpe":10,"dpsValue":120,"fiscalYear":"1405/12/29"}})
        u=(isin,"TEST","EQUITY",1)
        item,_=a.audit_symbol(u,(NOW.timestamp()-10,raw),[(NOW-dt.timedelta(days=30),80),(NOW,100)],NOW)
        self.assertEqual(item["status"],"FRESH_RATIO_RESEARCH_ONLY")
        self.assertEqual(item["metrics"]["earnings_yield_percent_indicative"],20)
        self.assertEqual(item["metrics"]["source_group_pe_discount_percent"],50)
        self.assertEqual(item["metrics"]["observed_eps_change_percent"],25)
        self.assertIn("DPS_EPS_PERIOD_ALIGNMENT_REQUIRED",item["warnings"])
        self.assertIsNone(item["fundamental_score"])
        self.assertFalse(item["point_in_time_verified"])
        self.assertEqual(a.parse_cache("DEMO00000003",NOW.timestamp(),raw,NOW)[0],"INVALID_PAYLOAD")
        self.assertEqual(a.parse_cache(isin,NOW.timestamp()+10,raw,NOW)[0],"STALE_OR_INVALID_CACHE_TIME")
        self.assertEqual(a.parse_cache(isin,NOW.timestamp()-86400,raw,NOW)[0],"STALE_OR_INVALID_CACHE_TIME")
    def test_invalid_fund_and_no_data(self):
        isin="DEMO00000001"
        raw=json.dumps({"isSuccess":True,"data":{"symbolIsin":isin,"eps":100,"pe":5}})
        r,_=a.audit_symbol((isin,"TEST","FIXED_INCOME_FUND",2),(NOW.timestamp(),raw),[],NOW)
        self.assertEqual(r["status"],"ASSET_SPECIFIC_MODEL_REQUIRED")
        self.assertEqual(r["metrics"],{})
        self.assertIn("duration",r["required_asset_fields"])
        r,_=a.audit_symbol((isin,"NEW","EQUITY",None),None,[],NOW)
        self.assertEqual(r["status"],"NO_FINANCIAL_DATA")
        self.assertFalse(r["actionable"])
        self.assertIsNone(a.ratio(True,1))
    def test_readonly_full_universe_peer_history_and_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"market.db"
            with sqlite3.connect(p) as c:
                c.executescript("""
                CREATE TABLE market_universe(isin TEXT PRIMARY KEY,symbol TEXT,asset_group TEXT);
                CREATE TABLE instruments(isin TEXT PRIMARY KEY,sector INTEGER);
                CREATE TABLE financial_cache(isin TEXT PRIMARY KEY,fetched_epoch REAL,payload_json TEXT);
                CREATE TABLE financial_history(isin TEXT,snapshot_time TEXT,eps REAL);
                CREATE TABLE fund_nav_observations(status TEXT);
                """)
                for i in range(12):
                    isin=f"TEST{i:07d}1"
                    c.execute("INSERT INTO market_universe VALUES(?,?,?)",(isin,f"TEST{i}","EQUITY"))
                    c.execute("INSERT INTO instruments VALUES(?,?)",(isin,5))
                    if i<11:
                        d={"isSuccess":True,"data":{"symbolIsin":isin,"eps":100,"pe":i+1,"gpe":10,"dpsValue":0,"otherField":{"value":"NOT_EXPORTED"}}}
                        c.execute("INSERT INTO financial_cache VALUES(?,?,?)",(isin,NOW.timestamp()-60,json.dumps(d)))
                        for time,eps in ((NOW-dt.timedelta(days=210),10),(NOW-dt.timedelta(days=30),80),(NOW,100),(NOW+dt.timedelta(days=1),999)):
                            c.execute("INSERT INTO financial_history VALUES(?,?,?)",(isin,time.isoformat(),eps))
                c.execute("INSERT INTO fund_nav_observations VALUES('UNVERIFIED')")
            before=p.read_bytes()
            r=a.analyze(p,NOW)
            self.assertEqual(before,p.read_bytes())
            self.assertEqual(r["universe"],12)
            self.assertEqual(r["status_counts"]["FRESH_RATIO_RESEARCH_ONLY"],11)
            self.assertEqual(r["status_counts"]["NO_FINANCIAL_DATA"],1)
            self.assertEqual(r["sector_peer_research"]["5"]["median_pe"],6)
            item=r["symbols"]["TEST00000001"]
            self.assertEqual(item["metrics"]["eps_snapshot_observations"],2)
            self.assertEqual(item["metrics"]["first_observed_eps"],80)
            self.assertEqual(item["metrics"]["last_observed_eps"],100)
            self.assertEqual(r["financial_payload_field_inventory"]["otherField"]["object"],11)
            self.assertNotIn("NOT_EXPORTED",json.dumps(r))
            self.assertFalse(r["codal_statements_collected"])
            self.assertFalse(r["nav_values_verified"])
            self.assertEqual(r["decision"],"NO_TRADE")
            out=Path(tmp)/"fundamental-audit.json"
            a.write_report(out,r)
            self.assertEqual(out.stat().st_mode&0o777,0o600)
            with self.assertRaises(ValueError):a.write_report(out,r)
if __name__=="__main__":unittest.main()
