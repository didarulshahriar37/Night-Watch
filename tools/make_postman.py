"""Builds a Postman collection from the night files.

Postman's runner sends requests one at a time, so out-of-order waves are sent in seq
order here (concurrency and reordering are covered by tools/replay_night.py).
Each folder gets a fresh session id per run.

Usage: python tools/make_postman.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "postman"
NIGHTS = [
    ("Night 0 (official)", ROOT / "docs/Night_Watch_Night_0.json", "N0"),
    ("T-001 rules, ledger, validation", ROOT / "tests/nights/night_T001.json", "T1"),
    ("T-002 gap timeout and stale", ROOT / "tests/nights/night_T002.json", "T2"),
]
GRADED = ["decision", "reason_codes", "matched_rules", "actions", "balance_after"]


def ordered(deliveries):
    """Sequential order: ooo blocks sorted by seq so nothing waits for a gap."""
    out, block = [], []
    for d in deliveries + [None]:
        if d is not None and d.get("wave") == "ooo":
            if block and block[-1].get("block") != d.get("block"):
                out += sorted(block, key=lambda x: x["event"]["seq"])
                block = []
            block.append(d)
            continue
        out += sorted(block, key=lambda x: x["event"]["seq"])
        block = []
        if d is not None:
            out.append(d)
    return out


def test_script(status, body):
    return [
        f"const expected = {json.dumps(body, ensure_ascii=False)};",
        f"pm.test('HTTP {status}', () => pm.response.to.have.status({status}));",
        "const b = pm.response.json();",
        "if (expected.error) {",
        "  pm.test('error = ' + expected.error, () => pm.expect(b.error).to.eql(expected.error));",
        "} else {",
        f"  for (const k of {json.dumps(GRADED)}) {{",
        "    if (k in expected) pm.test(k, () => pm.expect(b[k]).to.eql(expected[k]));",
        "  }",
        "  for (const [k, v] of Object.entries(expected.facts || {})) {",
        "    pm.test('facts.' + k, () => pm.expect(b.facts ? b.facts[k] : undefined).to.eql(v));",
        "  }",
        "}",
    ]


def request(name, body_text, status, expected, prerequest=None):
    item = {
        "name": name,
        "request": {
            "method": "POST",
            "header": [{"key": "Content-Type", "value": "application/json"}],
            "url": {"raw": "{{baseUrl}}/decide", "host": ["{{baseUrl}}"], "path": ["decide"]},
            "body": {"mode": "raw", "raw": body_text, "options": {"raw": {"language": "json"}}},
        },
        "event": [{"listen": "test", "script": {"type": "text/javascript", "exec": test_script(status, expected)}}],
    }
    if prerequest:
        item["event"].append({"listen": "prerequest", "script": {"type": "text/javascript", "exec": prerequest}})
    return item


def night_folder(title, path, var):
    night = json.loads(path.read_text())
    items = []
    for i, d in enumerate(ordered(night["deliveries"])):
        ev = dict(d["event"])
        ev["session_id"] = "{{" + var + "}}"
        body = json.dumps(ev, indent=2, ensure_ascii=False)
        label = d["body"].get("error") or d["body"].get("decision")
        name = f"seq {ev['seq']} {ev['type']} → {d['status']} {label}"
        pre = None
        if i == 0:
            pre = [f"pm.collectionVariables.set('{var}', '{var}-' + Date.now());"]
        items.append(request(name, body, d["status"], d["body"], pre))
    return {"name": title, "item": items}


def extras():
    health = {
        "name": "GET /health",
        "request": {"method": "GET", "url": {"raw": "{{baseUrl}}/health", "host": ["{{baseUrl}}"], "path": ["health"]}},
        "event": [{"listen": "test", "script": {"type": "text/javascript", "exec": [
            "pm.test('HTTP 200', () => pm.response.to.have.status(200));",
            "pm.test('status ok', () => pm.expect(pm.response.json()).to.eql({status: 'ok'}));"]}}],
    }
    malformed = request("Malformed JSON → 400 MALFORMED_JSON", "{bad json", 400, {"error": "MALFORMED_JSON"})
    not_object = request("JSON array → 400 MALFORMED_JSON", "[1, 2, 3]", 400, {"error": "MALFORMED_JSON"})
    unknown = request("Unknown session → 400 UNKNOWN_SESSION", json.dumps({
        "session_id": "NEVER-STARTED-{{$timestamp}}", "seq": 2, "type": "SESSION_END",
        "ts": "2026-12-10T22:56:00+06:00", "received_at": "2026-12-10T22:56:00+06:00"}, indent=2),
        400, {"error": "UNKNOWN_SESSION"})
    return [health, {"name": "Errors without a session", "item": [malformed, not_object, unknown]}]


def main():
    OUT.mkdir(exist_ok=True)
    items = extras()[:1] + [night_folder(*n) for n in NIGHTS] + extras()[1:]
    collection = {
        "info": {
            "name": "Night Watch",
            "description": "Health, the official Night 0, two custom nights and error cases. "
                           "Every request checks status and all graded fields. Run the whole collection "
                           "with the Collection Runner, in order. Set baseUrl in the environment.",
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
        },
        "item": items,
        "variable": [{"key": "baseUrl", "value": "http://localhost:8000"}] +
                    [{"key": v, "value": ""} for _, _, v in NIGHTS],
    }
    env = {
        "name": "Night Watch - Railway",
        "values": [{"key": "baseUrl", "value": "https://YOUR-APP.up.railway.app", "type": "default", "enabled": True}],
        "_postman_variable_scope": "environment",
    }
    (OUT / "NightWatch.postman_collection.json").write_text(json.dumps(collection, indent=1, ensure_ascii=False))
    (OUT / "NightWatch.postman_environment.json").write_text(json.dumps(env, indent=1))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
