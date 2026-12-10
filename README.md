# Night Watch

Real-time fraud rule engine for the Byte City Bank hackathon (RUET CSE Fest 2K27).
One HTTP service: `GET /health` and `POST /decide`.

## How it works

| Layer | File | Role |
| --- | --- | --- |
| API | `app/main.py` | Parses the body, returns `{"error": CODE}` on 400/409/422 |
| Validation | `app/validation.py` | Required fields, types, enums, timestamps, event types |
| Sessions | `app/session/` | One isolated state per `session_id`; ordering buffer, 1500 ms gap timeout, idempotent replies, `PAYLOAD_MISMATCH` / `STALE_SEQ` |
| Rule compiler | `app/compiler/` | Deterministic parser: spoken English rule → `{when, then, stop}` |
| Keyword catalog | `app/catalog.py` | Every feature and built-in fact from the keyword table |
| Features | `app/features.py` | Generic history features + built-in facts |
| Rule engine | `app/rules.py` | Strict-typed evaluation, priority, stop, outcome resolution |
| Bank pipeline | `app/pipeline.py` | Credit → frozen → funds → rules → hold capacity → freeze → apply; analyst verdicts |

All state is in memory, so the service must run as a **single process with one worker**.
Events of a night are processed one at a time on the event loop, which makes balance updates atomic.

## Run locally

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn app.main:app --port 8000
```

## Test

```bash
.venv/bin/python -m pytest -q
.venv/bin/python tools/replay_night.py docs/Night_Watch_Night_0.json --url http://localhost:8000
```

The replay tool sends deliveries the way the grader does (out-of-order waves concurrently) and diffs every graded field.

## Deploy (Railway)

The repo has a `Dockerfile` and `railway.json` (1 replica, health check on `/health`).
Railway sets `PORT`; the container listens on it.
