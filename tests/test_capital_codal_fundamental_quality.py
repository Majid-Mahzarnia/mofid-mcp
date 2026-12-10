from pathlib import Path
import sys
import unittest
import datetime as dt
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
import fundamental_quality as q
NOW=dt.datetime(2026,12,10,20,tzinfo=dt.timezone.utc)
def fixture():
    facts={k:{"current":{"value":v}} for k,v in {"net_profit":100,"operating_cash_flow":20,"equity":60,"assets":100,"liabilities":40,"current_assets":30,"current_liabilities":20}.items()}
    return {"symbol":"فایرا","tracing_no":"1652056","scope":"CONSOLIDATED","industry_model":"INDUSTRIAL_TEMPLATE_RESEARCH",
        "published_at":NOW.isoformat(),"period_end":"1405/06/31","status":"INTERNAL_CHECKS_PASS","ranking_eligible":False,
        "facts":facts,"checks":[{"name":k,"status":"PASS"} for k in ("cash_reconcile","cash_open_cross","cash_close_cross")],
        "warnings":[],"audit_assurance":"TITLE_COLUMN_CONFLICT_REVIEW"}
class Tests(unittest.TestCase):
    def test_quality_signals_do_not_become_scores(self):
        r=q.quality(fixture(),{"raw_replay_this_run":True},NOW)
        self.assertIsNone(r["fundamental_score"])
        self.assertFalse(r["ranking_eligible"])
        self.assertFalse(r["descriptive_signals"]["operating_cash_flow_at_least_net_profit"])
        self.assertTrue(r["descriptive_signals"]["current_assets_cover_current_liabilities"])
        self.assertIn("AUDIT_LABEL_CONFLICT",r["blocking_reasons"])
    def test_cash_failure_and_bank_not_zero_filled(self):
        f=fixture();f["industry_model"]="BANK";f["checks"][0]["status"]="FAIL";f["status"]="PARTIAL_OR_FAILED_CHECKS"
        r=q.quality(f,{"raw_replay_this_run":False},NOW)
        self.assertIsNone(r["descriptive_signals"]["positive_operating_cash_flow"])
        self.assertIsNone(r["descriptive_signals"]["current_assets_cover_current_liabilities"])
        self.assertIn("ACCOUNTING_CHECKS_REVIEW",r["blocking_reasons"])
        self.assertIn("RAW_REPLAY_NOT_PERFORMED_THIS_RUN",r["blocking_reasons"])
if __name__=="__main__":unittest.main()
