import importlib.util
import os
import sys
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "production-src" / "portfolio-mcp"))
from operational import analyze_portfolio, position_size, strategy_status
from action_plan import build_action_plan, resolve_trade_levels

spec = importlib.util.spec_from_file_location(
    "public_auth_web",
    ROOT / "production-src" / "mofid-auth-web" / "auth_web.py",
)
auth_web = importlib.util.module_from_spec(spec)
spec.loader.exec_module(auth_web)


def fixture():
    now = datetime.now(timezone.utc).isoformat()
    iran_date = datetime.now(timezone(timedelta(hours=3, minutes=30))).date().isoformat()
    report = {
        "status": "OK", "provider": "MOFID", "mode": "REAL_CACHED_REPORT",
        "currency": "IRR", "generated_at": now,
        "portfolio": [{"symbol": "HOLDING", "quantity": 10000, "market_price": 10000}],
    }
    outcomes = {
        h: {str(i): {"ALL": {"costs": {"BASE_COST": {
            "trades": 100, "mean_return_percent": mean, "profit_factor": pf,
        }}}} for i in range(1, 4)}
        for h, mean, pf in (("short", -2, 0.5), ("medium", 5, 2))
    }
    snap = {
        "status": "OK", "generated_at": now, "sections": {"quality": {
            "status": "OK", "temporal_validation": {
                "status": "COMPLETED_EXPLORATORY", "report_stale": False,
                "results": outcomes,
            }
        }}, "operational_trade_levels": {},
    }
    rows = []
    for i in range(3):
        isin = f"TEST{i}"
        row = {
            "isin": isin, "symbol": isin, "group": "EQUITY",
            "status": "RESEARCH_CANDIDATE", "score": 90,
            "source_run_id": "RUN1", "analysis_generated_at": now,
            "last_trade_date": iran_date, "price_irr": 10000,
        }
        rows.append(row)
        snap["operational_trade_levels"][isin] = {"medium": {
            "run_id": "RUN1", "trade_date": iran_date, "observed_at": now,
            "levels": {
                "status": "RESEARCH_SETUP", "candle_date": iran_date,
                "market_price_irr": 10000, "entry_low_irr": 9800,
                "entry_high_irr": 10000, "stop_loss_irr": 9500,
                "target_1_irr": 12000, "minimum_required_rr": 2,
                "maximum_risk_percent": 12,
            },
        }}
    market = {
        "status": "OK", "provider": "MOFID", "currency": "IRR",
        "generated_at": now, "rankings": {"medium": {"top10": rows}},
    }
    return report, market, snap, rows


class OperationalTests(unittest.TestCase):
    def test_portfolio(self):
        report, _, _, _ = fixture()
        data = analyze_portfolio(report)
        self.assertEqual(data["status"], "OK")
        self.assertEqual(data["invested_market_value_irr"], 100000000)
        self.assertIsNone(data["available_cash_irr"])

    def test_sizing(self):
        data = position_size(100000000, 20000000, 10000, 9500, 12000)
        self.assertEqual(data["quantity"], 1462)
        self.assertLessEqual(data["estimated_stop_loss_irr"], 1000000)
        self.assertLessEqual(data["estimated_total_cost_irr"], 20000000)
        self.assertEqual(position_size(100000000, 0, 10000, 9500, 12000)["quantity"], 0)
        self.assertEqual(position_size(100000000, 20000000, 10000, 11000, 12000)["status"], "INVALID_LIMITS")

    def test_plan_and_shared_budget(self):
        report, market, snap, _ = fixture()
        plan = build_action_plan(report, market, snap, available_cash_irr=20000000)
        self.assertEqual(plan["status"], "CONDITIONAL_PLAN_READY")
        self.assertEqual(len(plan["candidates"]), 3)
        self.assertLessEqual(sum(x["estimated_cost_irr"] for x in plan["candidates"]), 20000000.03)
        self.assertLessEqual(sum(x["estimated_stop_loss_irr"] for x in plan["candidates"]), 3600000.03)
        self.assertEqual(plan["orders"], [])
        self.assertFalse(plan["execution_enabled"])
        self.assertFalse(plan["production_strategy_approved"])

    def test_zero_cash(self):
        report, market, snap, _ = fixture()
        plan = build_action_plan(report, market, snap)
        self.assertEqual(plan["status"], "CONDITIONAL_PLAN_READY")
        self.assertTrue(all(x["hypothetical_quantity"] == 0 for x in plan["candidates"]))

    def test_short_gate(self):
        report, market, snap, _ = fixture()
        self.assertEqual(build_action_plan(report, market, snap, horizon="short")["status"], "STRATEGY_GATE_BLOCKED")
        self.assertFalse(strategy_status(snap)["production_strategy_approved"])

    def test_exact_run(self):
        _, _, snap, rows = fixture()
        self.assertIsNone(resolve_trade_levels(rows[0], snap, "medium")[1])
        snap["operational_trade_levels"]["TEST0"]["medium"]["run_id"] = "WRONG"
        self.assertEqual(resolve_trade_levels(rows[0], snap, "medium")[1], "TRADE_LEVEL_RUN_MISMATCH")

    def test_invalid_setup(self):
        _, _, snap, rows = fixture()
        snap["operational_trade_levels"]["TEST0"]["medium"]["levels"]["status"] = "RISK_TOO_HIGH"
        self.assertEqual(resolve_trade_levels(rows[0], snap, "medium")[1], "SETUP_RISK_TOO_HIGH")

    def test_missing_levels(self):
        _, _, _, rows = fixture()
        self.assertEqual(resolve_trade_levels(rows[0], {}, "medium")[1], "TRADE_LEVEL_RECORD_MISSING")

    def test_origin_policy(self):
        with patch.dict(os.environ, {"PORTFOLIO_AUTH_URL": "https://example.invalid/"}, clear=True):
            hosts, origins = auth_web.auth_origin_policy()
            self.assertEqual(hosts, {"example.invalid", "example.invalid:443"})
            self.assertEqual(origins, {"https://example.invalid", "https://example.invalid:443"})
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(auth_web.auth_origin_policy(), (set(), set()))
        for value in ("http://example.invalid/", "https://user:pass@example.invalid/",
                      "https://example.invalid:444/", "https://example.invalid/path",
                      "https://example.invalid/?x=1", "https://example.invalid/#x",
                      "https://example.invalid:bad/"):
            with patch.dict(os.environ, {"PORTFOLIO_AUTH_URL": value}, clear=True):
                self.assertEqual(auth_web.auth_origin_policy(), (set(), set()))


if __name__ == "__main__":
    unittest.main()
