"""Tests for the rules in DATASET.md and TASKS.md (T1-T8).

Run from the project folder:  python -m pytest -q
"""
from datetime import date, datetime
from decimal import Decimal

import pandas as pd
import pytest
import requests

from shipfast.api import ApiClient, ApiError
from shipfast.cleaning import clean_shipments
from shipfast.events import delivery_metrics, read_events
from shipfast.parsing import (
    normalize_phone,
    parse_amount,
    parse_date,
    parse_datetime,
    parse_weight,
)
from shipfast.report import carrier_report

CARRIERS = {"carriers": [{"code": "SWF", "name": "Swift"}, {"code": "ORZ", "name": "Orzu"}]}
CITIES = {"Tashkent": ["toshkent", "ташкент"], "Bukhara": ["buxoro"]}


# T1-T3 ------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    ("125 000", "125000.00"), ("125\u00a0000", "125000.00"),
    ("1,250.50", "1250.50"), ("1.250,50", "1250.50"), ("$12.50", "12.50"),
    ("98 000 so'm", "98000.00"), ("12,5", "12.50"), ("125,000", "125000.00"),
    ("1.250.000", "1250000.00"), ("-12,50 UZS", "-12.50"), (7, "7.00"),
])
def test_amount(text, expected):
    assert str(parse_amount(text)) == expected


@pytest.mark.parametrize("text", [None, "", "  ", "-", "n/a", "NA", "null", "None"])
def test_amount_empty(text):
    assert parse_amount(text) is None


@pytest.mark.parametrize("bad", [
    "abc", "12.345,678", "1,2345", "1,25,000", "1250,000", "1.2,3.4", "12.", ".5",
    "UZS", "+5", 1.5, Decimal("1.234"), Decimal("NaN"),
])
def test_amount_bad(bad):
    with pytest.raises(ValueError):
        parse_amount(bad)


@pytest.mark.parametrize("text", [
    "2026-11-03 14:05", "2026-11-03T14:05:00", "03.11.2026 14:05", "11/03/2026 14:05",
    " 2026-11-03T09:05:00Z ", "2026-11-03T12:05:00+03:00", "2026-11-03T14:05:00+05:00",
    "1793696700",
])
def test_datetime(text):
    assert parse_datetime(text) == datetime(2026, 11, 3, 14, 5)


@pytest.mark.parametrize("bad", [
    "31.11.2026 10:00", "2026-11-03", "3.11.2026 14:05", "12345678", "yesterday",
    "2026-11-03 25:00",
])
def test_datetime_bad(bad):
    with pytest.raises(ValueError):
        parse_datetime(bad)


def test_date():
    for text in ("2026-11-03", "03.11.2026", "11/03/2026"):
        assert parse_date(text) == date(2026, 11, 3)
    assert parse_date("") is None
    with pytest.raises(ValueError):
        parse_date("31.11.2026")


@pytest.mark.parametrize("text, expected", [
    ("1.5", 1.5), ("1,5", 1.5), ("2.25 kg", 2.25), ("1500g", 1.5), ("0.7KG", 0.7),
])
def test_weight(text, expected):
    assert parse_weight(text) == expected


def test_weight_empty_and_bad():
    assert parse_weight(" ") is None
    for bad in ("-1", "kg", "1.5 lb", "1,2,3"):
        with pytest.raises(ValueError):
            parse_weight(bad)


@pytest.mark.parametrize("text, expected", [
    ("+998 90 123 45 67", "+998901234567"), ("90-123-45-67", "+998901234567"),
    ("8 90 123-45-67", "+998901234567"), ("n/a", None), ("12345", None),
])
def test_phone(text, expected):
    assert normalize_phone(text) == expected


# T4 ---------------------------------------------------------------------------

def shipment(**changes):
    row = {
        "shipment_id": "SF-1", "customer_phone": "n/a", "carrier_code": " swf ",
        "origin_city": "ТАШКЕНТ", "dest_city": "  Bukhara ",
        "created_at": "2026-11-01 10:00", "promised_date": "2026-11-03",
        "weight_kg": "1500g", "cost": "125 000", "currency": " uzs",
        "status": "IN-TRANSIT", "updated_at": "2026-11-01 11:00:00",
    }
    row.update(changes)
    return row


def test_clean_values_and_types():
    clean, rejects = clean_shipments(pd.DataFrame([shipment()]), CARRIERS, CITIES)
    row = clean.iloc[0]
    assert rejects.empty
    assert row.customer_phone is None
    assert (row.carrier_code, row.origin_city, row.dest_city) == ("SWF", "Tashkent", "Bukhara")
    assert (row.currency, row.status) == ("UZS", "in_transit")
    assert (row.weight_kg, row.cost) == (1.5, Decimal("125000.00"))


def test_latest_version_and_reject_order():
    raw = pd.DataFrame([
        shipment(shipment_id="  "),                               # 1: no id
        shipment(shipment_id="A", updated_at="2026-11-02 00:00:00", cost="1"),
        shipment(shipment_id="A", updated_at="2026-11-02 00:00:00", cost="2"),
        shipment(shipment_id="A", updated_at="2026-11-01 00:00:00", cost="3"),
        shipment(shipment_id="B"),
        shipment(shipment_id="B", updated_at="2026-11-05 00:00:00",  # 6
                 weight_kg="0", cost="x"),
        shipment(shipment_id="C", created_at="", carrier_code="?"),  # 7
        shipment(shipment_id="D", carrier_code="?", origin_city="?"),
        shipment(shipment_id="E", dest_city="Paris", status="?"),
        shipment(shipment_id="F", status="?"),
    ])
    clean, rejects = clean_shipments(raw, CARRIERS, CITIES)
    assert clean["shipment_id"].tolist() == ["A"]
    assert clean["cost"].tolist() == [Decimal("2.00")]
    assert rejects.values.tolist() == [
        [1, "", "MISSING_ID"], [6, "B", "BAD_WEIGHT"], [7, "C", "BAD_DATE"],
        [8, "D", "UNKNOWN_CARRIER"], [9, "E", "UNKNOWN_CITY"], [10, "F", "BAD_STATUS"],
    ]


# T5-T6 ------------------------------------------------------------------------

def event(event_id, ts, shipment_id="SF-1", kind="delivered"):
    return (f'{{"event_id": "{event_id}", "shipment_id": "{shipment_id}", '
            f'"type": "{kind}", "ts": "{ts}"}}')


def test_read_events(tmp_path):
    (tmp_path / "2.jsonl").write_text(event("E1", "2026-11-09T00:00:00Z") + "\n")
    (tmp_path / "1.jsonl").write_text("\n".join([
        event("E1", "2026-11-02T10:00:00+03:00"), "", '{"event_id": "E2", "shi', "[1]",
        '{"event_id": "E3"}', event("E4", "bad"), event("E5", ""),
    ]))
    (tmp_path / "notes.txt").write_text("ignore me")
    events, stats = read_events(tmp_path)
    assert stats == {"files": 2, "lines": 7, "bad_lines": 5, "duplicates": 1, "events": 1}
    assert events["ts"].tolist() == [datetime(2026, 11, 2, 12, 0)]


def test_empty_events_folder(tmp_path):
    events, stats = read_events(tmp_path)
    clean, _ = clean_shipments(pd.DataFrame([shipment()]), CARRIERS, CITIES)
    assert stats["events"] == 0
    assert delivery_metrics(clean, events)["delivered_at"].tolist() == [None]


def test_metrics_and_report(tmp_path):
    raw = pd.DataFrame([
        shipment(shipment_id="A", cost="12 500", currency="UZS"),
        shipment(shipment_id="B", cost="10", currency="USD", promised_date=""),
        shipment(shipment_id="C", status="Canceled"),
        shipment(shipment_id="D", cost="5", currency="USD"),
    ])
    (tmp_path / "1.jsonl").write_text("\n".join([
        event("E0", "2026-10-31T09:00:00+05:00", "A"),  # broken clock: before creation
        event("E1", "2026-11-04T10:00:00+05:00", "A"),
        event("E2", "2026-11-03T22:00:00+05:00", "A"),  # the earliest valid one
        event("E3", "2026-11-02T10:00:00+05:00", "B"),
        event("E4", "2026-11-02T10:00:00+05:00", "C"),
    ]))
    clean, _ = clean_shipments(raw, CARRIERS, CITIES)
    metrics = delivery_metrics(clean, read_events(tmp_path)[0])

    a, b, c, d = metrics.to_dict("records")
    assert (a["transit_hours"], a["on_time"]) == (60.0, True)
    assert (b["transit_hours"], b["on_time"]) == (24.0, None)
    assert c["delivered_at"] is None and c["transit_hours"] is None
    assert d["delivered_at"] is None and d["on_time"] is None

    report = carrier_report(clean, metrics, CARRIERS, lambda day, cur: 1.0 if cur == "USD" else 12500.0)
    orz, swf = report.to_dict("records")
    assert (orz["shipments"], orz["on_time_rate"], orz["revenue_usd"]) == (0, None, 0.0)
    assert (swf["shipments"], swf["delivered"], swf["on_time_rate"]) == (3, 2, 1.0)
    assert (swf["avg_transit_hours"], swf["revenue_usd"]) == (42.0, 16.0)


# T7 ---------------------------------------------------------------------------

class FakeResponse:
    def __init__(self, status, body=None, headers=None):
        self.status_code, self.body, self.headers = status, body, headers or {}

    def json(self):
        return self.body


def make_client(*answers, **options):
    """A client whose requests return the given answers, one after another."""
    client = ApiClient("http://api", "key", sleep=lambda s: waits.append(s), **options)
    waits, calls, queue = [], [], list(answers)

    def get(url, params=None, headers=None, timeout=None):
        calls.append(params)
        answer = queue.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    client.session.get = get
    return client, calls, waits


def test_retries_and_retry_after():
    client, calls, waits = make_client(
        FakeResponse(503), requests.Timeout(), FakeResponse(429, headers={"Retry-After": "7"}),
        requests.ConnectionError(), FakeResponse(200, {"ok": True}),
    )
    assert client.get_json("/x") == {"ok": True}
    assert waits == [0.5, 1.0, 7.0, 4.0]


@pytest.mark.parametrize("last, status", [(FakeResponse(500), 500), (requests.Timeout(), None)])
def test_gives_up(last, status):
    client, calls, waits = make_client(FakeResponse(500), last, max_retries=1)
    with pytest.raises(ApiError) as error:
        client.get_json("/x")
    assert error.value.status == status
    assert (len(calls), waits) == (2, [0.5])


def test_no_retry_on_401():
    client, calls, waits = make_client(FakeResponse(401))
    with pytest.raises(ApiError) as error:
        client.get_json("/x")
    assert (error.value.status, len(calls), waits) == (401, 1, [])


def test_rates_fallback_and_cache():
    client, calls, _ = make_client(FakeResponse(404), FakeResponse(200, {"rates": {"UZS": 100}}))
    sunday = date(2026, 11, 8)
    assert client.get_rate(sunday, "USD") == 1.0 and calls == []
    assert client.get_rate(sunday, "UZS") == 100.0
    assert client.get_rate(sunday, "UZS") == 100.0
    assert [c["date"] for c in calls] == ["2026-11-08", "2026-11-07"]


def test_rates_none_within_a_week():
    client, calls, _ = make_client(*[FakeResponse(404)] * 8)
    with pytest.raises(ApiError):
        client.get_rates(date(2026, 11, 8))
    assert len(calls) == 8


def test_customer_pages():
    client, calls, _ = make_client(
        FakeResponse(200, {"items": [1, 2], "next_page": 2}),
        FakeResponse(200, {"items": [3], "next_page": None}),
    )
    assert client.get_all_customers() == [1, 2, 3]
