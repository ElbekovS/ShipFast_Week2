"""T10: the whole pipeline.

python -m shipfast.main --data DATA_DIR --out OUT_DIR --api-url URL --api-key KEY [--dsn DSN]
"""
import argparse
import json
from collections import Counter
from pathlib import Path

import pandas as pd

from .api import ApiClient
from .cleaning import clean_shipments, read_shipments
from .events import delivery_metrics, read_events
from .load import load_shipments
from .report import carrier_report

DATE = "%Y-%m-%d"
DATETIME = "%Y-%m-%d %H:%M:%S"


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _as_text(column: pd.Series, spec: str) -> pd.Series:
    """Format a column for CSV; a missing value becomes an empty string."""
    return column.map(lambda value: "" if pd.isna(value) else format(value, spec))


def write_outputs(out_dir: Path, clean, rejects, metrics, report, summary):
    out_dir.mkdir(parents=True, exist_ok=True)

    clean.assign(
        created_at=_as_text(clean["created_at"], DATETIME),
        promised_date=_as_text(clean["promised_date"], DATE),
        weight_kg=_as_text(clean["weight_kg"], ".3f"),
        cost=_as_text(clean["cost"], ".2f"),
        updated_at=_as_text(clean["updated_at"], DATETIME),
    ).to_csv(out_dir / "clean_shipments.csv", index=False)

    rejects.to_csv(out_dir / "rejects.csv", index=False)

    metrics.assign(
        delivered_at=_as_text(metrics["delivered_at"], DATETIME),
        transit_hours=_as_text(metrics["transit_hours"], ".2f"),
        on_time=metrics["on_time"].map({True: "true", False: "false"}),
    ).to_csv(out_dir / "delivery_metrics.csv", index=False)

    report.assign(
        on_time_rate=_as_text(report["on_time_rate"], ".4f"),
        avg_transit_hours=_as_text(report["avg_transit_hours"], ".2f"),
        revenue_usd=_as_text(report["revenue_usd"], ".2f"),
    ).to_csv(out_dir / "carrier_report.csv", index=False)

    with open(out_dir / "summary.json", "w", encoding="utf-8") as file:
        json.dump(summary, file, indent=2)


def main(argv=None):
    parser = argparse.ArgumentParser(description="ShipFast pipeline")
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--api-key", required=True)
    parser.add_argument("--dsn", help="PostgreSQL connection string (optional)")
    args = parser.parse_args(argv)

    carriers = _read_json(args.data / "carriers.json")
    cities = _read_json(args.data / "cities.json")
    raw = read_shipments(args.data / "shipments.csv")
    clean, rejects = clean_shipments(raw, carriers, cities)

    events, event_stats = read_events(args.data / "events")
    metrics = delivery_metrics(clean, events)

    client = ApiClient(args.api_url, args.api_key)
    report = carrier_report(clean, metrics, carriers, client.get_rate)
    customers = client.get_all_customers()

    if args.dsn:
        load_shipments(clean, args.dsn)

    summary = {
        "rows_read": len(raw),
        "clean": len(clean),
        "rejected": len(rejects),
        "rejects_by_reason": dict(sorted(Counter(rejects["reason"]).items())),
        "events": event_stats,
        "customers": len(customers),
    }
    write_outputs(args.out, clean, rejects, metrics, report, summary)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
