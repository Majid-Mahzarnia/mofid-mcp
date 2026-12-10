"""Chronological proxy evaluation; not independent prospective holdout or execution."""
import math
import statistics as st
from collections import Counter

MIN_TRAIN=30
MIN_TEST=10
EVENTS={"above_10":lambda r:r>10,"loss_greater_1":lambda r:r<-1,"positive_net":lambda r:r>0}

def fit_predict(train,features):
    # All labels are fully observed before the tested signal. An unresolved
    # training outcome may not be silently omitted to produce a forecast.
    if features is None or len(train)<MIN_TRAIN or any(s["status"]!="ADJUSTED_PRICE_PROXY" for s in train):
        return None
    usable=[s for s in train if s.get("features") is not None]
    if len(usable)<MIN_TRAIN:return None
    scales={}
    for k in features:
        vals=[s["features"][k] for s in usable]
        center=st.median(vals);mad=st.median(abs(v-center) for v in vals)
        if mad>0:scales[k]=1.4826*mad
    if len(scales)<5:return None
    def dist(s):
        return math.sqrt(st.fmean(((s["features"][k]-features[k])/scale)**2 for k,scale in scales.items()))
    neighbors=sorted(usable,key=lambda s:(dist(s),s["signal_date"]))[:MIN_TRAIN]
    return {key:{"matched":sum(fn(s["net_return_percent"]) for s in neighbors)/len(neighbors),
                 "unconditional":sum(fn(s["net_return_percent"]) for s in train)/len(train)}
            for key,fn in EVENTS.items()}

def summarize(records,counts):
    out={"status":"RETROSPECTIVE_PROXY_ONLY" if len(records)>=MIN_TEST and counts["unresolved"]==0 and counts["unknown_training"]==0 else "INSUFFICIENT_EVIDENCE",
         "scheduled_tests":sum(counts.values()),"evaluated":len(records),
         "unresolved":counts["unresolved"],"unknown_training":counts["unknown_training"],
         "minimum_training_samples":MIN_TRAIN,"minimum_test_samples":MIN_TEST,
         "execution_verified":False,"calibration_verified":False,"events":{}}
    for key in EVENTS:
        data=[(r["prediction"][key]["matched"],r["prediction"][key]["unconditional"],r["actual"][key]) for r in records]
        if len(data)<MIN_TEST or counts["unresolved"] or counts["unknown_training"]:
            out["events"][key]={"brier_matched":None,"brier_unconditional":None,"reliability_bins":None}
            continue
        bins=[]
        for i in range(5):
            group=[(p,a) for p,_,a in data if min(4,int(p*5))==i]
            if group:bins.append({"bin_low":i/5,"bin_high":(i+1)/5,"count":len(group),
                 "mean_predicted":round(st.fmean(p for p,a in group),6),
                 "observed_rate":round(st.fmean(a for p,a in group),6)})
        out["events"][key]={"brier_matched":round(st.fmean((p-a)**2 for p,_,a in data),6),
              "brier_unconditional":round(st.fmean((u-a)**2 for _,u,a in data),6),"reliability_bins":bins}
    return out

def evaluate(samples):
    """Fixed 60/20/20 chronological split; expanding development and frozen final.

    Inputs are disjoint observed-bar outcome blocks from historical_proxy.
    No tuning or selection against the final segment. The segment may already
    have been observed by other research, so it is NOT an independent holdout.
    """
    n=len(samples);a=int(n*.6);b=int(n*.8)
    if any(x["exit_date"]>=y["signal_date"] for x,y in zip(samples,samples[1:])):
        raise ValueError("OVERLAPPING_OUTCOMES")
    output={"method":"FIXED_CHRONOLOGICAL_PROXY_SPLIT",
        "sample_count":n,"initial_train":a,"development":b-a,"final_segment":n-b,
        "embargo_observed_bars":1,"independent_holdout_verified":False,
        "thresholds_fitted_to_holdout":False,"production_strategy_approved":False}
    for name,start,end,frozen in (("walk_forward_development",a,b,False),("frozen_final_segment",b,n,True)):
        records=[];counts=Counter()
        for i in range(start,end):
            s=samples[i]
            if s["status"]!="ADJUSTED_PRICE_PROXY":
                counts["unresolved"]+=1;continue
            history=samples[:b if frozen else i]
            # Require the training outcomes to finish before the signal.
            # historical_proxy also leaves one observed bar unused.
            train=[x for x in history if x["exit_date"]<s["signal_date"]]
            prediction=fit_predict(train,s.get("features"))
            if prediction is None:
                counts["unknown_training"]+=1;continue
            records.append({"prediction":prediction,"actual":{k:int(fn(s["net_return_percent"])) for k,fn in EVENTS.items()}})
            counts["evaluated"]+=1
        output[name]=summarize(records,counts)
    output["validation_status"]="RESEARCH_ONLY"
    return output
