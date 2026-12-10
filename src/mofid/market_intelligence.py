import os
import json
import math

from pathlib import Path
from datetime import datetime, timezone

os.umask(0o077)

HOME = Path.home()

BACKTEST_REPORT = (
    HOME / "market/backtest-v2-report.json"
)

PORTFOLIO_REPORT = (
    HOME / "reports/mofid-report.json"
)

MINIMUM_SAMPLE = 30

MAX_PORTFOLIO_AGE_HOURS = 24

CONCENTRATION_WARNING_PERCENT = 20

CONCENTRATION_HIGH_PERCENT = 30


def normalize_symbol(value):

    return (
        str(value)
        .replace("ي", "ی")
        .replace("ك", "ک")
        .replace("\u200c", "")
        .replace(" ", "")
        .strip()
    )


def finite_number(value):

    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def read_json(path):

    if not path.is_file():
        return None

    data = json.loads(
        path.read_text(
            encoding="utf-8"
        )
    )

    if not isinstance(data, dict):

        raise ValueError(
            "INVALID_REPORT_STRUCTURE"
        )

    return data


def age_hours(timestamp):

    if not isinstance(timestamp, str):
        return None

    try:

        observed = datetime.fromisoformat(
            timestamp.replace(
                "Z", "+00:00"
            )
        )

        if observed.tzinfo is None:
            return None

        age = (
            datetime.now(timezone.utc)
            - observed
        ).total_seconds() / 3600

        if age < -(5 / 60):
            return None

        return max(0, age)

    except ValueError:
        return None


def cost_result(section, scenario):

    return (
        section.get("results", {})
        .get(scenario, {})
    )


def statistics_summary(section):

    base = cost_result(
        section,
        "BASE_COST"
    )

    high = cost_result(
        section,
        "HIGH_COST"
    )

    low = cost_result(
        section,
        "LOW_COST"
    )

    return {
        "trades": base.get(
            "trades", 0
        ),
        "win_rate_percent": base.get(
            "win_rate_percent"
        ),
        "average_return_percent": base.get(
            "average_trade_return_percent"
        ),
        "profit_factor": base.get(
            "profit_factor"
        ),
        "low_cost_average_return_percent":
            low.get(
                "average_trade_return_percent"
            ),
        "high_cost_average_return_percent":
            high.get(
                "average_trade_return_percent"
            ),
        "worst_trade_percent": base.get(
            "worst_trade_percent"
        ),
        "unresolved_trades":
            section.get(
                "signal_statuses", {}
            ).get(
                "UNRESOLVED_TRADE", 0
            )
    }


def assess_evidence(
    development,
    holdout
):

    dev_n = development["trades"]
    test_n = holdout["trades"]

    dev_return = development[
        "average_return_percent"
    ]

    test_return = holdout[
        "average_return_percent"
    ]

    high_return = holdout[
        "high_cost_average_return_percent"
    ]

    pf = holdout["profit_factor"]

    if (
        dev_n < MINIMUM_SAMPLE
        or test_n < MINIMUM_SAMPLE
    ):

        return "INSUFFICIENT_EVIDENCE"

    if not all(
        finite_number(value)
        for value in (
            dev_return,
            test_return,
            high_return,
            pf
        )
    ):

        return "INCOMPLETE_EVIDENCE"

    if (
        dev_return <= 0
        and test_return <= 0
    ):

        return "NEGATIVE_HISTORICAL_RESULT"

    if (
        dev_return <= 0
        or test_return <= 0
    ):

        return "PERIOD_DEPENDENT"

    if high_return <= 0:

        return "COST_SENSITIVE"

    if pf < 1.2:

        return "WEAK_HISTORICAL_RESULT"

    return "POSITIVE_EXPLORATORY_EVIDENCE"


def backtest_evidence(
    report,
    horizon,
    group=None
):

    if not report:

        return {
            "status": "UNAVAILABLE",
            "model_validated": False
        }

    section = report.get(
        "results", {}
    ).get(
        horizon, {}
    )

    development = section.get(
        "DEVELOPMENT", {}
    )

    holdout = section.get(
        "HOLDOUT", {}
    )

    if group is not None:

        development = development.get(
            "groups", {}
        ).get(group, {})

        holdout = holdout.get(
            "groups", {}
        ).get(group, {})

    dev = statistics_summary(
        development
    )

    test = statistics_summary(
        holdout
    )

    status = assess_evidence(
        dev,
        test
    )

    return {
        "status": status,
        "scope": (
            "ASSET_GROUP"
            if group
            else "INVESTMENT_HORIZON"
        ),
        "group": group,
        "model": report.get(
            "model"
        ),
        "backtest_run_id": report.get(
            "run_id"
        ),
        "backtest_generated_at":
            report.get(
                "generated_at"
            ),
        "split_date": report.get(
            "split_date"
        ),
        "development": dev,
        "holdout": test,
        "minimum_sample_per_period":
            MINIMUM_SAMPLE,
        "model_validated": False,
        "independent_validation": False,
        "full_ranking_validated": False,
        "included_in_scoring": False
    }


def load_portfolio():

    report = read_json(
        PORTFOLIO_REPORT
    )

    if not report:

        return {
            "status": "UNAVAILABLE",
            "positions": {}
        }

    age = age_hours(
        report.get(
            "generated_at"
        )
    )

    if (
        age is None
        or age > MAX_PORTFOLIO_AGE_HOURS
    ):

        return {
            "status": "STALE_OR_UNVERIFIED",
            "positions": {},
            "age_hours": age
        }

    holdings = report.get(
        "portfolio"
    )

    if not isinstance(
        holdings, list
    ):

        return {
            "status": "INVALID_PORTFOLIO",
            "positions": {}
        }

    positions = {}

    total_market_value = 0

    for item in holdings:

        value = item.get(
            "market_value"
        )

        if (
            not finite_number(value)
            or value < 0
        ):

            return {
                "status": "INVALID_MARKET_VALUE",
                "positions": {}
            }

        total_market_value += value

    if total_market_value <= 0:

        return {
            "status": "EMPTY_PORTFOLIO",
            "positions": {},
            "total_market_value_irr": 0
        }

    for item in holdings:

        symbol = normalize_symbol(
            item.get(
                "symbol", ""
            )
        )

        if not symbol:

            return {
                "status": "SYMBOL_MISSING",
                "positions": {}
            }

        if symbol in positions:

            return {
                "status": "DUPLICATE_SYMBOL",
                "positions": {}
            }

        value = item["market_value"]

        weight = (
            value
            / total_market_value
            * 100
        )

        if weight >= CONCENTRATION_HIGH_PERCENT:

            concentration = "HIGH"

        elif weight >= CONCENTRATION_WARNING_PERCENT:

            concentration = "ELEVATED"

        else:

            concentration = "NORMAL"

        positions[symbol] = {
            "symbol": item["symbol"],
            "quantity": item.get(
                "quantity"
            ),
            "average_price_irr": item.get(
                "average_price"
            ),
            "market_value_irr": value,
            "portfolio_weight_percent":
                round(weight, 4),
            "unrealized_profit_irr":
                item.get(
                    "unrealized_profit"
                ),
            "unrealized_profit_percent":
                item.get(
                    "unrealized_profit_percent"
                ),
            "concentration_status":
                concentration
        }

    return {
        "status": "AVAILABLE",
        "generated_at": report.get(
            "generated_at"
        ),
        "age_hours": round(age, 4),
        "total_market_value_irr":
            total_market_value,
        "positions": positions
    }


def portfolio_context(
    item,
    portfolio,
    unique_symbols
):

    if portfolio["status"] != "AVAILABLE":

        return {
            "status": portfolio["status"],
            "held": None
        }

    symbol = normalize_symbol(
        item.get(
            "symbol", ""
        )
    )

    if symbol not in unique_symbols:

        return {
            "status": "AMBIGUOUS_SYMBOL",
            "held": None
        }

    position = portfolio[
        "positions"
    ].get(symbol)

    if position is None:

        return {
            "status": "NOT_HELD",
            "held": False,
            "portfolio_weight_percent": 0,
            "identity_method":
                "NORMALIZED_SYMBOL_MATCH",
            "portfolio_generated_at":
                portfolio.get(
                    "generated_at"
                )
        }

    return {
        "status": "HELD",
        "held": True,
        **position,
        "identity_method":
            "NORMALIZED_SYMBOL_MATCH",
        "isin_verified": False,
        "portfolio_generated_at":
            portfolio.get(
                "generated_at"
            )
    }


def execution_status(
    levels,
    evidence
):

    setup_status = levels.get(
        "status",
        "UNAVAILABLE"
    )

    evidence_status = evidence.get(
        "status",
        "UNAVAILABLE"
    )

    if setup_status not in (
        "RESEARCH_SETUP",
        "WAIT_FOR_ENTRY_ZONE"
    ):

        return "NO_COMPLETE_SETUP"

    if evidence_status in (
        "NEGATIVE_HISTORICAL_RESULT",
        "WEAK_HISTORICAL_RESULT"
    ):

        return "HISTORICAL_MODEL_WARNING"

    if setup_status == "WAIT_FOR_ENTRY_ZONE":

        return "WATCH_ENTRY_ZONE"

    return "RESEARCH_ONLY"


def enrich_intelligence(report):

    backtest = read_json(
        BACKTEST_REPORT
    )

    portfolio = load_portfolio()

    details = report.get(
        "details", []
    )

    symbol_counts = {}

    for item in details:

        symbol = normalize_symbol(
            item.get(
                "symbol", ""
            )
        )

        symbol_counts[symbol] = (
            symbol_counts.get(
                symbol, 0
            ) + 1
        )

    unique_symbols = {
        symbol
        for symbol, count
        in symbol_counts.items()
        if count == 1
    }

    horizon_evidence = {}

    group_evidence = {}

    groups = {
        item.get(
            "group", "UNKNOWN"
        )
        for item in details
    }

    for horizon in report.get(
        "rankings", {}
    ):

        horizon_evidence[horizon] = (
            backtest_evidence(
                backtest,
                horizon
            )
        )

        group_evidence[horizon] = {
            group: backtest_evidence(
                backtest,
                horizon,
                group
            )
            for group in groups
        }

    indexed = {}

    held_count = 0

    for item in details:

        isin = item["isin"]

        group = item.get(
            "group", "UNKNOWN"
        )

        context = portfolio_context(
            item,
            portfolio,
            unique_symbols
        )

        item["portfolio_context"] = (
            context
        )

        if context.get("held") is True:

            held_count += 1

        intelligence = {}

        for horizon, evidence in (
            horizon_evidence.items()
        ):

            levels = item.get(
                "trade_levels", {}
            ).get(
                horizon, {}
            )

            group_result = group_evidence[
                horizon
            ][group]

            intelligence[horizon] = {
                "historical_evidence":
                    evidence,
                "asset_group_evidence":
                    group_result,
                "execution_status":
                    execution_status(
                        levels,
                        evidence
                    ),
                "research_only": True,
                "score_modified": False
            }

        item["intelligence"] = (
            intelligence
        )

        indexed[isin] = item

    for horizon, buckets in (
        report.get(
            "rankings", {}
        ).items()
    ):

        for rows in buckets.values():

            for row in rows:

                item = indexed.get(
                    row.get("isin"),
                    {}
                )

                row["portfolio_context"] = (
                    item.get(
                        "portfolio_context",
                        {
                            "status":
                                "UNAVAILABLE"
                        }
                    )
                )

                row["intelligence"] = (
                    item.get(
                        "intelligence", {}
                    ).get(
                        horizon,
                        {
                            "status":
                                "UNAVAILABLE"
                        }
                    )
                )

    positions = portfolio.get(
        "positions", {}
    )

    report["intelligence_summary"] = {
        "historical_model_available":
            backtest is not None,
        "model_validated": False,
        "portfolio_status":
            portfolio["status"],
        "portfolio_generated_at":
            portfolio.get(
                "generated_at"
            ),
        "portfolio_positions":
            len(positions),
        "held_symbols_in_market_scan":
            held_count,
        "total_portfolio_market_value_irr":
            portfolio.get(
                "total_market_value_irr"
            ),
        "concentration_warning_percent":
            CONCENTRATION_WARNING_PERCENT,
        "concentration_high_percent":
            CONCENTRATION_HIGH_PERCENT,
        "horizon_evidence":
            horizon_evidence,
        "original_scores_preserved": True,
        "automatic_trading": False
    }

    print(
        "\n========== HISTORICAL MODEL EVIDENCE =========="
    )

    for horizon, item in (
        horizon_evidence.items()
    ):

        print(
            horizon.upper(),
            "| STATUS:",
            item["status"],
            "| DEVELOPMENT_TRADES:",
            item.get(
                "development", {}
            ).get(
                "trades"
            ),
            "| HOLDOUT_TRADES:",
            item.get(
                "holdout", {}
            ).get(
                "trades"
            )
        )

    print(
        "\n========== PORTFOLIO INTELLIGENCE =========="
    )

    print(
        "PORTFOLIO_STATUS:",
        portfolio["status"]
    )

    print(
        "PORTFOLIO_POSITIONS:",
        len(positions)
    )

    print(
        "HELD_SYMBOLS_IN_SCAN:",
        held_count
    )

    for position in sorted(
        positions.values(),
        key=lambda item:
            item["portfolio_weight_percent"],
        reverse=True
    ):

        print(
            position["symbol"],
            "| WEIGHT:",
            position[
                "portfolio_weight_percent"
            ],
            "| CONCENTRATION:",
            position[
                "concentration_status"
            ]
        )

    print(
        "MARKET_INTELLIGENCE_ENRICHED: PASS"
    )

    return report

