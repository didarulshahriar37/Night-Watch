"""Processes one event, in seq order, against its session (Problem Statement §10)."""
from app.compiler.compiler import CompileError, compile_ruleset
from app.errors import ApiError
from app.features import FactContext
from app.rules import evaluate
from app.session.state import Hold, Session
from app.timeutil import parse_ts, to_dhaka
from app.validation import MONEY_IN, MONEY_OUT

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


def _install_rules(session: Session, ruleset: dict) -> None:
    default = ruleset.get("default") if isinstance(ruleset, dict) else None
    try:
        compiled = compile_ruleset(ruleset)
    except CompileError:
        if session.ruleset is None and isinstance(default, dict):
            session.default = (default.get("decision", "APPROVE"), default.get("reason", "NONE"))
        raise ApiError(422, "COMPILATION_FAILED")
    session.ruleset = compiled
    session.default = (compiled.default_decision, compiled.default_reason)


def _fmt(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _money_reply(session, event, decision, reasons, matched, actions, facts, explanation):
    return {
        "decision": decision,
        "reason_codes": reasons,
        "matched_rules": matched,
        "actions": actions,
        "balance_after": session.accounts[event["account_id"]].balance,
        "facts": facts,
        "explanation": explanation,
    }


def _money_in(session: Session, event: dict) -> dict:
    session.accounts[event["account_id"]].balance += event["amount"]
    return _money_reply(session, event, "APPROVE", ["NONE"], [], [], {},
                        f"Incoming {event['type']} of {event['amount']} credited.")


def _money_out(session: Session, event: dict, ts) -> dict:
    acc = session.accounts[event["account_id"]]
    amount = event["amount"]

    if acc.account_id in session.frozen:
        return _money_reply(session, event, "DECLINE", ["ACCOUNT_FROZEN"], [], [], {},
                            f"Account {acc.account_id} is frozen.")
    if acc.balance < amount:
        return _money_reply(session, event, "DECLINE", ["INSUFFICIENT_FUNDS"], [], [], {},
                            f"Available balance {acc.balance} is lower than amount {amount}.")

    ctx = FactContext(event, ts, session.history, session.history_ts, acc.balance, session.fraud_payees)
    result = evaluate(session.ruleset, session.default, ctx)
    decision, reasons = result.decision, list(result.reason_codes)

    if result.matched_rules:
        why = f"{decision} by {', '.join(result.matched_rules)} ({', '.join(reasons)})"
    else:
        why = f"{decision} by default ({', '.join(reasons)})"

    if decision == "HOLD":
        local = to_dhaka(ts)
        bucket = (local.date(), local.hour)
        cap = session.config["hold_capacity_per_hour"]
        if session.hold_usage.get(bucket, 0) >= cap:
            decision, reasons = "APPROVE", ["HOLD_CAPACITY_EXCEEDED"]
            why += "; hold capacity for this hour is used up, approved instead"
        else:
            session.hold_usage[bucket] = session.hold_usage.get(bucket, 0) + 1

    actions = []
    if decision == "DECLINE" and result.freeze:
        session.frozen.add(acc.account_id)
        actions = [{"type": "FREEZE", "account_id": acc.account_id}]
        why += "; account frozen"

    receiver = None
    if event["type"] == "TRANSFER" and event["rail"] == "INTERNAL":
        receiver = event["counterparty"]["account_id"]

    if decision == "APPROVE":
        acc.balance -= amount
        if receiver in session.accounts:
            session.accounts[receiver].balance += amount
    elif decision == "HOLD":
        acc.balance -= amount
        session.holds[event["seq"]] = Hold(event["seq"], acc.account_id, amount, receiver)

    if result.facts:
        why += "; facts: " + ", ".join(f"{k}={_fmt(v)}" for k, v in result.facts.items())
    return _money_reply(session, event, decision, reasons, result.matched_rules, actions, result.facts, why + ".")


def _verdict(session: Session, event: dict) -> None:
    ref = event["ref_seq"]
    hold = session.holds.get(ref)
    if hold is not None and hold.open:
        hold.open = False
        if event["verdict"] == "FRAUD":
            session.accounts[hold.account_id].balance += hold.amount
        elif hold.receiver in session.accounts:
            session.accounts[hold.receiver].balance += hold.amount
    target = session.processed.get(ref)
    if event["verdict"] == "FRAUD" and target is not None and target["type"] == "TRANSFER":
        session.fraud_payees.add(target["counterparty"]["account_id"])


def _handle(session: Session, event: dict, ts) -> tuple[int, dict]:
    t = event["type"]
    if t in MONEY_IN:
        return 200, _money_in(session, event)
    if t in MONEY_OUT:
        return 200, _money_out(session, event, ts)
    if t == "SESSION_START":
        _install_rules(session, event["config"]["rules"])
    elif t == "RULES_UPDATE":
        _install_rules(session, event["rules"])
    elif t == "ANALYST_VERDICT":
        _verdict(session, event)
    return 200, dict(ACK)


def process_event(session: Session, event: dict) -> tuple[int, dict]:
    ts = parse_ts(event["ts"])
    try:
        return _handle(session, event, ts)
    finally:
        session.history.append(event)
        session.history_ts.append(ts)
        session.processed[event["seq"]] = event
