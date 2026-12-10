"""Processes one event, in seq order, against its session. Filled in by later modules."""
from app.session.state import Session

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


def process_event(session: Session, event: dict) -> tuple[int, dict]:
    session.history.append(event)
    return 200, dict(ACK)
