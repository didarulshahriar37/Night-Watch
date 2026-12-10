import copy

CUSTOMER = {
    "id": "C-1", "segment": "SALARIED", "age_band": "26-35", "account_age_days": 1000,
    "last_active_days": 1, "avg_monthly_out": 30000, "home_geo": "Dhaka",
}

RULESET = {"version": "R-1", "default": {"decision": "APPROVE", "reason": "NONE"}, "rules": []}


def ts(minute: int, hour: int = 22) -> str:
    hour += minute // 60
    minute %= 60
    day = 10 + hour // 24
    return f"2026-12-{day:02d}T{hour % 24:02d}:{minute:02d}:00+06:00"


def start(session="S-1", accounts=None, rules=None, capacity=5, gap_ms=1500):
    accounts = accounts or [{"account_id": "A-1", "customer_id": "C-1", "balance": 100000}]
    return {
        "session_id": session, "seq": 1, "type": "SESSION_START", "ts": ts(0), "received_at": ts(0),
        "config": {
            "night_start": ts(0), "night_end": "2026-12-11T04:00:00+06:00",
            "hold_capacity_per_hour": capacity, "gap_timeout_ms": gap_ms,
            "accounts": accounts, "rules": rules or copy.deepcopy(RULESET),
        },
    }


def ev(type_, seq, minute, session="S-1", customer=None, **fields):
    e = {"session_id": session, "seq": seq, "type": type_, "ts": ts(minute), "received_at": ts(minute)}
    if type_ not in ("SESSION_END", "RULES_UPDATE", "ANALYST_VERDICT"):
        e["customer"] = copy.deepcopy(customer or CUSTOMER)
    e.update(fields)
    return e


def transfer(seq, minute, amount=1000, account="A-1", cp="X-1", first_seen=None, rail="NPSB", **kw):
    fields = dict(
        account_id=account, amount=amount, rail=rail, device_id="D-1", geo="Dhaka",
        counterparty={"account_id": cp, "bank": "Other", "name": "Someone", "first_seen": first_seen},
    )
    fields.update(kw)
    return ev("TRANSFER", seq, minute, **fields)
