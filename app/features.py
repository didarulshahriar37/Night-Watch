"""Computes the facts a rule reads: event fields, built-in facts and history features."""
from datetime import datetime

from app.catalog import BUILTINS, FEATURES, OUT, TRANSFER, Feature
from app.timeutil import parse_date, parse_ts, to_dhaka

MISSING = None


def event_path(event: dict, path: str):
    cur = event
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return MISSING
        cur = cur[part]
    return cur


def _key_value(event: dict, key: str):
    if key == "account":
        return event.get("account_id")
    if key == "customer":
        return (event.get("customer") or {}).get("id")
    if key == "card":
        return event.get("card_id")
    if key == "device":
        return event.get("device_id")
    if key == "payee":
        return (event.get("counterparty") or {}).get("account_id")
    return None


def _passes(event: dict, filt: str | None) -> bool:
    if filt is None:
        return True
    if filt == "fail":
        return event.get("success") is False
    if filt == "success":
        return event.get("success") is True
    amount = event.get("amount")
    if filt == "big":
        return isinstance(amount, int) and amount >= 10000
    if filt == "small":
        return isinstance(amount, int) and amount <= 100
    if filt == "newpayee":
        return (event.get("counterparty") or {}).get("first_seen") is None
    return False


def _typed(v):
    return (type(v).__name__, v)


def _minutes(later: datetime, earlier: datetime) -> int:
    return int((later - earlier).total_seconds() // 60)


class FactContext:
    """Facts for one event, given the session history before it."""

    def __init__(self, event: dict, ts: datetime, history: list, history_ts: list,
                 available_balance: int | None, fraud_payees: set):
        self.event = event
        self.ts = ts
        self.history = history
        self.history_ts = history_ts
        self.available_balance = available_balance
        self.fraud_payees = fraud_payees
        self._cache = {}

    def get(self, fact: str):
        if fact not in self._cache:
            self._cache[fact] = self._compute(fact)
        return self._cache[fact]

    def _compute(self, fact: str):
        if fact.startswith("event."):
            return event_path(self.event, fact[len("event."):])
        if fact in FEATURES:
            return self._feature(FEATURES[fact])
        if fact in BUILTINS:
            return self._builtin(fact)
        return MISSING

    # ---------- built-ins ----------
    def _builtin(self, fact: str):
        e = self.event
        t = e["type"]
        money_out = t in OUT
        if fact == "account.balance":
            return self.available_balance if money_out else MISSING
        if fact == "txn.hour":
            return to_dhaka(self.ts).hour if money_out else MISSING
        if fact == "txn.geo_is_home":
            if not money_out or e.get("geo") is None:
                return MISSING
            return e["geo"] == (e.get("customer") or {}).get("home_geo")
        if fact == "txn.amount_pct_of_monthly_avg":
            if not money_out:
                return MISSING
            avg = (e.get("customer") or {}).get("avg_monthly_out") or 0
            return e["amount"] * 100 // max(1, avg)

        if t != TRANSFER:
            return MISSING
        cp = e.get("counterparty") or {}
        if fact == "counterparty.is_new":
            return cp.get("first_seen") is None
        if fact == "counterparty.first_seen_days":
            d = parse_date(cp.get("first_seen"))
            if d is None:
                return MISSING
            return (to_dhaka(self.ts).date() - d).days
        if fact == "counterparty.confirmed_fraud":
            return cp.get("account_id") in self.fraud_payees
        if fact == "counterparty.mins_since_beneficiary_add":
            cust = (e.get("customer") or {}).get("id")
            payee = cp.get("account_id")
            for past, pts in zip(reversed(self.history), reversed(self.history_ts)):
                if (past["type"] == "BENEFICIARY_ADD"
                        and (past.get("customer") or {}).get("id") == cust
                        and (past.get("beneficiary") or {}).get("account_id") == payee):
                    return _minutes(self.ts, pts)
            return MISSING
        return MISSING

    # ---------- history features ----------
    def _feature(self, f: Feature):
        key = _key_value(self.event, f.key)
        if key is None:
            return MISSING

        def qualifies(ev):
            return ev["type"] in f.kinds and _key_value(ev, f.key) == key and _passes(ev, f.filter)

        if f.agg in ("since", "last"):
            for past, pts in zip(reversed(self.history), reversed(self.history_ts)):
                if qualifies(past):
                    if f.agg == "since":
                        return _minutes(self.ts, pts)
                    return event_path(past, f.field)
            return MISSING

        start = self.ts.timestamp() - f.window * 60
        end = self.ts.timestamp()
        matched = [past for past, pts in zip(self.history, self.history_ts)
                   if start <= pts.timestamp() <= end and qualifies(past)]
        if f.include_current and qualifies(self.event):
            matched.append(self.event)

        if f.agg == "count":
            return len(matched)
        if f.agg == "sum":
            return sum(ev["amount"] for ev in matched if isinstance(ev.get("amount"), int))
        if f.agg == "max":
            amounts = [ev["amount"] for ev in matched if isinstance(ev.get("amount"), int)]
            return max(amounts) if amounts else MISSING
        if f.agg == "distinct":
            values = {_typed(v) for v in (event_path(ev, f.field) for ev in matched) if v is not None}
            return len(values)
        return MISSING


def event_ts(event: dict) -> datetime:
    return parse_ts(event["ts"])
