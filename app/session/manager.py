from app.errors import ApiError
from app.session.state import Session
from app.validation import referenced_accounts

ACK = {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}


class SessionManager:
    def __init__(self):
        self.sessions: dict[str, Session] = {}

    async def handle(self, event: dict) -> tuple[int, dict]:
        if event["type"] == "SESSION_START":
            if event["session_id"] not in self.sessions:
                self.sessions[event["session_id"]] = Session.from_start(event)
            return 200, dict(ACK)

        session = self.sessions.get(event["session_id"])
        if session is None:
            raise ApiError(400, "UNKNOWN_SESSION")
        for acc in referenced_accounts(event):
            if acc not in session.accounts:
                raise ApiError(400, "UNKNOWN_ACCOUNT")
        return 200, dict(ACK)
