#!/usr/bin/env python3
"""Compare discovered MCP schemas and exercise read-only live capital tools."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
from capital_tools import TOOLS

CLI="/usr/local/bin/portfolio"
def cli(*args):
    p=subprocess.run([CLI,*args],capture_output=True,timeout=125,check=True)
    if len(p.stdout)>16*1024*1024:raise ValueError("CLI_RESPONSE_TOO_LARGE")
    return json.loads(p.stdout)
def inventory(d):
    rows=d["tools"]
    result={x["name"]:x for x in rows}
    if len(result)!=len(rows) or d["count"]!=len(result):raise ValueError("DUPLICATE_TOOLS")
    return result
def compare(before,after):
    a=inventory(before);b=inventory(after)
    if len(a)!=31 or len(b)!=42 or set(b)-set(a)!=set(TOOLS) or any(b.get(k)!=v for k,v in a.items()):
        raise ValueError("LEGACY_MCP_SCHEMA_REGRESSION")
    for name in TOOLS:
        hints=b[name].get("annotations",{})
        if hints.get("readOnlyHint") is not True or hints.get("destructiveHint") is not False:
            raise ValueError("UNSAFE_TOOL_ANNOTATIONS")
    print("LEGACY_MCP_SCHEMA_IDENTICAL: PASS 31")
    print("CAPITAL_MCP_DISCOVERY: PASS 11 / TOTAL 42")
def call(name,args=None):
    value=cli("call",name,"--args",json.dumps(args or {},ensure_ascii=False))
    if not isinstance(value,dict):raise ValueError("INVALID_TOOL_RESPONSE")
    if name in TOOLS and (value.get("decision")!="NO_TRADE" or value.get("trade_actions_available") is not False or value.get("forecast_status")!="UNKNOWN"):
        raise ValueError("CAPITAL_GATE_REGRESSION")
    return value
def acceptance():
    assert call("test_connection").get("status")=="OK","LEGACY_CONNECTIVITY"
    print("LEGACY_CONNECTIVITY: PASS")
    d=call("get_capital_status")
    assert d.get("status")=="RESEARCH_ONLY" and d.get("universe",0)>0,"CAPITAL_SOURCE_UNAVAILABLE"
    print("CAPITAL_STATUS: PASS",d["universe"])
    page=call("get_capital_opportunities",{"path":"ALL","identity":"PRIMARY_EQUITY_CANDIDATE","limit":2})
    assert page.get("status")=="RESEARCH_ONLY" and len(page.get("items",[]))==2
    print("CAPITAL_OPPORTUNITIES: PASS",page["total"])
    a,b=[r["isin"] for r in page["items"]]
    for name in ("get_capital_symbol_research","get_capital_return_statistics","get_capital_monthly_probability","get_capital_risk","get_capital_entry_exit"):
        r=call(name,{"symbol":a})
        assert r.get("status")=="RESEARCH_ONLY",name
        if name=="get_capital_monthly_probability":
            assert r["probability_profit_above_10_percent"] is None
        if name=="get_capital_entry_exit":
            assert r["ideal_entry_irr"] is None and r["orders"]==[]
        print(name+": PASS")
    for name in ("get_capital_market_regime","get_capital_validation"):
        assert call(name).get("status")=="RESEARCH_ONLY",name
        print(name+": PASS")
    # The existing cached report may be stale; do not initiate an update.
    r=call("get_capital_portfolio_protection")
    assert r.get("status") in ("RESEARCH_ONLY","PORTFOLIO_UNAVAILABLE","STALE_PORTFOLIO","INVALID_PORTFOLIO","INVALID_HOLDING_DATA","PORTFOLIO_LIMIT"),"PORTFOLIO_TOOL_STATUS"
    print("get_capital_portfolio_protection: PASS",r["status"],"holding_count:",r.get("holding_count"))
    r=call("get_capital_replacement",{"holding_symbol":a,"candidate_symbol":b})
    assert r.get("status")=="RESEARCH_ONLY" and r["replacement_candidates"]==[] and r["orders"]==[]
    print("get_capital_replacement: PASS")
    print("ALL_11_LOCAL_MCP_CALLS: PASS")
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--before",type=Path,required=True)
    p.add_argument("--after",type=Path,required=True)
    a=p.parse_args()
    compare(json.loads(a.before.read_text()),json.loads(a.after.read_text()))
    acceptance()
if __name__=="__main__":main()
