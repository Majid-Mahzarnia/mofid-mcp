#!/usr/bin/env python3
"""Private cached-holding stress audit and replacement cost hurdle; never orders."""
import argparse
from collections import Counter
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import stat
import unicodedata
import engine as e
import market_context as m

MAX_AGE=3600
SHOCKS=(-1,-3,-5,-10)
MAX_REPORT=96*1024*1024
def require(ok,reason):
    if not ok:raise ValueError(reason)
def number(v):return type(v) in (int,float) and math.isfinite(v)
def pos(v):return number(v) and v>0
def norm(v):
    return "".join(unicodedata.normalize("NFKC",v).replace("ي","ی").replace("ك","ک").replace("\u200c","").split()).upper() if isinstance(v,str) else ""
def read(path,cap):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        st=os.fstat(f.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_uid==os.geteuid() and not st.st_mode&0o077 and 0<st.st_size<=cap,"PRIVATE_REPORT_REQUIRED")
        raw=f.read(cap+1)
        require(len(raw)<=cap,"REPORT_BUDGET")
    data=json.loads(raw)
    require(isinstance(data,dict),"REPORT_OBJECT")
    return data,hashlib.sha256(raw).hexdigest()
def cost_hurdle(cost):
    buy,sell,slip=cost
    require(all(number(v) and 0<=v<1 for v in cost),"INVALID_COST")
    entry_factor=(1+buy)*(1+slip)
    exit_factor=(1-sell)*(1-slip)
    # At equal terminal gross returns, hold has one future sale; replace has
    # a sale now, a purchase now and a sale at the common future horizon.
    ratio=entry_factor/exit_factor
    return {"replacement_gross_return_multiplier_to_match_hold":ratio,
        "extra_return_required_if_hold_flat_percent":round(100*(ratio-1),6),
        "extra_return_required_if_hold_gains_10_percent":round(110*(ratio-1),6),
        "actual_fees_verified":False,"equal_future_sale_cost_assumed":True,
        "fractional_reinvestment_assumed":True}
def holding(row,costs):
    q=row.get("quantity");price=row.get("market_price")
    reported=row.get("market_value");breakeven=row.get("break_even_price")
    profit=row.get("unrealized_profit");net=row.get("net_sale_value")
    base={"symbol":row.get("symbol"),"quantity":q,"cached_price_irr":price,
        "reported_break_even_price_irr":breakeven,"reported_unrealized_profit_irr":profit,
        "reported_net_sale_value_irr":net,"status":"INSUFFICIENT_EVIDENCE",
        "decision":"WAIT_FOR_CONFIRMATION","sell_order":None,"buy_order":None,
        "profit_protection_price":None,"replacement_candidates":[],"execution_verified":False}
    if not pos(q) or not pos(price) or not pos(reported) or not math.isclose(q*price,reported,rel_tol=0,abs_tol=.01):
        return {**base,"reason":"MARKET_VALUE_RECONCILIATION_REVIEW"}
    if not pos(breakeven) or not number(profit) or not number(net) or net<0 or net>reported:
        return {**base,"reason":"BROKER_COST_OR_PROFIT_FIELDS_REVIEW"}
    implied_cost=net-profit
    if not pos(implied_cost):return {**base,"reason":"NONPOSITIVE_IMPLIED_COST"}
    # A reported break-even is not independently authenticated acquisition
    # cost; net-proceeds minus reported profit is only an algebraic proxy.
    model={}
    for name,cost in costs.items():
        factor=(1-cost[1])*(1-cost[2])
        def proceeds(p):return q*p*factor
        model[name]={"current_hypothetical_sale_proceeds_irr":round(proceeds(price),2),
            "reported_profit_implied_cost_irr":round(implied_cost,2),
            "hypothetical_sale_break_even_price_irr":round(implied_cost/(q*factor),6),
            "stress":[{"price_change_percent":shock,
                "hypothetical_sale_proceeds_irr":round(proceeds(price*(1+shock/100)),2),
                "hypothetical_profit_vs_implied_cost_irr":round(proceeds(price*(1+shock/100))-implied_cost,2),
                "hypothetical_profit_vs_implied_cost_percent":round(100*(proceeds(price*(1+shock/100))/implied_cost-1),6)}
                for shock in SHOCKS],
            "acquisition_fee_not_charged_again":True,"execution_verified":False}
    return {**base,"status":"BROKER_FIELDS_STRESS_ONLY","reason":"ACTUAL_COST_AND_EXECUTION_UNVERIFIED",
        "cached_market_value_irr":reported,"reported_profit_positive":profit>0,
        "raw_price_distance_to_reported_break_even_percent":round(100*(breakeven/price-1),6),
        "reported_net_sale_minus_profit_irr":implied_cost,
        "reported_break_even_basis_verified":False,"cost_scenarios":model}
def evidence(report,expected,now):
    require(report.get("schema_version")==expected and report.get("decision")=="NO_TRADE"
        and report.get("ranking_eligible") is False,"RESEARCH_REPORT_CONTRACT")
    t=m.stamp(report.get("generated_at"))
    require(t is not None and t<=now,"RESEARCH_REPORT_TIMESTAMP")
    return (now-t).total_seconds()<=48*3600
def run(report,down,context,entry,now):
    require(report.get("provider")=="MOFID" and report.get("currency")=="IRR" and report.get("mode")=="LOCAL_REPORT","PORTFOLIO_SOURCE")
    t=m.stamp(report.get("generated_at"))
    require(t is not None and t<=now,"PORTFOLIO_TIMESTAMP")
    age=(now-t).total_seconds()
    fresh=[evidence(r,k,now) for r,k in ((down,"capital.downside-research.1"),(context,"capital.market-context.1"),(entry,"capital.entry-geometry.1"))]
    dates=[down.get("scope",{}).get("last_calendar_date"),context.get("scope",{}).get("asof"),entry.get("scope",{}).get("asof")]
    aligned=all(fresh) and bool(dates[0]) and len(set(dates))==1
    reasons=["EXECUTION_UNVERIFIED","ACTUAL_FEES_UNVERIFIED","FORECAST_UNCALIBRATED",
        "FUNDAMENTAL_SCORING_UNVALIDATED","INDEPENDENT_HOLDOUT_UNVERIFIED",
        "CASH_AND_PORTFOLIO_CORRELATION_UNVERIFIED"]
    if not aligned:reasons.append("MARKET_RESEARCH_ASOF_OR_FRESHNESS_MISMATCH")
    base={"schema_version":"capital.profit-protection.1","generated_at":now.isoformat(),
        "status":"RESEARCH_ONLY","decision":"NO_TRADE","ranking_eligible":False,
        "trade_actions_available":False,"private_report":True,"portfolio_source_age_seconds":round(age,2),
        "portfolio_source_fresh":age<=MAX_AGE,"research_asof_aligned":aligned,
        "market_asof":dates[0] if aligned else None,"replacement_cost_hurdles":{k:cost_hurdle(v) for k,v in e.COSTS.items()},
        "replacement_status":"INSUFFICIENT_EVIDENCE","replacement_candidates":[],"orders":[],
        "blocking_reasons":reasons,"holdings":[],"public_requests":0}
    if age>MAX_AGE:
        return {**base,"portfolio_review_status":"STALE_PORTFOLIO","holding_count":None,"holding_status_counts":{},
            "replacement_eligible_count":0,"blocking_reasons":reasons+["STALE_PORTFOLIO"]}
    rows=report.get("portfolio")
    require(isinstance(rows,list) and len(rows)<=10000 and all(isinstance(r,dict) for r in rows),"PORTFOLIO_ROWS")
    require(all(number(r.get("quantity")) and r["quantity"]>=0 for r in rows),"INVALID_QUANTITY")
    active=[r for r in rows if r["quantity"]>0]
    names=[norm(r.get("symbol")) for r in active]
    require(all(names) and len(names)==len(set(names)),"PORTFOLIO_SYMBOL_AMBIGUITY")
    index={}
    if aligned:
        for isin,item in down.get("symbols",{}).items():
            index.setdefault(norm(item.get("symbol")),[]).append(isin)
    for row in active:
        item=holding(row,e.COSTS)
        matches=index.get(norm(row.get("symbol")),[])
        isin=matches[0] if len(matches)==1 else None
        context_row=context.get("symbols",{}).get(isin,{}) if isin else {}
        entry_row=entry.get("symbols",{}).get(isin,{}) if isin else {}
        matched=bool(isin and norm(context_row.get("symbol"))==norm(row.get("symbol")) and norm(entry_row.get("symbol"))==norm(row.get("symbol")))
        item.update({"research_match_status":"NORMALIZED_SYMBOL_CANDIDATE_ONLY" if matched else "OUTSIDE_PRIMARY_EQUITY_OR_UNMATCHED",
            "isin_candidate":isin if matched else None,"holding_duration_verified":False,
            "portfolio_loss_probability":None,"replacement_expected_incremental_profit":None,
            "ranking_eligible":False})
        base["holdings"].append(item)
    return {**base,"portfolio_review_status":"CACHED_HOLDINGS_REVIEW_ONLY","holding_count":len(active),
        "holding_status_counts":dict(Counter(x["status"] for x in base["holdings"])),
        "replacement_eligible_count":0}
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--portfolio",type=Path,default=Path("/home/mofid-agent/reports/mofid-report.json"))
    for name in ("downside","context","entry","output"):p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    require(a.output.name=="profit-protection.json" and not a.output.exists() and not a.output.is_symlink(),"NEW_PRIVATE_OUTPUT")
    now=dt.datetime.now(dt.timezone.utc)
    sources=[read(path,cap) for path,cap in ((a.portfolio,32*1024*1024),(a.downside,MAX_REPORT),(a.context,MAX_REPORT),(a.entry,MAX_REPORT))]
    result=run(*(x[0] for x in sources),now)
    result["source_sha256"]=dict(zip(("portfolio","downside","context","entry"),(x[1] for x in sources)))
    raw=json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode()
    require(len(raw)<=32*1024*1024,"OUTPUT_BUDGET")
    fd=os.open(a.output,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    # No names, prices, balances, quantities, personal report hash or profit amounts in console.
    print("PROFIT_PROTECTION:",json.dumps({k:v for k,v in result.items() if k not in ("holdings","source_sha256")},ensure_ascii=False),flush=True)
    print("PROFIT_PROTECTION_AUDIT: PASS" if result["portfolio_review_status"]=="CACHED_HOLDINGS_REVIEW_ONLY" else "PROFIT_PROTECTION_AUDIT: STALE_PORTFOLIO",flush=True)
    return 0
if __name__=="__main__":raise SystemExit(main())
