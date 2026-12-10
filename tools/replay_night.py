"""Replay a Night JSON file against a running service and diff the graded fields.

Usage: python tools/replay_night.py docs/Night_Watch_Night_0.json [--url http://localhost:8000] [--session NEW_ID]
"""
import argparse
import asyncio
import copy
import json
import sys
import uuid

import httpx

GRADED = ["decision", "reason_codes", "matched_rules", "actions", "balance_after"]


def group_deliveries(deliveries):
    """Consecutive ooo deliveries with the same block form one concurrent wave."""
    groups, current, key = [], [], None
    for d in deliveries:
        k = ("ooo", d.get("block")) if d.get("wave") == "ooo" else None
        if k is None or k != key:
            if current:
                groups.append(current)
            current = []
        current.append(d)
        key = k
        if k is None:
            groups.append(current)
            current, key = [], None
    if current:
        groups.append(current)
    return groups


def diff(expected_status, expected, status, body):
    problems = []
    if status != expected_status:
        problems.append(f"status {status} != {expected_status}")
    if "error" in expected or "error" in body:
        if body.get("error") != expected.get("error"):
            problems.append(f"error {body.get('error')} != {expected.get('error')}")
        return problems
    for f in GRADED:
        if body.get(f) != expected.get(f):
            problems.append(f"{f}: {body.get(f)!r} != {expected.get(f)!r}")
    for k, v in (expected.get("facts") or {}).items():
        got = (body.get("facts") or {}).get(k)
        if got != v:
            problems.append(f"facts[{k}]: {got!r} != {v!r}")
    return problems


async def run(path, url, session_override):
    night = json.load(open(path))
    deliveries = copy.deepcopy(night["deliveries"])
    sid = session_override or f"{deliveries[0]['event']['session_id']}-{uuid.uuid4().hex[:6]}"
    for d in deliveries:
        d["event"]["session_id"] = sid

    failures = 0
    async with httpx.AsyncClient(base_url=url, timeout=10) as client:
        async def send(d, delay):
            await asyncio.sleep(delay)
            r = await client.post("/decide", json=d["event"])
            return d, r

        for group in group_deliveries(deliveries):
            results = await asyncio.gather(*(send(d, i * 0.05) for i, d in enumerate(group)))
            for d, r in results:
                body = r.json()
                problems = diff(d["status"], d["body"], r.status_code, body)
                tag = "OK  " if not problems else "FAIL"
                print(f"{tag} seq={d['event']['seq']:<3} {d['event']['type']:<16} {r.status_code} {body.get('decision', body.get('error'))}")
                for p in problems:
                    print(f"       {p}")
                failures += bool(problems)
    print(f"\n{len(deliveries) - failures}/{len(deliveries)} deliveries match")
    return failures


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("night")
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--session")
    a = ap.parse_args()
    sys.exit(1 if asyncio.run(run(a.night, a.url, a.session)) else 0)
