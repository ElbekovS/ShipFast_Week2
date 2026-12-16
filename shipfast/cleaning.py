"""T4: one clean row per shipment, plus the rejected rows with a reason."""
import pandas as pd

from .parsing import (
    normalize_phone,
    parse_amount,
    parse_date,
    parse_datetime,
    parse_weight,
)

CLEAN_COLUMNS = [
    "shipment_id", "customer_phone", "carrier_code", "origin_city", "dest_city",
    "created_at", "promised_date", "weight_kg", "cost", "currency", "status",
    "updated_at",
]
REJECT_COLUMNS = ["row", "shipment_id", "reason"]
VALID_STATUSES = {"created", "in_transit", "delivered", "cancelled", "lost"}


def read_shipments(path) -> pd.DataFrame:
    """Every value as a string. If your stub already has this, keep the stub's one."""
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def carrier_list(carriers) -> list:
    """Accept the whole carriers.json object or just its "carriers" list."""
    return carriers["carriers"] if isinstance(carriers, dict) else carriers


def _city_lookup(cities: dict) -> dict:
    """{case-folded name or alias: canonical name}"""
    return {
        name.strip().casefold(): canonical
        for canonical, aliases in cities.items()
        for name in [canonical, *aliases]
    }


def _normalize_status(value: str) -> str:
    status = value.strip().lower().replace("-", "_").replace(" ", "_")
    return "cancelled" if status == "canceled" else status


def _validate(record, carrier_codes, city_names):
    """Return (clean_row, None) or (None, reason). The order of the checks matters."""
    try:
        created_at = parse_datetime(record["created_at"])
        promised_date = parse_date(record["promised_date"])
    except ValueError:
        return None, "BAD_DATE"
    if created_at is None:
        return None, "BAD_DATE"

    try:
        weight_kg = parse_weight(record["weight_kg"])
    except ValueError:
        return None, "BAD_WEIGHT"
    if weight_kg is None or weight_kg <= 0:
        return None, "BAD_WEIGHT"

    try:
        cost = parse_amount(record["cost"])
    except ValueError:
        return None, "BAD_COST"
    if cost is None or cost <= 0:
        return None, "BAD_COST"

    carrier_code = record["carrier_code"].strip().upper()
    if carrier_code not in carrier_codes:
        return None, "UNKNOWN_CARRIER"

    origin_city = city_names.get(record["origin_city"].strip().casefold())
    dest_city = city_names.get(record["dest_city"].strip().casefold())
    if origin_city is None or dest_city is None:
        return None, "UNKNOWN_CITY"

    status = _normalize_status(record["status"])
    if status not in VALID_STATUSES:
        return None, "BAD_STATUS"

    clean_row = {
        "shipment_id": record["shipment_id"],
        "customer_phone": normalize_phone(record["customer_phone"]),
        "carrier_code": carrier_code,
        "origin_city": origin_city,
        "dest_city": dest_city,
        "created_at": created_at,
        "promised_date": promised_date,
        "weight_kg": weight_kg,
        "cost": cost,
        "currency": record["currency"].strip().upper(),
        "status": status,
        "updated_at": parse_datetime(record["updated_at"]),
    }
    return clean_row, None


def clean_shipments(raw, carriers, cities):
    shipments = raw.copy()
    shipments["row"] = range(1, len(shipments) + 1) 
    shipments["shipment_id"] = shipments["shipment_id"].str.strip()
    no_id = shipments["shipment_id"] == ""
    rejects = [
        {"row": row, "shipment_id": "", "reason": "MISSING_ID"}
        for row in shipments.loc[no_id, "row"]
    ]
    versions = shipments[~no_id]
    latest = (
        versions.assign(version_time=versions["updated_at"].map(parse_datetime))
        .sort_values(["version_time", "row"])
        .drop_duplicates("shipment_id", keep="last")
    )
    carrier_codes = {c["code"].strip().upper() for c in carrier_list(carriers)}
    city_names = _city_lookup(cities)
    good_rows = []
    for record in latest.to_dict("records"):
        clean_row, reason = _validate(record, carrier_codes, city_names)
        if reason:
            rejects.append(
                {"row": record["row"], "shipment_id": record["shipment_id"], "reason": reason}
            )
        else:
            good_rows.append(clean_row)

    
    clean = pd.DataFrame(good_rows, columns=CLEAN_COLUMNS, dtype=object)
    clean["created_at"] = pd.to_datetime(clean["created_at"])
    clean["updated_at"] = pd.to_datetime(clean["updated_at"])
    clean["weight_kg"] = clean["weight_kg"].astype(float)

    return (
        clean.sort_values("shipment_id", ignore_index=True),
        pd.DataFrame(rejects, columns=REJECT_COLUMNS).sort_values("row", ignore_index=True),
    )
