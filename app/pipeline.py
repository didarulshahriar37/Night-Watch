"""Processes one event, in seq order, against its session."""
from app.compiler.compiler import CompileError, compile_ruleset
from app.errors import ApiError
from app.session.state import Session
from app.timeutil import parse_ts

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


def _handle(session: Session, event: dict) -> tuple[int, dict]:
    t = event["type"]
    if t == "SESSION_START":
        _install_rules(session, event["config"]["rules"])
    elif t == "RULES_UPDATE":
        _install_rules(session, event["rules"])
    return 200, dict(ACK)


def process_event(session: Session, event: dict) -> tuple[int, dict]:
    try:
        return _handle(session, event)
    finally:
        session.history.append(event)
        session.history_ts.append(parse_ts(event["ts"]))
