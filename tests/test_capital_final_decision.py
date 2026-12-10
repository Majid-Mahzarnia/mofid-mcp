from pathlib import Path
import sys
import datetime as dt
import json
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital"))
import final_decision as f
NOW=dt.datetime(2026,12,10,21,tzinfo=dt.timezone.utc)
ISIN="IRO1FOLD0001"
DAY="2026-12-09"
def fixture():
    x={k:{"schema_version":v[2],"status":"RESEARCH_ONLY","decision":"NO_TRADE","ranking_eligible":False,
        "trade_actions_available":False,"generated_at":NOW.isoformat()} for k,v in f.SOURCES.items()}
    def row(**kwargs):return {"symbol":"TEST","decision":"NO_TRADE","ranking_eligible":False,**kwargs}
    x["downside"].update(universe=1,scope={"last_calendar_date":DAY},forecast_calibrated=False,
        cost_geometry={k:{"immediate_net_loss_limit_1_feasible":False} for k in ("BASE_COST","HIGH_COST")},
        symbols={ISIN:row(technical_features=None)})
    x["context"].update(scope={"asof":DAY,"universe":1},execution_verified=False,money_flow_final_session_verified=False,
        market_regime="UNKNOWN",source_table_counts={"money_flow_observations":0},
        symbols={ISIN:row(execution={"status":"INSUFFICIENT_EVIDENCE"},money_flow={"5":{"status":"INSUFFICIENT_EVIDENCE"}})})
    x["entry"].update(scope={"asof":DAY,"universe":1},execution_verified=False,actual_fee_schedule_verified=False,
        symbols={ISIN:row(horizons={"short":{"status":"INSUFFICIENT_EVIDENCE"}})})
    x["readiness"].update(universe=1,verified_flow_promotions=0,raw_candle_imports=0,candles_by_adjusted={"1":100})
    s={"blocks":1,"resolved_blocks":0,"unresolved_blocks":1,"loss_gt_1_count":0,"above_10_count":0,"compound_return_percent":None}
    x["replay"].update(scope={"last_date":DAY,"universe":1},independent_holdout_verified=False,execution_verified=False,
        horizons={h:{"blocks":3,"initial_history_blocks":1,"development_blocks":1,"final_blocks":1,"sample_floor_met":False,
            "splits":{"frozen_final_segment":{"blocks":1,"costs":{k:{"fixed_rule":dict(s)} for k in ("BASE_COST","HIGH_COST")}}}} for h in f.HORIZONS})
    x["fundamental"].update(scoring_eligible_reports=0,reports=1,expected_reports=1,score_model_validated=False,financial_values_verified=False)
    x["portfolio"].update(portfolio_source_age_seconds=10,portfolio_source_fresh=True,holding_count=1,holdings=[{"symbol":"SECRET_PRIVATE_MARKER"}])
    return x
class Tests(unittest.TestCase):
    def test_no_trade_and_privacy(self):
        public,private=f.integrate(fixture(),NOW)
        self.assertEqual(public["validated_candidates"],0)
        self.assertEqual(public["final_ranking"],[])
        self.assertIsNone(public["symbols"][ISIN]["monthly_profit_probability_percent"])
        self.assertIn("MONTHLY_FINAL_OUTCOMES_UNRESOLVED",public["blocking_reasons"])
        self.assertNotIn("SECRET_PRIVATE_MARKER",json.dumps(public))
        self.assertNotIn("portfolio",public["source_meta"])
        self.assertNotIn("holding_count",public)
        self.assertEqual(private["holding_count"],1)
    def test_identity_conflict(self):
        x=fixture();x["context"]["symbols"][ISIN]["symbol"]="OTHER"
        with self.assertRaisesRegex(ValueError,"SYMBOL_NAME_MISMATCH"):f.integrate(x,NOW)
    def test_wrong_schema_and_approval_rejected(self):
        x=fixture();x["downside"]["ranking_eligible"]=True
        with self.assertRaisesRegex(ValueError,"SOURCE_CONTRACT"):f.integrate(x,NOW)
    def test_stale_input_never_approved(self):
        x=fixture();x["context"]["generated_at"]=(NOW-dt.timedelta(days=3)).isoformat()
        public,_=f.integrate(x,NOW)
        self.assertIn("STALE_RESEARCH_INPUT",public["blocking_reasons"])
        self.assertEqual(public["decision"],"NO_TRADE")
    def test_portfolio_ages_at_integration(self):
        x=fixture();x["portfolio"]["generated_at"]=(NOW-dt.timedelta(hours=2)).isoformat()
        _,private=f.integrate(x,NOW)
        self.assertFalse(private["portfolio_fresh"])
        self.assertIsNone(private["holding_count"])
    def test_unresolved_compound_rejected(self):
        x=fixture();x["replay"]["horizons"]["22"]["splits"]["frozen_final_segment"]["costs"]["HIGH_COST"]["fixed_rule"]["compound_return_percent"]=10
        with self.assertRaisesRegex(ValueError,"UNRESOLVED_COMPOUND_RETURN"):f.integrate(x,NOW)
if __name__=="__main__":unittest.main()
