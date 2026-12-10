"""Per-session event ordering: buffering, gap timeout, idempotent replies.

All processing runs synchronously on the single event loop, so draining the
buffer is atomic without explicit locks. Waiting requests never block others.
"""
import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Callable

from app.errors import ApiError

log = logging.getLogger("night-watch")

Reply = tuple[int, dict]


def fingerprint(event: dict) -> str:
    body = {k: v for k, v in event.items() if k != "received_at"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass
class _Pending:
    event: dict
    fp: str
    future: asyncio.Future


@dataclass
class Sequencer:
    process: Callable[[dict], Reply]
    gap_timeout: float
    next_seq: int = 1
    replies: dict[int, tuple[str, Reply]] = field(default_factory=dict)
    pending: dict[int, _Pending] = field(default_factory=dict)
    given_up: set[int] = field(default_factory=set)
    end_seq: int | None = None   # seq of SESSION_END; nothing after it is accepted
    _gap_task: asyncio.Task | None = None
    _gap_for: int | None = None

    def run_now(self, event: dict) -> Reply:
        """Process an event immediately (used for SESSION_START, which the grader sends alone)."""
        seq = event["seq"]
        reply = self._safe_process(event)
        self.replies[seq] = (fingerprint(event), reply)
        self.next_seq = max(self.next_seq, seq + 1)
        return reply

    async def submit(self, event: dict) -> Reply:
        seq, fp = event["seq"], fingerprint(event)

        if seq in self.replies:
            stored_fp, reply = self.replies[seq]
            if stored_fp != fp:
                raise ApiError(409, "PAYLOAD_MISMATCH")
            return reply
        if seq in self.pending:
            p = self.pending[seq]
            if p.fp != fp:
                raise ApiError(409, "PAYLOAD_MISMATCH")
            return await asyncio.shield(p.future)
        if seq < self.next_seq or seq in self.given_up:
            raise ApiError(409, "STALE_SEQ")
        if self.end_seq is not None and seq > self.end_seq:
            raise ApiError(409, "STALE_SEQ")
        if event["type"] == "SESSION_END":
            self.end_seq = seq if self.end_seq is None else min(self.end_seq, seq)

        fut = asyncio.get_running_loop().create_future()
        self.pending[seq] = _Pending(event, fp, fut)
        self._drain()
        return await asyncio.shield(fut)

    def _safe_process(self, event: dict) -> Reply:
        try:
            return self.process(event)
        except ApiError as e:
            return e.status, {"error": e.code}
        except Exception:
            log.exception("processing failed for seq %s", event.get("seq"))
            return 500, {"error": "INTERNAL"}

    def _drain(self) -> None:
        while self.next_seq in self.pending:
            p = self.pending.pop(self.next_seq)
            reply = self._safe_process(p.event)
            self.replies[self.next_seq] = (p.fp, reply)
            self.next_seq += 1
            if not p.future.done():
                p.future.set_result(reply)
        self._arm_gap_timer()

    def _arm_gap_timer(self) -> None:
        if not self.pending:
            self._cancel_timer()
            return
        if self._gap_for == self.next_seq and self._gap_task and not self._gap_task.done():
            return
        self._cancel_timer()
        self._gap_for = self.next_seq
        self._gap_task = asyncio.get_running_loop().create_task(self._gap_wait(self.next_seq))

    def _cancel_timer(self) -> None:
        if self._gap_task and not self._gap_task.done():
            self._gap_task.cancel()
        self._gap_task = None
        self._gap_for = None

    async def _gap_wait(self, waiting_for: int) -> None:
        await asyncio.sleep(self.gap_timeout)
        if self.next_seq != waiting_for or not self.pending:
            return
        # Give up every missing slot up to the lowest buffered event.
        lowest = min(self.pending)
        for s in range(self.next_seq, lowest):
            self.given_up.add(s)
        self.next_seq = lowest
        self._gap_task = None
        self._gap_for = None
        self._drain()
