"""T8: one row of results for every carrier."""
import pandas as pd

from .cleaning import carrier_list

REPORT_COLUMNS = [
    "carrier_code", "carrier_name", "shipments", "delivered",
    "on_time_rate", "avg_transit_hours", "revenue_usd",
]


def carrier_report(clean, metrics, carriers, get_rate) -> pd.DataFrame:
    active = clean[clean["status"] != "cancelled"]
    active = active.merge(metrics, on="shipment_id", how="left")

    rows = []
    for carrier in sorted(carrier_list(carriers), key=lambda c: c["code"]):
        own = active[active["carrier_code"] == carrier["code"].strip().upper()]
        on_time = own["on_time"].dropna()
        hours = own["transit_hours"].dropna()
        revenue = sum(
            (
                float(s.cost) / get_rate(s.created_at.date(), s.currency)
                for s in own.itertuples()
            ),
            0.0,
        )
        rows.append({
            "carrier_code": carrier["code"],
            "carrier_name": carrier["name"],
            "shipments": len(own),
            "delivered": int(own["delivered_at"].notna().sum()),
            "on_time_rate": round(sum(on_time) / len(on_time), 4) if len(on_time) else None,
            "avg_transit_hours": round(sum(hours) / len(hours), 2) if len(hours) else None,
            "revenue_usd": round(revenue, 2),
        })

    return pd.DataFrame(rows, columns=REPORT_COLUMNS, dtype=object)
