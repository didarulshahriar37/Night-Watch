import asyncio
import time

import httpx
import pytest

import app.main as main
from app.session.manager import SessionManager
from tests.helpers import ev, start, transfer

GAP_MS = 300


@pytest.fixture
def client():
    main.manager = SessionManager()
    transport = httpx.ASGITransport(app=main.app)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


def seqs(session_id="S-1"):
    return [e["seq"] for e in main.manager.sessions[session_id].history if e["seq"] != 1]


async def post(client, body, delay=0.0):
    if delay:
        await asyncio.sleep(delay)
    return await client.post("/decide", json=body)


def sim(seq, minute, session="S-1"):
    return ev("SIM_SWAP", seq, minute, session=session)


async def test_in_order(client):
    async with client:
        await post(client, start(gap_ms=GAP_MS))
        for s in range(2, 6):
            r = await post(client, sim(s, s))
            assert r.status_code == 200
    assert seqs() == [2, 3, 4, 5]


async def test_out_of_order_wave(client):
    async with client:
        await post(client, start(gap_ms=GAP_MS))
        rs = await asyncio.gather(
            post(client, sim(4, 4)), post(client, sim(3, 3), 0.02), post(client, sim(2, 2), 0.05),
        )
    assert all(r.status_code == 200 for r in rs)
    assert seqs() == [2, 3, 4]


async def test_duplicate_returns_same_response(client):
    async with client:
        await post(client, start(gap_ms=GAP_MS))
        r1 = await post(client, sim(2, 2))
        dup = sim(2, 2)
        dup["received_at"] = "2026-12-10T22:09:59+06:00"
        r2 = await post(client, dup)
    assert r1.status_code == r2.status_code == 200 and r1.json() == r2.json()
    assert seqs() == [2]


async def test_duplicate_while_buffered(client):
    async with client:
        await post(client, start(gap_ms=GAP_MS))
        rs = await asyncio.gather(
            post(client, sim(3, 3)), post(client, sim(3, 3), 0.01), post(client, sim(2, 2), 0.05),
        )
    assert [r.status_code for r in rs] == [200, 200, 200]
    assert rs[0].json() == rs[1].json()
    assert seqs() == [2, 3]


async def test_payload_mismatch(client):
    async with client:
        await post(client, start(gap_ms=GAP_MS))
        await post(client, transfer(2, 2, amount=100))
        r = await post(client, transfer(2, 2, amount=200))
        assert r.status_code == 409 and r.json() == {"error": "PAYLOAD_MISMATCH"}
        # mismatch against a buffered event
        rs = await asyncio.gather(
            post(client, transfer(4, 4, amount=100)),
            post(client, transfer(4, 4, amount=999), 0.01),
            post(client, transfer(3, 3), 0.03),
        )
    assert [r.status_code for r in rs] == [200, 409, 200]
    assert rs[1].json() == {"error": "PAYLOAD_MISMATCH"}
    assert seqs() == [2, 3, 4]


async def test_gap_timeout_and_stale(client):
    async with client:
        await post(client, start(gap_ms=GAP_MS))
        t0 = time.monotonic()
        r = await post(client, sim(3, 3))
        waited = time.monotonic() - t0
        assert r.status_code == 200
        assert GAP_MS / 1000 * 0.9 <= waited < GAP_MS / 1000 + 0.5
        late = await post(client, sim(2, 2))
        assert late.status_code == 409 and late.json() == {"error": "STALE_SEQ"}
        # duplicate of the processed event still works
        assert (await post(client, sim(3, 3))).status_code == 200
    assert seqs() == [3]


async def test_multiple_missing_slots(client):
    async with client:
        await post(client, start(gap_ms=GAP_MS))
        r = await post(client, sim(5, 5))
        assert r.status_code == 200
        for s in (2, 3, 4):
            assert (await post(client, sim(s, s))).json() == {"error": "STALE_SEQ"}
        assert (await post(client, sim(6, 6))).status_code == 200
    assert seqs() == [5, 6]


async def test_gap_then_second_gap(client):
    async with client:
        await post(client, start(gap_ms=GAP_MS))
        rs = await asyncio.gather(post(client, sim(3, 3)), post(client, sim(5, 5), 0.01))
    assert [r.status_code for r in rs] == [200, 200]
    assert seqs() == [3, 5]


async def test_missing_arrives_before_timeout(client):
    async with client:
        await post(client, start(gap_ms=GAP_MS))
        rs = await asyncio.gather(post(client, sim(3, 3)), post(client, sim(2, 2), GAP_MS / 1000 * 0.6))
    assert [r.status_code for r in rs] == [200, 200]
    assert seqs() == [2, 3]


async def test_invalid_event_does_not_take_turn(client):
    async with client:
        await post(client, start(gap_ms=GAP_MS))
        bad = transfer(2, 2)
        bad["amount"] = -1
        assert (await post(client, bad)).status_code == 400
        assert (await post(client, transfer(2, 2))).status_code == 200
        assert (await post(client, sim(3, 3))).status_code == 200
    assert seqs() == [2, 3]


async def test_session_start_duplicate_and_mismatch(client):
    async with client:
        s = start(gap_ms=GAP_MS)
        r1 = await post(client, s)
        r2 = await post(client, s)
        assert r1.json() == r2.json() and r2.status_code == 200
        s2 = start(gap_ms=GAP_MS, capacity=9)
        r3 = await post(client, s2)
        assert r3.status_code == 409 and r3.json() == {"error": "PAYLOAD_MISMATCH"}


async def test_session_isolation(client):
    async with client:
        await asyncio.gather(post(client, start("S-A", gap_ms=GAP_MS)), post(client, start("S-B", gap_ms=GAP_MS)))
        rs = await asyncio.gather(
            post(client, sim(3, 3, "S-A")), post(client, sim(2, 2, "S-B")),
            post(client, sim(2, 2, "S-A"), 0.02), post(client, sim(3, 3, "S-B"), 0.02),
        )
    assert all(r.status_code == 200 for r in rs)
    assert seqs("S-A") == [2, 3] and seqs("S-B") == [2, 3]


async def test_burst_of_30(client):
    async with client:
        await post(client, start(gap_ms=GAP_MS))
        order = list(range(2, 32))
        order.reverse()
        rs = await asyncio.gather(*(post(client, sim(s, s), i * 0.002) for i, s in enumerate(order)))
    assert all(r.status_code == 200 for r in rs)
    assert seqs() == list(range(2, 32))


async def test_compilation_failure_takes_turn(client):
    bad_rules = {"version": "x", "default": {"decision": "HOLD", "reason": "NONE"},
                 "rules": [{"id": "R", "priority": 1, "enabled": True, "text": "Something with no outcome words at all."}]}
    async with client:
        r = await post(client, start(gap_ms=GAP_MS, rules=bad_rules))
        assert r.status_code == 422 and r.json() == {"error": "COMPILATION_FAILED"}
        assert (await post(client, start(gap_ms=GAP_MS, rules=bad_rules))).status_code == 422
        upd = ev("RULES_UPDATE", 2, 2, rules=bad_rules)
        assert (await post(client, upd)).status_code == 422
        assert (await post(client, upd)).status_code == 422
        assert (await post(client, sim(3, 3))).status_code == 200
    s = main.manager.sessions["S-1"]
    assert s.ruleset is None and s.default == ("HOLD", "NONE")


def end(seq, minute, session="S-1"):
    return ev("SESSION_END", seq, minute, session=session)


async def test_nothing_accepted_after_session_end(client):
    async with client:
        await post(client, start(gap_ms=GAP_MS))
        r_tr = await post(client, transfer(2, 2, amount=100))
        assert (await post(client, end(3, 3))).status_code == 200
        r = await post(client, transfer(4, 4, amount=100))
        assert r.status_code == 409 and r.json() == {"error": "STALE_SEQ"}
        # duplicates of earlier events and of SESSION_END still get their stored reply
        assert (await post(client, transfer(2, 2, amount=100))).json() == r_tr.json()
        assert (await post(client, end(3, 3))).status_code == 200
        # a mismatched copy is still PAYLOAD_MISMATCH, not STALE_SEQ
        assert (await post(client, transfer(2, 2, amount=5))).json() == {"error": "PAYLOAD_MISMATCH"}
    assert seqs() == [2, 3]
    assert main.manager.sessions["S-1"].accounts["A-1"].balance == 99900


async def test_session_end_arriving_early_still_waits_for_earlier_events(client):
    async with client:
        await post(client, start(gap_ms=GAP_MS))
        rs = await asyncio.gather(post(client, end(4, 4)), post(client, sim(3, 3), 0.02), post(client, sim(2, 2), 0.04))
        assert [r.status_code for r in rs] == [200, 200, 200]
        r = await post(client, sim(5, 5))
        assert r.json() == {"error": "STALE_SEQ"}
    assert seqs() == [2, 3, 4]
