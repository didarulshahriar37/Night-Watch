from app.errors import ApiError
from app.pipeline import process_event
from app.session.sequencer import Sequencer
from app.session.state import Session
from app.validation import referenced_accounts


class SessionManager:
    def __init__(self):
        self.sessions: dict[str, Session] = {}

    async def handle(self, event: dict) -> tuple[int, dict]:
        session = self.sessions.get(event["session_id"])

        if event["type"] == "SESSION_START" and session is None:
            session = Session.from_start(event)
            gap = session.config["gap_timeout_ms"] / 1000
            session.sequencer = Sequencer(process=lambda e: process_event(session, e), gap_timeout=gap)
            self.sessions[event["session_id"]] = session
            return session.sequencer.run_now(event)

        if session is None:
            raise ApiError(400, "UNKNOWN_SESSION")
        for acc in referenced_accounts(event):
            if acc not in session.accounts:
                raise ApiError(400, "UNKNOWN_ACCOUNT")
        return await session.sequencer.submit(event)
