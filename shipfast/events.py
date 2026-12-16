"""T5 and T6: read the tracking events and work out the delivery metrics."""
import json
from pathlib import Path

import pandas as pd

from .parsing import parse_datetime

EVENT_COLUMNS = ["event_id", "shipment_id", "type", "ts"]
METRIC_COLUMNS = ["shipment_id", "delivered_at", "transit_hours", "on_time"]


def _parse_event(line: str):
    """The event as a dict, or None if this is a bad line (DATASET.md, section 3)."""
    try:
        data = json.loads(line)
        if not isinstance(data, dict):
            return None
        event = {}
        for field in EVENT_COLUMNS:
            value = data.get(field)
            if value is None or str(value).strip() == "":
                return None
            event[field] = str(value)
        event["ts"] = parse_datetime(data["ts"])
    except ValueError: 
        return None
    return event


def read_events(folder):
    events = {}  
    stats = {"files": 0, "lines": 0, "bad_lines": 0, "duplicates": 0, "events": 0}

    for path in sorted(Path(folder).glob("*.jsonl"), key=lambda p: p.name):
        stats["files"] += 1
        with open(path, encoding="utf-8-sig", errors="replace") as file:
            for line in file:
                if not line.strip():
                    continue
                stats["lines"] += 1
                event = _parse_event(line)
                if event is None:
                    stats["bad_lines"] += 1
                elif event["event_id"] in events:
                    stats["duplicates"] += 1
                else:
                    events[event["event_id"]] = event

    stats["events"] = len(events)
    table = pd.DataFrame(list(events.values()), columns=EVENT_COLUMNS)
    table["ts"] = pd.to_datetime(table["ts"])
    return table.sort_values(["ts", "event_id"], ignore_index=True), stats


def delivery_metrics(clean, events) -> pd.DataFrame:
    delivered = events.loc[events["type"] == "delivered", ["shipment_id", "ts"]]
    delivered = delivered.merge(clean[["shipment_id", "created_at"]], on="shipment_id")
    delivered = delivered[delivered["ts"] >= delivered["created_at"]]
    first_delivery = delivered.groupby("shipment_id")["ts"].min().to_dict()

    rows = []
    for shipment in clean.sort_values("shipment_id").itertuples():
        delivered_at = None
        if shipment.status != "cancelled":
            delivered_at = first_delivery.get(shipment.shipment_id)
        transit_hours = on_time = None
        if delivered_at is not None:
            seconds = (delivered_at - shipment.created_at).total_seconds()
            transit_hours = round(seconds / 3600, 2)
            if pd.notna(shipment.promised_date):
                on_time = delivered_at.date() <= shipment.promised_date
        rows.append((shipment.shipment_id, delivered_at, transit_hours, on_time))
    return pd.DataFrame(rows, columns=METRIC_COLUMNS, dtype=object)
