import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.session.manager import SessionManager
from tests.helpers import CUSTOMER, RULESET, ev, start, transfer

C2 = dict(CUSTOMER, id="C-2")
ACCOUNTS = [{"account_id": "A-1", "customer_id": "C-1", "balance": 100000},
            {"account_id": "A-2", "customer_id": "C-2", "balance": 5000}]


def ruleset(*texts, default=("APPROVE", "NONE")):
    return {"version": "t", "default": {"decision": default[0], "reason": default[1]},
            "rules": [{"id": f"R{i}", "priority": i, "enabled": True, "text": t} for i, t in enumerate(texts, 1)]}


HOLD_OVER_10K = "If the amount is at least 10000, hold it for the analysts as mule activity and keep checking the rest."
DECLINE_FREEZE_50K = "If the amount is at least 50000, decline it as an account takeover, freeze the account, and don't check any further rules."
DECLINE_FRAUD_PAYEE = "If the payee has been confirmed as a fraudster, decline it as mule activity and don't check any further rules."


@pytest.fixture
def c():
    main.manager = SessionManager()
    return TestClient(main.app)


class Night:
    def __init__(self, client, rules=None, capacity=5, accounts=None):
        self.c = client
        self.seq = 1
        r = client.post("/decide", json=start(accounts=accounts or ACCOUNTS, rules=rules or RULESET, capacity=capacity))
        assert r.status_code == 200

    def send(self, event):
        self.seq += 1
        event["seq"] = self.seq
        r = self.c.post("/decide", json=event)
        assert r.status_code == 200, r.text
        return r.json()

    def tr(self, minute, amount, **kw):
        return self.send(transfer(0, minute, amount=amount, **kw))

    def verdict(self, minute, ref, v):
        return self.send(ev("ANALYST_VERDICT", 0, minute, ref_seq=ref, verdict=v))

    def credit(self, minute, amount, account="A-1", customer=None):
        return self.send(ev("SALARY_CREDIT", 0, minute, customer=customer, account_id=account, amount=amount, source="ACME"))


def test_approve_hold_decline_balances(c):
    n = Night(c, rules=ruleset(DECLINE_FREEZE_50K, HOLD_OVER_10K))
    r = n.tr(1, 20000 - 15000)
    assert (r["decision"], r["balance_after"]) == ("APPROVE", 95000)
    r = n.tr(2, 15000)
    assert (r["decision"], r["balance_after"], r["reason_codes"]) == ("HOLD", 80000, ["MULE_ACTIVITY"])
    hold_seq = n.seq
    r = n.verdict(3, hold_seq, "LEGIT")
    assert r == {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
    r = n.tr(4, 60000)
    assert r["decision"] == "DECLINE" and r["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
    assert r["balance_after"] == 80000 and r["matched_rules"] == ["R1"]


def test_fraud_verdict_releases_and_repeat_is_noop(c):
    n = Night(c, rules=ruleset(HOLD_OVER_10K))
    n.tr(1, 30000)
    ref = n.seq
    n.verdict(2, ref, "FRAUD")
    n.verdict(3, ref, "FRAUD")
    n.verdict(4, ref, "LEGIT")
    assert n.tr(5, 100)["balance_after"] == 100000 - 100


def test_verdict_on_non_hold_has_no_money_effect(c):
    n = Night(c)
    n.tr(1, 1000)
    n.verdict(2, n.seq, "FRAUD")
    n.verdict(3, 99, "LEGIT")
    assert n.tr(4, 1000)["balance_after"] == 98000


def test_insufficient_funds_counts_holds(c):
    n = Night(c, rules=ruleset(HOLD_OVER_10K), accounts=[{"account_id": "A-1", "customer_id": "C-1", "balance": 25000}])
    assert n.tr(1, 20000)["decision"] == "HOLD"
    r = n.tr(2, 6000)
    assert r == {"decision": "DECLINE", "reason_codes": ["INSUFFICIENT_FUNDS"], "matched_rules": [], "actions": [],
                 "balance_after": 5000, "facts": {}, "explanation": r["explanation"]}
    assert n.tr(3, 5000)["decision"] == "APPROVE"


def test_frozen_account(c):
    n = Night(c, rules=ruleset(DECLINE_FREEZE_50K))
    assert n.tr(1, 50000)["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
    r = n.tr(2, 10)
    assert (r["decision"], r["reason_codes"], r["matched_rules"], r["actions"]) == ("DECLINE", ["ACCOUNT_FROZEN"], [], [])
    r = n.credit(3, 500)
    assert (r["decision"], r["reason_codes"], r["balance_after"]) == ("APPROVE", ["NONE"], 100500)
    card = ev("CARD_TXN", 0, 4, account_id="A-1", amount=5, card_id="K", merchant={"id": "M", "category": "X", "country": "BD"}, entry_mode="POS")
    assert n.send(card)["reason_codes"] == ["ACCOUNT_FROZEN"]


def test_freeze_needs_final_decline(c):
    n = Night(c, rules=ruleset("If the amount is at least 10, decline it as mule activity, freeze the account, and keep checking the rest."))
    r = n.tr(1, 100)
    assert r["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]


def test_internal_transfer(c):
    n = Night(c, rules=ruleset(HOLD_OVER_10K))
    r = n.tr(1, 2000, rail="INTERNAL", cp="A-2")
    assert r["decision"] == "APPROVE" and r["balance_after"] == 98000
    assert n.credit(2, 1, account="A-2", customer=C2)["balance_after"] == 7001
    n.tr(3, 10000, rail="INTERNAL", cp="A-2")
    held = n.seq
    assert n.credit(4, 1, account="A-2", customer=C2)["balance_after"] == 7002
    n.verdict(5, held, "LEGIT")
    assert n.credit(6, 1, account="A-2", customer=C2)["balance_after"] == 17003
    n.tr(7, 10000, rail="INTERNAL", cp="A-2")
    held2 = n.seq
    n.verdict(8, held2, "FRAUD")
    assert n.credit(9, 1, account="A-2", customer=C2)["balance_after"] == 17004
    assert n.tr(10, 1)["balance_after"] == 100000 - 2000 - 10000 - 1


def test_internal_credit_into_frozen_receiver(c):
    n = Night(c, rules=ruleset("If the customer's segment is \"GENERAL\", decline it as mule activity, freeze the account, and don't check any further rules."))
    gen = dict(C2, segment="GENERAL")
    r = n.send(transfer(0, 1, amount=100, account="A-2", customer=gen))
    assert r["actions"] == [{"type": "FREEZE", "account_id": "A-2"}]
    n.tr(2, 1000, rail="INTERNAL", cp="A-2")
    assert n.credit(3, 1, account="A-2", customer=gen)["balance_after"] == 6001


def test_confirmed_fraud_payee(c):
    n = Night(c, rules=ruleset(DECLINE_FRAUD_PAYEE))
    r = n.tr(1, 100, cp="X-BAD")
    assert r["decision"] == "APPROVE" and r["facts"] == {"counterparty.confirmed_fraud": False}
    n.verdict(2, n.seq, "FRAUD")
    r = n.tr(3, 100, cp="X-BAD")
    assert r["decision"] == "DECLINE" and r["facts"] == {"counterparty.confirmed_fraud": True}
    assert n.tr(4, 100, cp="X-OK")["decision"] == "APPROVE"


def test_fraud_verdict_on_declined_transfer_marks_payee(c):
    n = Night(c, rules=ruleset(DECLINE_FRAUD_PAYEE), accounts=[{"account_id": "A-1", "customer_id": "C-1", "balance": 50}])
    r = n.tr(1, 1000, cp="X-BAD")
    assert r["reason_codes"] == ["INSUFFICIENT_FUNDS"]
    n.verdict(2, n.seq, "FRAUD")
    assert n.tr(3, 10, cp="X-BAD")["decision"] == "DECLINE"


def test_hold_capacity(c):
    n = Night(c, rules=ruleset(HOLD_OVER_10K), capacity=2)
    first = n.tr(1, 10000)
    n.tr(2, 10000)
    r = n.tr(3, 10000)
    assert (r["decision"], r["reason_codes"], r["matched_rules"]) == ("APPROVE", ["HOLD_CAPACITY_EXCEEDED"], ["R1"])
    assert r["balance_after"] == 70000
    n.verdict(4, n.seq - 2, "FRAUD")
    assert n.tr(5, 10000)["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert n.tr(60, 10000)["decision"] == "HOLD"          # 23:00 is a new hour
    assert first["decision"] == "HOLD"


def test_default_hold_uses_capacity(c):
    n = Night(c, rules=ruleset(default=("HOLD", "NONE")), capacity=1)
    assert n.tr(1, 10)["decision"] == "HOLD"
    assert n.tr(2, 10)["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]


def test_duplicate_money_event_not_applied_twice(c):
    n = Night(c)
    e = transfer(2, 1, amount=1000)
    r1 = c.post("/decide", json=e).json()
    r2 = c.post("/decide", json=e).json()
    assert r1 == r2 and r1["balance_after"] == 99000
    assert c.post("/decide", json=transfer(3, 2, amount=1)).json()["balance_after"] == 98999


def test_duplicate_after_rules_change_returns_original(c):
    n = Night(c)
    e = transfer(2, 1, amount=20000)
    r1 = c.post("/decide", json=e).json()
    c.post("/decide", json=ev("RULES_UPDATE", 3, 2, rules=ruleset(HOLD_OVER_10K)))
    assert c.post("/decide", json=e).json() == r1


async def test_concurrent_withdrawals_never_overspend():
    main.manager = SessionManager()
    accounts = [{"account_id": "A-1", "customer_id": "C-1", "balance": 10000}]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t") as client:
        await client.post("/decide", json=start(accounts=accounts))
        events = [transfer(s, s, amount=8000) for s in range(2, 32)]
        rs = await asyncio.gather(*(client.post("/decide", json=e) for e in reversed(events)))
    bodies = [r.json() for r in rs]
    approved = [b for b in bodies if b["decision"] == "APPROVE"]
    assert len(approved) == 1
    assert all(b["balance_after"] in (2000,) for b in bodies)
