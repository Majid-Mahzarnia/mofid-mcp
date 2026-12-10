"""Shared-calendar cross-sectional historical proxies, never calibrated probabilities.

Current universe and sector labels are retrospective and not point-in-time.
Common date blocks explicitly count market time clusters, not independent
symbols. No split by random rows, no same-date labels in training.
"""
import math
import statistics as st
from collections import defaultdict, Counter

# Evidence floors retained; cross-sectional row count cannot replace time blocks.
MIN_TRAIN=30
MIN_TEST=10
MIN_PEERS=10
HORIZONS=(5,10,15,20,22)
EVENTS={"above_10":lambda x:x>10,"loss_greater_1":lambda x:x<-1,"positive_net":lambda x:x>0}

def blocks(calendar,h):
    # All symbols share identical signal, entry and exit dates. Calendar is
    # inferred from observed market bars, not an official exchange calendar.
    return [(calendar[i],calendar[i+1:i+h+1]) for i in range(59,len(calendar)-h,h+2)]

def group_key(group,sector,isin):
    # Current classification, not known historically. Exclude ambiguous
    # equity suffixes from pooled estimates, but not from individual screening.
    if group=="EQUITY":
        if not isin.endswith("1") or type(sector) is not int or sector<=0:return None
        return (group,sector)
    if group in ("COMMODITY_FUND","EQUITY_FUND","FIXED_INCOME_FUND","FUND_OF_FUNDS","MIXED_FUND","REAL_ESTATE_FUND","SECTOR_FUND"):
        return (group,None)
    return None

def collect(rows,calendar,h,cost,features,net_return):
    lookup={r[0]:r for r in rows}
    idx={r[0]:i for i,r in enumerate(rows)}
    out=[]
    for signal,path in blocks(calendar,h):
        # If a symbol has no signal bar, its historical membership is unknown.
        # Count explicitly, rather than invent a listed/security tradability date.
        item={"signal_date":signal,"exit_date":path[-1],"status":"UNRESOLVED"}
        if signal not in idx:
            item["reason"]="SIGNAL_BAR_MISSING";out.append(item);continue
        f=features(rows,idx[signal])
        if f is None:
            item["reason"]="SIGNAL_FEATURES_INSUFFICIENT";out.append(item);continue
        item["features"]=f
        if any(day not in lookup or lookup[day][5]<=0 for day in path):
            item["reason"]="MISSING_OR_ZERO_VOLUME_PATH";out.append(item);continue
        item.update(status="ADJUSTED_PRICE_PROXY",net_return_percent=net_return(lookup[path[0]][1],lookup[path[-1]][4],cost))
        out.append(item)
    return out

def evaluate(cohorts,calendar):
    result={}
    for h in HORIZONS:
        dates=blocks(calendar,h)
        n=len(dates);a=int(n*.6);b=int(n*.8)
        fold_dates={"train":[d[0] for d in dates[:a]],"development":[d[0] for d in dates[a:b]],"final":[d[0] for d in dates[b:]]}
        groups=[]
        for key,members in sorted(cohorts.get(h,{}).items()):
            # Split all securities on the SAME global date blocks.
            by_date=defaultdict(list)
            for isin,samples in members.items():
                for x in samples:by_date[x["signal_date"]].append(x)
            date_rows=[];reason_counts=Counter()
            for signal,path in dates:
                items=by_date[signal]
                observed=[x["net_return_percent"] for x in items if x["status"]=="ADJUSTED_PRICE_PROXY"]
                missing=len(items)-len(observed)
                reason_counts.update(x.get("reason","UNKNOWN") for x in items if x["status"]!="ADJUSTED_PRICE_PROXY")
                # Equal-weight within a date, then equal-weight across dates.
                # Partial identification bounds retain unresolved outcomes.
                counts={k:sum(fn(x) for x in observed) for k,fn in EVENTS.items()}
                bounds={k:[counts[k]/len(items), (counts[k]+missing)/len(items)] for k in EVENTS} if items else None
                date_rows.append({"signal_date":signal,"exit_date":path[-1],"rows":len(items),"resolved":len(observed),"unresolved":missing,"event_fraction_bounds":bounds})
            usable=[d for d in date_rows if d["resolved"]>=MIN_PEERS and d["unresolved"]==0]
            # Deliberately no fitted forecast with insufficient market-time
            # clusters. Even sufficient counts would not establish independence.
            groups.append({"asset_group":key[0],"sector":key[1],"members":len(members),
                "scheduled_rows":sum(d["rows"] for d in date_rows),"resolved_rows":sum(d["resolved"] for d in date_rows),
                "unresolved_rows":sum(d["unresolved"] for d in date_rows),"reason_counts":dict(reason_counts),
                "distinct_market_time_blocks":n,"fully_observed_blocks_with_peer_floor":len(usable),
                "training_time_blocks":a,"development_time_blocks":b-a,"final_time_blocks":n-b,
                "evidence_floor_met":False,"status":"INSUFFICIENT_EVIDENCE",
                "block_observations":date_rows,"future_probabilities":"UNKNOWN"})
        result[str(h)]={"status":"INSUFFICIENT_EVIDENCE","market_time_blocks":n,"split":fold_dates,
            "min_training_time_blocks":MIN_TRAIN,"min_test_time_blocks":MIN_TEST,
            "groups":groups,"independent_holdout_verified":False,"calibration_verified":False,
            "fitted_model":False,"forecast_status":"UNKNOWN"}
    return {"method":"COMMON_DATE_NON_OVERLAPPING_COHORT_PROXY",
            "calendar_basis":"UNION_OF_OBSERVED_COMPLETED_POSITIVE_VOLUME_DATES",
            "calendar_verified":False,"current_universe_survivorship_unresolved":True,
            "current_sector_labels_not_point_in_time":True,"cross_symbol_dependence":"DATE_CLUSTERED_COUNTS_NOT_INDEPENDENT",
            "validation_status":"RESEARCH_ONLY","horizons":result}
