import os
import re
import json
import math
import statistics

from datetime import datetime, timezone
from decimal import Decimal
from contextlib import closing

from market_storage import connect

os.umask(0o077)

LABELS = {
    "retail_buy_per_capita_irr": "سرانه خرید حقیقی",
    "retail_sell_per_capita_irr": "سرانه فروش حقیقی",
    "buyer_power": "قدرت خریدار به فروشنده",
    "net_retail_money_irr": "ورود پول حقیقی"
}

DIGITS = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789"
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS money_flow_observations (
    id INTEGER PRIMARY KEY,
    run_id TEXT NOT NULL,
    isin TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    retail_buy_per_capita_irr INTEGER,
    retail_sell_per_capita_irr INTEGER,
    buyer_power REAL,
    net_retail_money_irr INTEGER,
    payload_json TEXT NOT NULL,
    UNIQUE(run_id, isin)
);

CREATE INDEX IF NOT EXISTS idx_money_flow_history
ON money_flow_observations(
    isin,
    trade_date,
    observed_at
);

CREATE TABLE IF NOT EXISTS money_flow_discovery_samples (
    run_id TEXT PRIMARY KEY,
    observed_at TEXT NOT NULL,
    status TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
"""


def normalize(value):

    return (
        str(value)
        .translate(DIGITS)
        .replace("−", "-")
        .replace("٫", ".")
        .replace("٬", ",")
        .replace("\u200c", " ")
        .strip()
    )


def number(value):

    text = normalize(value).replace(",", "")

    if not re.fullmatch(
        r"[+-]?\d+(?:\.\d+)?",
        text
    ):

        raise ValueError("INVALID_NUMERIC_VALUE")

    result = Decimal(text)

    if not result.is_finite():

        raise ValueError("NON_FINITE_VALUE")

    return result


def money_to_irr(value, unit):

    amount = number(value)
    unit = normalize(unit)

    multipliers = {
        "ریال": Decimal(1),
        "تومان": Decimal(10),
        "هزار تومان": Decimal(10000),
        "میلیون تومان": Decimal(10000000),
        "میلیارد تومان": Decimal(10000000000),
        "هزار میلیارد تومان": Decimal(10000000000000),
        "هزار ریال": Decimal(1000),
        "میلیون ریال": Decimal(1000000),
        "میلیارد ریال": Decimal(1000000000)
    }

    if unit not in multipliers:

        raise ValueError("UNKNOWN_CURRENCY_UNIT")

    result = amount * multipliers[unit]

    if result != result.to_integral_value():

        raise ValueError("NON_INTEGER_IRR")

    if abs(result) > 9223372036854775807:

        raise OverflowError("SQLITE_INTEGER_LIMIT")

    return int(result)


def quantity(value):

    text = normalize(value).replace(",", "")

    match = re.fullmatch(
        r"(\d+(?:\.\d+)?)([KMBT]?)",
        text,
        re.I
    )

    if not match:

        raise ValueError("INVALID_QUANTITY")

    units = {
        "": Decimal(1),
        "K": Decimal(1000),
        "M": Decimal(1000000),
        "B": Decimal(1000000000),
        "T": Decimal(1000000000000)
    }

    result = (
        Decimal(match.group(1))
        * units[match.group(2).upper()]
    )

    return int(result)


def percent(value):

    text = normalize(value)

    if not text.endswith("%"):

        raise ValueError("INVALID_PERCENT")

    result = float(number(text[:-1]))

    if not 0 <= result <= 100:

        raise ValueError("PERCENT_OUT_OF_RANGE")

    return result


def parse_metrics(raw):

    result = {}

    for key, label in LABELS.items():

        if key not in raw:

            raise ValueError("MISSING_" + key)

        parts = [
            normalize(item)
            for item in raw[key].splitlines()
            if normalize(item)
        ]

        if not parts or parts[0] != label:

            raise ValueError("LABEL_MISMATCH_" + key)

        if key == "buyer_power":

            if len(parts) != 2:

                raise ValueError("INVALID_POWER_ROW")

            result[key] = float(
                number(parts[1])
            )

        else:

            if len(parts) != 3:

                raise ValueError("INVALID_MONEY_ROW")

            result[key] = money_to_irr(
                parts[1],
                parts[2]
            )

    buy = result["retail_buy_per_capita_irr"]
    sell = result["retail_sell_per_capita_irr"]
    reported_power = result["buyer_power"]

    if buy < 0 or sell < 0 or reported_power < 0:

        raise ValueError("NEGATIVE_CAPITA_OR_POWER")

    calculated_power = None

    if sell > 0:

        calculated_power = buy / sell

        tolerance = max(
            0.02,
            abs(calculated_power) * 0.01
        )

        if abs(
            calculated_power - reported_power
        ) > tolerance:

            raise ValueError("BUYER_POWER_MISMATCH")

    result["calculated_buyer_power"] = (
        calculated_power
    )

    result["money_flow_direction"] = (
        "INFLOW"
        if result["net_retail_money_irr"] > 0
        else "OUTFLOW"
        if result["net_retail_money_irr"] < 0
        else "NEUTRAL"
    )

    result["source_precision"] = "DISPLAY_ROUNDED"

    return result


def parse_participant_row(text, label):

    parts = [
        normalize(item)
        for item in text.splitlines()
        if normalize(item)
    ]

    if len(parts) != 7:

        raise ValueError(
            "PARTICIPANT_ROW_LENGTH_MISMATCH"
        )

    if parts[3] != label:

        raise ValueError(
            "PARTICIPANT_LABEL_MISMATCH"
        )

    left_count = number(parts[0])
    right_count = number(parts[6])

    for count in (left_count, right_count):

        if (
            count < 0
            or count != count.to_integral_value()
        ):

            raise ValueError("INVALID_PARTICIPANT_COUNT")

    return {
        "left_count": int(left_count),
        "left_volume_approx": quantity(parts[1]),
        "left_percent": percent(parts[2]),
        "right_percent": percent(parts[4]),
        "right_volume_approx": quantity(parts[5]),
        "right_count": int(right_count),
        "side_orientation_verified": False
    }


def extract_dom(page):

    result = {}

    for key, label in LABELS.items():

        visible = [
            element
            for element in page.get_by_text(
                label,
                exact=True
            ).all()
            if element.is_visible()
        ]

        if len(visible) != 1:

            raise ValueError(
                "LABEL_NOT_UNIQUE_" + key
            )

        result[key] = visible[0].evaluate(
            """
            el => {
                const parent = el.parentElement;
                if (!parent) return '';
                return parent.innerText.trim();
            }
            """
        )

    metrics = parse_metrics(result)

    participant_rows = {}

    for name, label in (
        ("retail", "حقیقی"),
        ("institutional", "حقوقی")
    ):

        visible = [
            element
            for element in page.get_by_text(
                label,
                exact=True
            ).all()
            if element.is_visible()
        ]

        if len(visible) != 1:

            raise ValueError(
                "PARTICIPANT_NOT_UNIQUE_" + name
            )

        raw = visible[0].evaluate(
            """
            el => {
                const parent = el.parentElement;
                if (!parent || !parent.parentElement) {
                    return '';
                }
                return parent.parentElement.innerText.trim();
            }
            """
        )

        participant_rows[name] = (
            parse_participant_row(raw, label)
        )

    for side in ("left", "right"):

        total = sum(
            row[side + "_percent"]
            for row in participant_rows.values()
        )

        if abs(total - 100) > 0.2:

            raise ValueError(
                "PARTICIPANT_PERCENT_MISMATCH"
            )

    metrics["participants"] = participant_rows

    return metrics


def database():

    conn = connect()
    conn.executescript(SCHEMA)

    return conn


def store_sample(run_id, observed_at, payload):

    with closing(database()) as conn:

        with conn:

            conn.execute(
                """
                INSERT INTO money_flow_discovery_samples (
                    run_id,
                    observed_at,
                    status,
                    payload_json
                )
                VALUES (?, ?, ?, ?)
                ON CONFLICT(run_id)
                DO UPDATE SET
                    observed_at=excluded.observed_at,
                    status=excluded.status,
                    payload_json=excluded.payload_json
                """,
                (
                    run_id,
                    observed_at,
                    "SYMBOL_IDENTITY_UNVERIFIED",
                    json.dumps(
                        payload,
                        ensure_ascii=False,
                        allow_nan=False
                    )
                )
            )


def store_verified(
    run_id,
    expected_isin,
    observed_isin,
    trade_date,
    identity_evidence,
    metrics
):

    if (
        not isinstance(expected_isin, str)
        or not re.fullmatch(
            r"[A-Z0-9]{12}",
            expected_isin
        )
        or expected_isin != observed_isin
    ):

        raise ValueError(
            "SYMBOL_IDENTITY_MISMATCH"
        )

    if identity_evidence not in (
        "VERIFIED_SYMBOL_COMPONENT",
        "VERIFIED_SYMBOL_API"
    ):

        raise ValueError(
            "INSUFFICIENT_IDENTITY_EVIDENCE"
        )

    if not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}",
        trade_date
    ):

        raise ValueError("INVALID_TRADE_DATE")

    datetime.strptime(
        trade_date,
        "%Y-%m-%d"
    )

    observed_at = datetime.now(
        timezone.utc
    ).isoformat()

    with closing(database()) as conn:

        with conn:

            conn.execute(
                """
                INSERT INTO money_flow_observations (
                    run_id,
                    isin,
                    observed_at,
                    trade_date,
                    source,
                    status,
                    retail_buy_per_capita_irr,
                    retail_sell_per_capita_irr,
                    buyer_power,
                    net_retail_money_irr,
                    payload_json
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)

                ON CONFLICT(run_id, isin)
                DO UPDATE SET
                    observed_at=excluded.observed_at,
                    trade_date=excluded.trade_date,
                    status=excluded.status,
                    retail_buy_per_capita_irr=
                        excluded.retail_buy_per_capita_irr,
                    retail_sell_per_capita_irr=
                        excluded.retail_sell_per_capita_irr,
                    buyer_power=excluded.buyer_power,
                    net_retail_money_irr=
                        excluded.net_retail_money_irr,
                    payload_json=excluded.payload_json
                """,
                (
                    run_id,
                    expected_isin,
                    observed_at,
                    trade_date,
                    "MOFID",
                    "VALID",
                    metrics["retail_buy_per_capita_irr"],
                    metrics["retail_sell_per_capita_irr"],
                    metrics["buyer_power"],
                    metrics["net_retail_money_irr"],
                    json.dumps(
                        metrics,
                        ensure_ascii=False,
                        allow_nan=False
                    )
                )
            )


def classify_volume(volumes):

    if len(volumes) < 21:

        return {
            "status": "INSUFFICIENT_HISTORY",
            "relative_volume": None
        }

    values = [
        float(value)
        for value in volumes[-21:]
    ]

    if any(
        not math.isfinite(value) or value < 0
        for value in values
    ):

        return {
            "status": "INVALID_VOLUME"
        }

    current = values[-1]
    history = values[:-1]

    average = statistics.mean(history)
    deviation = statistics.pstdev(history)

    if average <= 0:

        return {
            "status": "ZERO_BASELINE_VOLUME"
        }

    relative = current / average

    zscore = (
        (current - average) / deviation
        if deviation > 0
        else None
    )

    if relative >= 3:

        classification = "VERY_HIGH"

    elif relative >= 2:

        classification = "HIGH"

    elif relative >= 1.5:

        classification = "ELEVATED"

    else:

        classification = "NORMAL"

    return {
        "status": "VALID",
        "current_volume": current,
        "average_volume_20": average,
        "relative_volume": round(relative, 4),
        "volume_zscore": (
            round(zscore, 4)
            if zscore is not None
            else None
        ),
        "classification": classification,
        "baseline_sessions": 20,
        "session_completeness_required": True,
        "manipulation_detected": False
    }


def import_discovery():

    root = (
        __import__("pathlib").Path.home()
        / "market/money-flow"
    )

    files = sorted(
        root.rglob("targeted-discovery.json")
    )

    if not files:

        raise RuntimeError(
            "TARGETED_DISCOVERY_NOT_FOUND"
        )

    for file in files:

        data = json.loads(
            file.read_text(encoding="utf-8")
        )

        raw = {}

        for key, label in LABELS.items():

            entries = data["dom"].get(label, [])

            if len(entries) != 1:

                raise ValueError(
                    "DISCOVERY_LABEL_NOT_UNIQUE"
                )

            levels = [
                entry
                for entry in entries[0]
                if entry.get("depth") == 1
            ]

            if len(levels) != 1:

                raise ValueError(
                    "DISCOVERY_PARENT_MISMATCH"
                )

            raw[key] = levels[0]["text"]

        metrics = parse_metrics(raw)

        participants = {}

        for name, label in (
            ("retail", "حقیقی"),
            ("institutional", "حقوقی")
        ):

            entries = data["dom"].get(label, [])

            if len(entries) != 1:
                continue

            levels = [
                entry
                for entry in entries[0]
                if entry.get("depth") == 2
            ]

            if len(levels) == 1:

                participants[name] = (
                    parse_participant_row(
                        levels[0]["text"],
                        label
                    )
                )

        metrics["participants"] = participants

        store_sample(
            data["run_id"],
            data["generated_at"],
            metrics
        )

        print("DISCOVERY_RUN:", data["run_id"])

        print(
            json.dumps(
                metrics,
                ensure_ascii=False,
                indent=2
            )
        )


def status():

    with closing(database()) as conn:

        print(
            "DISCOVERY_SAMPLES:",
            conn.execute(
                """
                SELECT COUNT(*)
                FROM money_flow_discovery_samples
                """
            ).fetchone()[0]
        )

        print(
            "VERIFIED_MONEY_FLOW_RECORDS:",
            conn.execute(
                """
                SELECT COUNT(*)
                FROM money_flow_observations
                """
            ).fetchone()[0]
        )

        print(
            "DATABASE_INTEGRITY:",
            conn.execute(
                "PRAGMA integrity_check"
            ).fetchone()[0]
        )


if __name__ == "__main__":

    import_discovery()
    status()

