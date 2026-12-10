#!/usr/bin/env python3
"""Capital MCP tests; no account or live source data used."""
import asyncio
import datetime as dt
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
CAP=ROOT/"production-src/portfolio-capital/mcp"
CORE=ROOT/"production-src/portfolio-mcp"
sys.path.insert(0,str(CAP))
sys.path.insert(0,str(CORE))
import capital_tools as c
import patch_server

NOW=dt.datetime.now(dt.timezone.utc)
def row(n,path="ESTABLISHED_RESEARCH",symbol=None,**extra):
    return {"isin":f"DEMO{n:08d}","symbol":symbol or f"نماد{n}","asset_group":"EQUITY",
            "path":path,"identity":"PRIMARY_EQUITY_CANDIDATE","current":True,
            "return_1":1.0,"return_5":float(n),"return_20":10.0,
            "positive_3m":60.0,"observations_3m":66,"observed_bars":125,
            "volume_ratio_20":1.5,"drawdown_percent":-8.0,
            "liquidity_status":"OBSERVED_SNAPSHOT_ONLY","trade_value_irr":1e9,
            "missing_observed_market_dates":0,"warnings":["FORECAST_UNKNOWN"],
            "forecast_status":"UNKNOWN","actionable":False,**extra}
def fixture():
    rows=[row(1,symbol="كيان"),row(2,symbol="کیان"),row(3,"EMERGING_RESEARCH",return_5=None,return_20=None,observed_bars=1,positive_3m=None,observations_3m=0),
          row(4,"EMERGING_RESEARCH"),row(5,missing_observed_market_dates=1),row(6)]
    return {"schema_version":"capital.dashboard.1","model_version":"0.3.0-research","status":"RESEARCH_ONLY",
            "decision":"NO_TRADE","forecast_status":"UNKNOWN","trade_actions_available":False,
            "generated_at":(NOW-dt.timedelta(seconds=60)).isoformat(),
            "published_at":(NOW-dt.timedelta(seconds=10)).isoformat(),
            "source_date":(NOW.date()-dt.timedelta(days=1)).isoformat(),
            "universe":len(rows),"rows":rows,"validation":{"22":{"time_blocks":2,"resolved_rows":892,"unresolved_rows":668}},
            "lifecycle":{"status":"OBSERVED_PATH_CHANGES","change_count":0}}

class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"latest.json"
        self.path.write_text(json.dumps(fixture()))
    def tearDown(self):
        self.tmp.cleanup()
    def read(self,now=NOW):
        return c.read_summary(self.path,now,os.geteuid())
    def test_valid(self):
        d,status=self.read()
        self.assertEqual(status,"RESEARCH_ONLY")
        self.assertEqual(len(d["rows"]),6)
    def test_stale(self):
        self.assertEqual(self.read(NOW+dt.timedelta(hours=2))[1],"STALE_RESEARCH")
    def test_symlink_and_writable(self):
        self.path.chmod(0o666)
        self.assertEqual(self.read()[1],"UNSAFE_SOURCE_FILE")
        self.path.unlink()
        self.path.symlink_to("/etc/passwd")
        self.assertIsNone(self.read()[0])
    def test_invalid_or_duplicate_record(self):
        d=fixture();d["rows"][1]["isin"]=d["rows"][0]["isin"]
        self.path.write_text(json.dumps(d))
        self.assertEqual(self.read()[1],"INVALID_SYMBOL_RECORD")
        d=fixture();d["rows"][0]["actionable"]=True
        self.path.write_text(json.dumps(d))
        self.assertEqual(self.read()[1],"INVALID_SYMBOL_RECORD")
    def test_symbol_and_unavailable(self):
        d=fixture()
        self.assertEqual(c.resolve(d,"کیان")[1]["status"],"AMBIGUOUS_SYMBOL")
        self.assertEqual(c.resolve(d,"DEMO00000001")[0]["isin"],"DEMO00000001")
        self.assertEqual(c.resolve(d,"unknown")[1]["status"],"NOT_FOUND")
        self.assertEqual(c.resolve(d," ")[1]["status"],"INVALID_SYMBOL")
        self.assertIsNone(c.observed_returns(d["rows"][2])["three_month_filter_confirmed"])
        self.assertIsNone(c.monthly(d["rows"][2],22)["probability_profit_above_10_percent"])
        self.assertIsNone(c.historical_risk(d["rows"][2])["future_expected_shortfall95_percent"])
    def test_page_and_home(self):
        d=fixture()
        page=c.opportunity_page(d,"EMERGING_RESEARCH","ALL",1,0,"RETURN_5")
        self.assertEqual(page["total"],2)
        self.assertEqual(page["items"][0]["isin"],"DEMO00000004")
        self.assertEqual(page["next_offset"],1)
        self.assertEqual(c.opportunity_page(d,"ALL","ALL",51,0,"ISIN")["status"],"INVALID_FILTER")
        self.assertEqual(c.opportunity_page(d,"ALL","ALL",1,0,"bad")["status"],"INVALID_FILTER")
        top=c.dashboard_top(d)
        self.assertEqual([x["isin"] for x in top["ESTABLISHED_RESEARCH"]["PRIMARY_EQUITY_CANDIDATE"]],["DEMO00000006","DEMO00000002","DEMO00000001"])
        self.assertEqual(len(top["EMERGING_RESEARCH"]["PRIMARY_EQUITY_CANDIDATE"]),1)
    def test_public_allowlist(self):
        r=row(1,private_account="SECRET",orders=[1],forecast_probability=99)
        out=c.row_view(r)
        self.assertNotIn("private_account",out);self.assertNotIn("orders",out)
        self.assertFalse(out["actionable"])
    def test_portfolio_read_only(self):
        calls=[]
        def browser(cmd):
            calls.append(cmd);return {"status":"OK"}
        def analysis(report):
            return {"status":"OK","generated_at":NOW.isoformat(),"age_seconds":5,
                    "holdings":[{"symbol":"نماد4","quantity":100,"price_irr":200,"market_value_irr":20000,
                                 "weight_percent":100,"unrealized_profit_irr":10,"concentration_warning":True}]}
        p=c.portfolio_view(fixture(),browser,analysis)
        self.assertEqual(calls,["mofid_report"])
        self.assertEqual(p["holding_count"],1)
        self.assertEqual(p["holdings"][0]["match_status"],"EXACT_NORMALIZED_SYMBOL")
        self.assertIsNone(p["portfolio_loss_probability_percent"]);self.assertEqual(p["orders"],[])
    def test_patch_preserves_bytes(self):
        before=(CORE/"server.py").read_bytes()
        after=patch_server.patch(before)
        self.assertEqual(after.replace(patch_server.INSERT,b"",1),before)
        with self.assertRaises(ValueError):patch_server.patch(after)
        with self.assertRaises(ValueError):patch_server.patch(b"not a server")
    def test_real_sdk_schema_and_calls(self):
        # The real SDK is required in this test, not a mock tool registry.
        from mcp.server.fastmcp import FastMCP
        from operational import analyze_portfolio
        fake_audit=types.ModuleType("audit_logger");fake_audit.audited=lambda fn:fn
        before=(CORE/"server.py").read_bytes()
        def load(code,name):
            mod=types.ModuleType(name)
            with patch.dict(sys.modules,{"audit_logger":fake_audit}):
                exec(compile(code,name,"exec"),mod.__dict__)
            return mod
        old=load(before,"legacy_server_fixture")
        new=load(patch_server.patch(before),"extended_server_fixture")
        async def verify():
            x={t.name:t.model_dump(mode="json",by_alias=True,exclude_none=True) for t in await old.mcp.list_tools()}
            y={t.name:t.model_dump(mode="json",by_alias=True,exclude_none=True) for t in await new.mcp.list_tools()}
            self.assertEqual(len(x),31)
            self.assertEqual(set(y)-set(x),set(c.TOOLS));self.assertEqual(len(y),42)
            self.assertEqual(x,{k:y[k] for k in x})
            for name in c.TOOLS:
                self.assertIs(y[name]["annotations"]["readOnlyHint"],True)
                self.assertIs(y[name]["annotations"]["destructiveHint"],False)
            print("LEGACY_MCP_SCHEMAS_IDENTICAL_31_PLUS_11: PASS")
            # Exercise each registered real FastMCP tool via its callable registry.
            sdk=FastMCP("capital-fixture")
            calls=[]
            def browser(cmd):calls.append(cmd);return {"status":"UNAVAILABLE"}
            c.register_capital_tools(sdk,browser,lambda x:x,analyze_portfolio)
            args={"get_capital_symbol_research":{"symbol":"DEMO00000004"},
                  "get_capital_return_statistics":{"symbol":"DEMO00000004"},
                  "get_capital_monthly_probability":{"symbol":"DEMO00000004"},
                  "get_capital_risk":{"symbol":"DEMO00000004"},"get_capital_entry_exit":{"symbol":"DEMO00000004"},
                  "get_capital_replacement":{"holding_symbol":"DEMO00000004","candidate_symbol":"DEMO00000006"}}
            with patch.object(c,"read_summary",return_value=(fixture(),"RESEARCH_ONLY")):
                for name in c.TOOLS:
                    tool=sdk._tool_manager.get_tool(name)
                    result=await tool.run(args.get(name,{}),context=None,convert_result=False)
                    self.assertEqual(result["decision"],"NO_TRADE")
                    self.assertFalse(result["trade_actions_available"])
            self.assertEqual(calls,["mofid_report"])
            print("ALL_11_REAL_SDK_CALLABLES: PASS")
        asyncio.run(verify())
if __name__=="__main__":unittest.main()
