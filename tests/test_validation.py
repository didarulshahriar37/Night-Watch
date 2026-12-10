import copy

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.session.manager import SessionManager
from tests.helpers import ev, start, transfer


@pytest.fixture
def client():
    main.manager = SessionManager()
    return TestClient(main.app)


def post(client, body):
    return client.post("/decide", json=body)


def err(r):
    return r.status_code, r.json().get("error")


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


@pytest.mark.parametrize("raw", [b"{not json", b"[1,2]", b'"str"', b"null", b"", b'{"a": NaN}'])
def test_malformed_json(client, raw):
    r = client.post("/decide", content=raw, headers={"content-type": "application/json"})
    assert err(r) == (400, "MALFORMED_JSON")


def test_session_start_ack(client):
    r = post(client, start())
    assert r.status_code == 200
    assert r.json() == {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


@pytest.mark.parametrize("field", ["session_id", "seq", "type", "ts", "received_at"])
def test_missing_envelope(client, field):
    post(client, start())
    e = ev("SIM_SWAP", 2, 5)
    del e[field]
    assert err(post(client, e)) == (400, "MISSING_FIELD")
    e = ev("SIM_SWAP", 2, 5)
    e[field] = None
    assert err(post(client, e)) == (400, "MISSING_FIELD")


def test_unknown_type(client):
    post(client, start())
    assert err(post(client, ev("WIRE_FRAUD", 2, 5))) == (400, "UNKNOWN_TYPE")
    assert err(post(client, ev("transfer", 2, 5))) == (400, "UNKNOWN_TYPE")


@pytest.mark.parametrize("mutate", [
    lambda e: e.update(amount=0),
    lambda e: e.update(amount=-5),
    lambda e: e.update(amount=10.5),
    lambda e: e.update(amount=1000.0),
    lambda e: e.update(amount="1000"),
    lambda e: e.update(amount=True),
    lambda e: e.update(rail="SWIFT"),
    lambda e: e.update(rail="npsb"),
    lambda e: e.update(ts="2026-12-10 22:05:00"),
    lambda e: e.update(ts="2026-13-10T22:05:00+06:00"),
    lambda e: e.update(ts="yesterday"),
    lambda e: e.update(ts=1700000000),
    lambda e: e.update(received_at="2026-12-10T22:05+06:00"),
    lambda e: e.update(seq="2"),
    lambda e: e.update(seq=0),
    lambda e: e.update(seq=2.0),
    lambda e: e.update(session_id=5),
    lambda e: e.update(memo=5),
    lambda e: e["customer"].update(segment="VIP"),
    lambda e: e["customer"].update(age_band="60-70"),
    lambda e: e["customer"].update(avg_monthly_out="x"),
    lambda e: e["counterparty"].update(first_seen="last week"),
    lambda e: e["counterparty"].update(first_seen="2026-02-30"),
    lambda e: e.update(counterparty="X-1"),
    lambda e: e.update(customer="C-1"),
])
def test_invalid_transfer_fields(client, mutate):
    post(client, start())
    e = transfer(2, 5)
    mutate(e)
    assert err(post(client, e)) == (400, "INVALID_FIELD")


@pytest.mark.parametrize("path", [
    ("amount",), ("rail",), ("device_id",), ("geo",), ("counterparty",), ("customer",), ("account_id",),
    ("customer", "id"), ("customer", "home_geo"), ("counterparty", "first_seen"), ("counterparty", "bank"),
])
def test_missing_transfer_fields(client, path):
    post(client, start())
    e = transfer(2, 5)
    target = e
    for p in path[:-1]:
        target = target[p]
    del target[path[-1]]
    assert err(post(client, e)) == (400, "MISSING_FIELD")


def test_null_required_is_missing(client):
    post(client, start())
    e = transfer(2, 5)
    e["amount"] = None
    assert err(post(client, e)) == (400, "MISSING_FIELD")


def test_optional_and_nullable(client):
    post(client, start())
    e = transfer(2, 5, memo=None)
    assert post(client, e).status_code == 200
    e = transfer(3, 6, first_seen="2026-01-05")
    assert post(client, e).status_code == 200
    e = transfer(4, 7)
    e.pop("memo", None)
    assert post(client, e).status_code == 200


def test_extra_fields_ignored(client):
    s = start()
    s["extra"] = {"x": 1}
    assert post(client, s).status_code == 200
    e = transfer(2, 5, foo="bar")
    e["customer"]["vip"] = True
    e["counterparty"]["iban"] = "x"
    assert post(client, e).status_code == 200


def test_unknown_session(client):
    assert err(post(client, transfer(2, 5))) == (400, "UNKNOWN_SESSION")
    post(client, start())
    assert err(post(client, ev("SIM_SWAP", 2, 5, session="S-404"))) == (400, "UNKNOWN_SESSION")


def test_unknown_account(client):
    post(client, start())
    assert err(post(client, transfer(2, 5, account="A-999"))) == (400, "UNKNOWN_ACCOUNT")
    assert err(post(client, transfer(2, 5, rail="INTERNAL", cp="A-999"))) == (400, "UNKNOWN_ACCOUNT")
    # External payee need not exist
    assert post(client, transfer(2, 5, cp="X-999")).status_code == 200


@pytest.mark.parametrize("type_,fields", [
    ("LOGIN", {"device_id": "D-1", "geo": "Dhaka", "success": "no"}),
    ("CARD_TXN", {"account_id": "A-1", "amount": 50, "card_id": "K-1",
                  "merchant": {"id": "M-1", "category": "GROCERY", "country": "BD"}, "entry_mode": "CHIP"}),
    ("MFS_CASHOUT", {"account_id": "A-1", "amount": 50, "agent_id": 7, "geo": "Dhaka"}),
    ("BILL_PAY", {"account_id": "A-1", "amount": -1, "biller_category": "GAS"}),
    ("SALARY_CREDIT", {"account_id": "A-1", "amount": 1.5, "source": "ACME"}),
    ("REMITTANCE_IN", {"account_id": "A-1", "amount": 100, "source_country": None}),
    ("BENEFICIARY_ADD", {"beneficiary": {"account_id": "X-2", "bank": "B", "name": 3}}),
    ("DEVICE_CHANGE", {"old_device_id": "D-1", "new_device_id": ["D-2"]}),
    ("PASSWORD_RESET", {"device_id": "D-1", "method": 1}),
])
def test_invalid_other_types(client, type_, fields):
    post(client, start())
    r = post(client, ev(type_, 2, 5, **fields))
    assert r.status_code == 400 and r.json()["error"] in ("INVALID_FIELD", "MISSING_FIELD")


def test_analyst_verdict_validation(client):
    post(client, start())
    assert err(post(client, ev("ANALYST_VERDICT", 2, 5, ref_seq=1, verdict="MAYBE"))) == (400, "INVALID_FIELD")
    assert err(post(client, ev("ANALYST_VERDICT", 2, 5, verdict="FRAUD"))) == (400, "MISSING_FIELD")
    assert post(client, ev("ANALYST_VERDICT", 2, 5, ref_seq=1, verdict="FRAUD")).status_code == 200


def test_session_start_config_validation(client):
    s = start()
    del s["config"]["accounts"]
    assert err(post(client, s)) == (400, "MISSING_FIELD")
    s = start()
    s["config"]["hold_capacity_per_hour"] = "5"
    assert err(post(client, s)) == (400, "INVALID_FIELD")
    s = start()
    s["config"]["accounts"][0]["balance"] = "x"
    assert err(post(client, s)) == (400, "INVALID_FIELD")


def test_invalid_event_changes_nothing(client):
    s = start()
    s["config"]["night_start"] = "bad"
    assert err(post(client, s)) == (400, "INVALID_FIELD")
    # Session was not created by the invalid start
    assert err(post(client, ev("SIM_SWAP", 2, 5))) == (400, "UNKNOWN_SESSION")
