# Night Watch

A real-time fraud rule engine for **Byte City Bank**, built for the BYTE CITY AI Hackathon (RUET CSE Fest 2K27, Mission 01).

The service receives a stream of banking events over HTTP, puts each night's events back in order, turns the risk desk's **spoken English rules** into exact rules, evaluates them against features computed from the night's history, keeps every balance correct, and returns one decision per event: `APPROVE`, `HOLD`, `DECLINE` or `ACK`.

No frontend, no ML model and no external AI API. Every answer is deterministic.

---

## API

| Method | Path | Response |
| --- | --- | --- |
| `GET` | `/health` | `200 {"status":"ok"}` |
| `POST` | `/decide` | One event in, one decision out |

**Successful response (money event)**

```json
{
  "decision": "HOLD",
  "reason_codes": ["ACCOUNT_TAKEOVER"],
  "matched_rules": ["R-ATO-03"],
  "actions": [],
  "balance_after": 65000,
  "facts": {
    "f.mins_since_sim_swap": 15,
    "counterparty.is_new": true,
    "f.out_count_10m": 0,
    "f.failed_logins_45m": 2
  },
  "explanation": "HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: ..."
}
```

Non-money events return `{"decision":"ACK","reason_codes":["NONE"],"matched_rules":[],"actions":[]}`.

**Errors** return `{"error": "<CODE>"}`:

| Status | Code | When |
| --- | --- | --- |
| 400 | `MALFORMED_JSON` | Body is not JSON or not an object |
| 400 | `MISSING_FIELD` | Required field absent or `null` |
| 400 | `INVALID_FIELD` | Wrong type or impossible value (amount ≤ 0, unknown rail, bad timestamp, …) |
| 400 | `UNKNOWN_TYPE` | `type` is not one of the 15 event types |
| 400 | `UNKNOWN_SESSION` | No `SESSION_START` for this `session_id` |
| 400 | `UNKNOWN_ACCOUNT` | Money event account, or INTERNAL payee, not in the night's accounts |
| 409 | `PAYLOAD_MISMATCH` | Same `seq` arrives with a different payload |
| 409 | `STALE_SEQ` | Event arrives after its slot was given up |
| 422 | `COMPILATION_FAILED` | A ruleset could not be compiled (event still takes its turn) |

---

## How an event flows

```
POST /decide
  │
  ├─ parse + validate ............ 400 errors, no state change
  ├─ session lookup .............. UNKNOWN_SESSION / UNKNOWN_ACCOUNT
  ├─ sequencer
  │    ├─ duplicate? ............. return stored reply (or 409 PAYLOAD_MISMATCH)
  │    ├─ slot given up? ......... 409 STALE_SEQ
  │    └─ buffer until it is this seq's turn (gap timeout 1500 ms)
  └─ pipeline (one event at a time, in seq order)
       ├─ SESSION_START / RULES_UPDATE → compile ruleset (422 on failure)
       ├─ ANALYST_VERDICT → release / capture hold, mark fraud payee
       └─ money event
            1. money in → credit, APPROVE
            2. account frozen → DECLINE ACCOUNT_FROZEN
            3. available < amount → DECLINE INSUFFICIENT_FUNDS
            4. compute facts → evaluate rules
            5. HOLD over hourly capacity → APPROVE HOLD_CAPACITY_EXCEEDED
            6. DECLINE + freeze rule → FREEZE action
            7. apply money effect, store reply
```

---

## Components

### 1. Validation — `app/validation.py`
Hand-written checks, so each failure maps to the exact error code. Unknown extra fields are ignored at every level. `memo` may be absent or `null`; `counterparty.first_seen` must be present but may be `null`. Booleans are never accepted as integers.

### 2. Sessions and ordering — `app/session/`
- Each `session_id` has its own accounts, history, ruleset, holds and stored replies. Nothing is shared between nights.
- An early event waits in a per-session buffer without blocking other requests.
- If a gap lasts `gap_timeout_ms`, every missing slot up to the lowest buffered event is given up and processing continues. A late copy then gets `STALE_SEQ`.
- Duplicates get the exact stored reply, even if they arrive while the original is still buffered, and even if the rules changed since. `received_at` is ignored when comparing payloads.
- Invalid events (400) do not take their seq's turn; a 422 does.
- Once a night's `SESSION_END` has arrived, any new event with a higher seq gets `409 STALE_SEQ`. Duplicates and late events with a lower seq are handled as usual.

### 3. Rule compiler — `app/compiler/`
A deterministic parser for the desk's published conventions:

- **`text.py`** — sets aside quoted strings and value lists as placeholders, and protects phrases that contain "and"/"or" (`50000 Taka or more`, `missing or null`, the four kinds of outgoing payment) so they can't be mistaken for grouping.
- **`compiler.py`** — reads the outcome from its fixed words (approve / hold / decline, the reason phrase, "freeze the account", "don't check any further rules" / "keep checking the rest"), removes it, and isolates the condition. Outcome may come first or last, in one sentence or two.
- **`grammar.py`** — builds `all` / `any` / `not` from "both … and", "either … or", "neither … nor", "it is not the case that", "all of these: …", "three things: …", "any one of these: …", flat "A, and B, and …" lists, and empty groups.
- **`leaf.py`** — turns one phrase into `{fact, op, value}`. Feature phrases are broken into what is measured (count, sum, largest, distinct, minutes since, latest value), which event kinds, filter, window and whether the current event counts, then matched exactly against the keyword table. Plain-word enum values ("elderly", "sent by RTGS", "aged 60 or more") and typed values ("the number 1", "the string \"7000\"") are supported.

Anything the keyword table does not define (a "risk score", a window that doesn't exist) compiles to an unknown fact, which always reads as missing. It never snaps to the nearest feature. `422` is returned only when no decision can be found at all.

### 4. Keyword catalog — `app/catalog.py`
Every feature from the keyword table, described as data: aggregate, event kinds, key, window, include-current flag, filter and field. The compiler and the feature engine both read it.

### 5. Feature engine — `app/features.py`
One generic routine computes all features from the catalog:
- windows include both ends: `ts ∈ [t − W, t]`
- all time uses event `ts`, never `received_at`; minutes are rounded down
- history is every processed event, including declined ones, and survives `RULES_UPDATE`
- if the current event has no value at the feature's key, the feature is missing
- counts and sums give `0` when nothing matches; max, minutes-since and latest give missing

Built-in facts: `account.balance`, `txn.hour` (Dhaka), `txn.geo_is_home`, `txn.amount_pct_of_monthly_avg`, `counterparty.is_new`, `counterparty.first_seen_days` (Dhaka calendar), `counterparty.confirmed_fraud`, `counterparty.mins_since_beneficiary_add`. Each is missing on event types it doesn't apply to.

### 6. Rule engine — `app/rules.py`
- Disabled rules are skipped; rules run by ascending priority, ties by id.
- Strict types: `true ≠ 1`, `7000 ≠ "7000"`.
- A missing fact makes every operator false except `is_missing` (including `neq` and `not_in`).
- `contains_any` compares after Unicode NFC and lower-casing.
- A matching `stop` rule ends evaluation.
- `facts` in the reply lists every non-`event.*` fact any enabled rule reads, with `null` for missing.

### 7. Bank pipeline — `app/pipeline.py`
- **APPROVE** debits, **HOLD** reserves (lowers the available balance), **DECLINE** changes nothing.
- **Hold capacity** is counted per Dhaka clock hour; resolving a hold never restores it.
- **Freeze** lasts the whole night; incoming money is still credited.
- **Analyst verdict** on an open hold: `FRAUD` releases it, `LEGIT` captures it (and credits the INTERNAL receiver). A `FRAUD` verdict on any processed transfer marks its payee as confirmed fraud.
- **INTERNAL** approved transfers credit the receiver immediately.

---

## Decisions where the spec is open

| Question | Choice |
| --- | --- |
| Several rules match | Strictest decision wins (DECLINE > HOLD > APPROVE). `reason_codes` come only from matched rules whose decision is the winning one, in evaluation order, without repeats; `NONE` is dropped when another reason is present. `matched_rules` lists every matched rule. *(Confirmed by organizers.)* |
| Duplicate with a different `received_at` | Still a duplicate: same `session_id`, `seq` and payload apart from `received_at`. *(Confirmed by organizers.)* |
| Several consecutive missing seqs | All are given up together after one gap timeout |
| Partly unparseable rule text | Best-effort compile; unknown parts read as missing. 422 only if no decision is found |

---

## Concurrency

All state is in memory and every night is processed by a single event loop. Processing an event is synchronous, so balance checks and updates can't interleave, and 30 simultaneous withdrawals can never overspend. Waiting for a missing seq never blocks other requests or other nights.

This means the service must run as **one process with one worker and one replica**.

---

## Project structure

```
app/
  main.py              FastAPI app, /health and /decide
  validation.py        request validation
  errors.py            ApiError
  timeutil.py          timestamp parsing, Dhaka time
  catalog.py           keyword table (features, built-ins, event fields)
  features.py          feature engine
  rules.py             condition evaluation and outcome
  pipeline.py          bank mechanics
  compiler/            English → rules
  session/             session state, manager, sequencer
tests/                 pytest suites
tools/replay_night.py  replays a Night JSON against a running server
docs/                  problem statement, rule language, Night 0
```

---

## Run locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn app.main:app --port 8000
```

## Test

```bash
.venv/bin/python -m pytest -q
```

Replay Night 0 against a running server, the way the grader sends it (out-of-order waves concurrently), and diff every graded field:

```bash
.venv/bin/python tools/replay_night.py docs/Night_Watch_Night_0.json --url http://localhost:8000
```

Test suites: validation, ordering and idempotency, compiler (every feature and many phrasings), features, rule evaluation, and ledger (full nights through the API, including concurrent withdrawals).

## Deploy (Railway)

The repo includes a `Dockerfile` and `railway.json` (Docker build, 1 replica, health check on `/health`, restart on failure). Railway provides `PORT`; the container listens on it.

```bash
docker build -t night-watch .
docker run -e PORT=8000 -p 8000:8000 night-watch
```
