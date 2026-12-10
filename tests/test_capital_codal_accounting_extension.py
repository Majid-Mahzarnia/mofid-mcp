from pathlib import Path
import sys
import unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"production-src/portfolio-capital/codal"))
import accounting_extension as e
import discovery as d
class Tests(unittest.TestCase):
    def test_exact_observed_templates(self):
        self.assertEqual(e.STANDALONE["BALANCE"]["assets"][:2],(22,33))
        self.assertEqual(e.STANDALONE["CASH_FLOW"]["fx_cash_effect"][:2],(46,38))
        self.assertEqual(e.CONSOLIDATED["CASH_FLOW"]["fx_cash_effect"][:2],(56,42))
        self.assertEqual(e.comparability(e.SPECS["1640349"]),"SAME_END_DATE_PRIOR_YEAR_DURATION_UNVERIFIED")
        self.assertEqual(e.comparability(e.SPECS["1587543"]),"FISCAL_END_MISMATCH")
    def test_audit_conflict(self):
        self.assertEqual(e.audit_header(["دوره منتهی به 1405/06/31","جهت ارائه به حسابرس"]),"SUBMITTED_TO_AUDITOR")
        self.assertEqual(e.audit_header(["حسابرسی شده"]),"AUDITED_COLUMN_LABEL")
        self.assertEqual(e.audit_header(["حسابرسی نشده"]),"UNKNOWN_OR_UNAUDITED")
    def test_comparison_ratios_never_promoted(self):
        facts={"revenue":{"current":{"value":100},"comparative":{"value":10}}}
        with patch.object(e.a,"ratios",return_value=({"gross_margin_pct":"10","revenue_nominal_growth_pct":"900","roe_six_month_pct":"99"},[])) as f:
            ratios,missing=e.safe_ratios(facts,[])
            self.assertEqual(ratios,{"gross_margin_pct":"10"})
            self.assertNotIn("comparative",f.call_args.args[0]["revenue"])
            self.assertIn("roe_six_month_pct",missing)
    def test_column_period_mismatch_stops(self):
        c={"column":2,"headers":[{"value":"1405/06/31"}],"metadata":{"periodEndToDate":[{"value":"1405/03/31"}],
            "columnCode":[{"value":2}],"isVisible":[{"value":True}]}}
        with self.assertRaisesRegex(d.Stop,"COLUMN_PERIOD_METADATA"):
            e.column({"columns":[c]},2,"1405/06/31")
if __name__=="__main__":unittest.main()
