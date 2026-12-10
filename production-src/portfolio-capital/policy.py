"""Explicit capital-first research veto. No settings can approve live trading."""
import math
import json
from pathlib import Path

DEFAULT={"loss_limit_percent":1.0,
         "max_probability_any_loss_percent":None,
         "max_probability_loss_above_limit_percent":None,
         "max_expected_shortfall95_loss_percent":None,
         "min_probability_profit_above_10_percent":None}

def load_policy(path=None):
    if path is None:return dict(DEFAULT)
    path=Path(path)
    if path.stat().st_size>16384:raise ValueError("POLICY_SIZE")
    d=json.loads(path.read_text())
    if not isinstance(d,dict) or set(d)-set(DEFAULT):raise ValueError("POLICY_KEYS")
    result={**DEFAULT,**d}
    for k,v in result.items():
        if v is None and k!="loss_limit_percent":continue
        if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=100:
            raise ValueError("POLICY_RANGE:"+k)
    return result

def gate(policy,quality,calendar_pass=False):
    # This research build cannot assert independent execution validation.
    # User-configurable limits never substitute for evidence.
    reasons=["INDEPENDENT_HOLDOUT_NOT_VERIFIED","EXECUTION_FEASIBILITY_UNKNOWN",
             "CALIBRATED_PROBABILITIES_UNKNOWN","MARKET_REGIME_UNKNOWN"]
    if quality.get("status")!="OK":reasons.append("SNAPSHOT_QUALITY_NOT_OK")
    if quality.get("system_health")!="OK":reasons.append("SYSTEM_HEALTH_NOT_CONFIRMED")
    if not calendar_pass:reasons.append("CALENDAR_55_FILTER_NOT_CONFIRMED")
    if any(policy[k] is None for k in DEFAULT if k!="loss_limit_percent"):reasons.append("RISK_LIMITS_NOT_CALIBRATED_OR_SPECIFIED")
    return {"decision":"NO_TRADE","hard_veto":True,"validation_status":"RESEARCH_ONLY",
            "risk_limits":policy,"reasons":reasons,
            "risk_of_capital_impairment":"UNKNOWN","strategy_approved":False,
            "note":"Loss tolerance is a policy preference, not a guaranteed stop-loss execution."}
