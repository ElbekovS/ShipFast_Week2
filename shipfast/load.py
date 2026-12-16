"""T9: load the clean shipments into PostgreSQL without creating duplicates."""
import re

import psycopg

from .cleaning import CLEAN_COLUMNS

DDL = """
CREATE SCHEMA IF NOT EXISTS shipfast;
CREATE TABLE IF NOT EXISTS shipfast.shipments (
    shipment_id    text PRIMARY KEY,
    customer_phone text,
    carrier_code   text NOT NULL,
    origin_city    text NOT NULL,
    dest_city      text NOT NULL,
    created_at     timestamp NOT NULL,
    promised_date  date,
    weight_kg      numeric(10,3) NOT NULL,
    cost           numeric(14,2) NOT NULL,
    currency       char(3) NOT NULL,
    status         text NOT NULL,
    updated_at     timestamp NOT NULL
);
"""


def load_shipments(clean, dsn):
    table = re.search(r"CREATE TABLE IF NOT EXISTS\s+([\w.\"]+)", DDL, re.IGNORECASE).group(1)
    columns = ", ".join(CLEAN_COLUMNS)
    placeholders = ", ".join(["%s"] * len(CLEAN_COLUMNS))
    updates = ", ".join(f"{c} = EXCLUDED.{c}" for c in CLEAN_COLUMNS if c != "shipment_id")
    query = (
        f"INSERT INTO {table} AS stored ({columns}) VALUES ({placeholders}) "
        f"ON CONFLICT (shipment_id) DO UPDATE SET {updates} "
        "WHERE EXCLUDED.updated_at > stored.updated_at"
    )

    values = clean[CLEAN_COLUMNS].astype(object)
    values = values.where(values.notna(), None)
    rows = list(values.itertuples(index=False, name=None))

    with psycopg.connect(dsn) as connection:
        with connection.cursor() as cursor:
            cursor.execute(DDL)
            cursor.executemany(query, rows)
