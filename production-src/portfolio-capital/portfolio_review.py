#!/usr/bin/env python3
"""Private, read-only review of the existing cached MCP portfolio report."""
import argparse
import datetime as dt
import importlib.util
import json
import math
import os
from pathlib import Path
import tempfile
import unicodedata

ROOT=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("atlas_existing_portfolio_analysis",ROOT.parent/"portfolio-mcp"/"operational.py")
legacy=importlib.util.module_from_spec(spec);spec.loader.exec_module(legacy)

def normalize(value):
    return unicodedata.normalize("NFKC",str(value or "")).replace("ي","ی").replace("ك","ک").replace("\u200c","").replace(" ","").strip().upper()

def numeric(x):
    return x if type(x) in (int,float) and math.isfinite(x) else None

def review(report,capital):
    analysis=legacy.analyze_portfolio(report)
    base={"schema_version":"capital.portfolio.1","generated_at":dt.datetime.now(dt.timezone.utc).isoformat(),
          "portfolio_source_timestamp":report.get("generated_at"),"research_source_timestamp":capital.get("source_timestamp"),
          "private_report":True,"validation_status":"RESEARCH_ONLY","decision":"WAIT_FOR_CONFIRMATION",
          "new_entry_decision":"NO_TRADE","replacement_candidates":[],"orders":[],
          "live_quote_verified":False,"trading_actions_available":False}
    if analysis.get("status")!="OK":
        return {**base,"status":analysis.get("status","PORTFOLIO_UNAVAILABLE"),"holdings":[]}
    index={}
    for isin,item in capital.get("symbols",{}).items():
        index.setdefault(normalize(item.get("symbol")),[]).append((isin,item))
    holdings=[]
    for row in report.get("portfolio",[]):
        if not numeric(row.get("quantity")) or row["quantity"]<=0:continue
        matches=index.get(normalize(row.get("symbol")),[])
        # Prefer ambiguity disclosure over automatically picking a suffix.
        research=matches[0][1] if len(matches)==1 else {}
        item={"symbol":row.get("symbol"),"match_status":"EXACT_NORMALIZED_SYMBOL" if len(matches)==1 else "AMBIGUOUS_OR_UNAVAILABLE",
              "isin":matches[0][0] if len(matches)==1 else None,
              "quantity":numeric(row.get("quantity")),"reported_average_price_irr":numeric(row.get("average_price")),
              "reported_break_even_price_irr":numeric(row.get("break_even_price")),
              "cached_price_irr":numeric(row.get("market_price")),
              "reported_net_sale_value_irr":numeric(row.get("net_sale_value")),
              "reported_unrealized_profit_irr":numeric(row.get("unrealized_profit")),
              "reported_unrealized_profit_percent":numeric(row.get("unrealized_profit_percent")),
              "reported_portfolio_weight_percent":numeric(row.get("portfolio_weight_percent")),
              "holding_period_days":None,"holding_period_status":"UNVERIFIED",
              "calendar_55_filter":research.get("calendar_filter"),
              "historical_22_observed_bar_proxy":research.get("historical_proxy",{}).get("22",{}).get("HIGH_COST"),
              "probability_of_loss":None,"probability_profit_above_10":None,
              "probability_of_losing_current_profit":None,"exit_quality":"UNKNOWN",
              "replacement_status":"INSUFFICIENT_EVIDENCE","replacement_benefit_irr":None,
              "action":"WAIT_FOR_CONFIRMATION",
              "reason":"NO_VALIDATED_HOLDING_SPECIFIC_EXIT_OR_REPLACEMENT_EVIDENCE"}
        holdings.append(item)
    return {**base,"status":"RESEARCH_ONLY","holdings":holdings,
            "holding_count":len(holdings),"largest_position_percent":analysis.get("largest_position_percent"),
            "portfolio_loss_probability":None,"cash_verified":False,
            "note":"Broker-reported cached fields are not independently verified executable quotes or fee calculations."}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--portfolio",type=Path,required=True)
    p.add_argument("--capital",type=Path,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    if a.output.name!="capital-portfolio.json" or a.output.is_symlink() or a.output.resolve() in (a.portfolio.resolve(),a.capital.resolve()):
        p.error("Independent private output required")
    if a.portfolio.stat().st_size>4*1024*1024 or a.capital.stat().st_size>96*1024*1024:
        raise SystemExit("REPORT_SIZE_LIMIT")
    d=review(json.loads(a.portfolio.read_text()),json.loads(a.capital.read_text()))
    fd,tmp=tempfile.mkstemp(prefix=".portfolio-",dir=a.output.parent)
    try:
        with os.fdopen(fd,"w") as f:
            os.fchmod(f.fileno(),0o600);json.dump(d,f,ensure_ascii=False,allow_nan=False);f.flush();os.fsync(f.fileno())
        os.replace(tmp,a.output)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    print(json.dumps({k:v for k,v in d.items() if k not in ("holdings","largest_position_percent")},ensure_ascii=False))
if __name__=="__main__":
    main()
