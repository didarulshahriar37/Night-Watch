# Testing Night Watch

Four ways to test, from fastest to most manual:

1. **Unit and API tests** — `pytest`, runs locally, 205 tests.
2. **Night replays** — send whole nights to a running server (local or deployed) and diff every graded field.
3. **Postman** — import the collection and run it; every request checks its own answer.
4. **Manual `curl`** — send single events and read the answers.

The server keeps each night in memory. Re-sending a `session_id` that already exists gives duplicates, so use a new id for each manual run. The replay tool does this for you. Redeploying wipes all nights.

---

## 1. Unit and API tests

```bash
.venv/bin/python -m pytest -q
```

Expected: `205 passed`.

| Suite | Covers |
| --- | --- |
| `tests/test_validation.py` | every 400 error code, optional / nullable fields, extra fields ignored |
| `tests/test_ordering.py` | out-of-order waves, duplicates (also while buffered), `PAYLOAD_MISMATCH`, gap timeout, `STALE_SEQ`, several lost events, session isolation, 30-request burst, 422 taking its turn |
| `tests/test_compiler.py` | a phrasing for every feature, built-in facts, every operator, grouping, enum words, typed values, Night 0 rules |
| `tests/test_features.py` | windows (both ends), include/exclude current event, missing vs 0, Dhaka hour and calendar days |
| `tests/test_rules.py` | strict types, missing facts, `contains_any`, priority, stop, several matching rules, Night 0 facts |
| `tests/test_ledger.py` | approve / hold / decline money, verdicts, internal transfers, freeze, capacity, fraud payees, concurrent withdrawals |

---

## 2. Night replays

`tools/replay_night.py` sends a night the way the grader does: `seq` deliveries one at a time, out-of-order (`ooo`) waves concurrently with a 50 ms stagger. It gives every run a fresh `session_id` and diffs status, error code, decision, reason codes, matched rules, actions, balance and every fact.

```bash
export URL="https://YOUR-APP.up.railway.app"   # or http://localhost:8000
```

```bash
.venv/bin/python tools/replay_night.py docs/Night_Watch_Night_0.json --url "$URL"
```

```bash
.venv/bin/python tools/replay_night.py tests/nights/night_T001.json --url "$URL"
```

```bash
.venv/bin/python tools/replay_night.py tests/nights/night_T002.json --url "$URL"
```

Expected: `7/7`, `29/29` and `9/9 deliveries match`.

| File | What it tests |
| --- | --- |
| `docs/Night_Watch_Night_0.json` | the official practice night |
| `tests/nights/night_T001.json` | disabled rule, two matching rules, memo match, hold, FRAUD release, hold capacity, insufficient funds, salary credit, `RULES_UPDATE`, SIM swap → freeze, frozen account, credit into frozen account, internal transfer, confirmed fraud payee, duplicate, payload mismatch, 10 validation errors |
| `tests/nights/night_T002.json` | out-of-order wave (transfer before the SIM swap it depends on), lost event + gap timeout, late copy → `STALE_SEQ`, concurrent rush of three transfers against one balance |

The night files use the same format as Night 0, so you can write more by copying one and editing `deliveries`.

### Expected answers in `night_T001.json`

Seqs 1, 2, 5, 10, 11 and 17 answer the plain ACK. `explanation` is not graded and not listed.

| seq | decision | reason_codes | matched_rules | actions | balance_after | facts | Checks |
|---|---|---|---|---|---|---|---|
| 3 | APPROVE | `NONE` | `[]` | `[]` | 95000 | `mins_since_sim_swap: null, is_new: false` | default; disabled rule ignored |
| 4 | HOLD | `MULE_ACTIVITY, SOCIAL_ENGINEERING_SCAM` | `R-MULE-01, R-SCAM-01` | `[]` | 55000 | same | two rules match; memo case ignored |
| 6 | HOLD | `MULE_ACTIVITY` | `R-MULE-01` | `[]` | 35000 | same | seq 5 FRAUD released 40000 |
| 7 | APPROVE | `HOLD_CAPACITY_EXCEEDED` | `R-MULE-01` | `[]` | 5000 | same | third hold this hour |
| 8 | DECLINE | `INSUFFICIENT_FUNDS` | `[]` | `[]` | 5000 | `{}` | funds checked before rules |
| 9 | APPROVE | `NONE` | `[]` | `[]` | 55000 | `{}` | money in |
| 12 | DECLINE | `ACCOUNT_TAKEOVER` | `R-ATO-01` | `FREEZE A-1` | 55000 | `confirmed_fraud: false, mins_since_sim_swap: 5, is_new: true` | new ruleset, history kept |
| 13 | DECLINE | `ACCOUNT_FROZEN` | `[]` | `[]` | 55000 | `{}` | freeze |
| 14 | APPROVE | `NONE` | `[]` | `[]` | 56000 | `{}` | credit into frozen account |
| 15 | APPROVE | `NONE` | `[]` | `[]` | 18000 | `confirmed_fraud: false, …` | internal transfer |
| 16 | DECLINE | `MULE_ACTIVITY` | `R-FR-01` | `[]` | 18000 | `confirmed_fraud: true, …` | payee confirmed by seq 5 |

---

## 3. Postman

Files in `postman/`:

| File | What |
| --- | --- |
| `NightWatch.postman_collection.json` | 49 requests: health, Night 0, T-001, T-002 and error cases. Every request has tests for the status code and every graded field |
| `NightWatch.postman_environment.json` | `baseUrl` for the deployed service |

**Import:** Postman → **Import** → drop both files.

**Set the URL:** select the **Night Watch - Railway** environment (top right), open it and set `baseUrl` to your Railway URL, e.g. `https://your-app.up.railway.app`, with no trailing slash. Without the environment, the collection's own `baseUrl` (`http://localhost:8000`) is used.

**Run everything:** right-click the **Night Watch** collection → **Run collection** → keep the default order → **Run**. Every test should be green. The first request of each night creates a fresh session id, so you can run it as often as you like.

**Run one request by hand:** open any request and click **Send**. Its checks appear under **Test Results**. Send a night's requests in order, starting with its `SESSION_START`. Re-sending one request gives the stored reply (a duplicate), which is expected.

Notes:
- The runner sends one request at a time, so out-of-order waves are sent in seq order in Postman. Real reordering and concurrency are tested by the replay tool and `pytest`.
- In **T-002**, `seq 5` takes about 1.5 s because seq 4 is missing (gap timeout). The next request, the late seq 4, gets `STALE_SEQ`.
- The `seq 17` requests in T-001 are invalid on purpose. They don't take seq 17, so the final valid `SESSION_END` still uses it.

To rebuild the collection after editing a night file:

```bash
.venv/bin/python tools/make_postman.py
```

---

## 4. Manual curl

A helper that posts JSON from a heredoc. Rule texts contain apostrophes, so a heredoc is safer than single quotes.

```bash
send() { curl -s -w '   [HTTP %{http_code}]\n' -X POST "$URL/decide" -H 'content-type: application/json' --data-binary @-; echo; }
```

### Health

```bash
curl -s -w '   [HTTP %{http_code}]\n' "$URL/health"
```

Expected: `{"status":"ok"}   [HTTP 200]`

### Send a whole night file by hand

Sends every event of a night file in file order, one at a time, under a new session id:

```bash
.venv/bin/python -c "
import json, sys, uuid
sid = 'M-' + uuid.uuid4().hex[:6]
for d in json.load(open(sys.argv[1]))['deliveries']:
    d['event']['session_id'] = sid; print(json.dumps(d['event']))
" tests/nights/night_T001.json | while read -r e; do echo "$e" | send; done
```

### A small night step by step (`M-001`)

Start the night: one account, one rule.

```bash
send <<'EOF'
{"session_id":"M-001","seq":1,"type":"SESSION_START","ts":"2026-12-10T22:00:00+06:00","received_at":"2026-12-10T22:00:00+06:00","config":{"night_start":"2026-12-10T22:00:00+06:00","night_end":"2026-12-11T04:00:00+06:00","hold_capacity_per_hour":5,"gap_timeout_ms":1500,"accounts":[{"account_id":"A-1","customer_id":"C-1","balance":80000}],"rules":{"version":"R-1","default":{"decision":"APPROVE","reason":"NONE"},"rules":[{"id":"R-ATO-03","priority":20,"enabled":true,"text":"If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest."}]}}}
EOF
```

Two failed logins and a SIM swap (each answers ACK):

```bash
send <<'EOF'
{"session_id":"M-001","seq":2,"type":"LOGIN","ts":"2026-12-10T22:40:00+06:00","received_at":"2026-12-10T22:40:00+06:00","customer":{"id":"C-1","segment":"SALARIED","age_band":"26-35","account_age_days":1460,"last_active_days":1,"avg_monthly_out":30000,"home_geo":"Dhaka"},"device_id":"D-1","geo":"Dhaka","success":false}
EOF
```

```bash
send <<'EOF'
{"session_id":"M-001","seq":3,"type":"LOGIN","ts":"2026-12-10T23:03:00+06:00","received_at":"2026-12-10T23:03:00+06:00","customer":{"id":"C-1","segment":"SALARIED","age_band":"26-35","account_age_days":1460,"last_active_days":1,"avg_monthly_out":30000,"home_geo":"Dhaka"},"device_id":"D-1","geo":"Dhaka","success":false}
EOF
```

```bash
send <<'EOF'
{"session_id":"M-001","seq":4,"type":"SIM_SWAP","ts":"2026-12-10T23:05:00+06:00","received_at":"2026-12-10T23:05:00+06:00","customer":{"id":"C-1","segment":"SALARIED","age_band":"26-35","account_age_days":1460,"last_active_days":1,"avg_monthly_out":30000,"home_geo":"Dhaka"}}
EOF
```

The transfer. Expected: `HOLD`, `["ACCOUNT_TAKEOVER"]`, `["R-ATO-03"]`, `balance_after: 65000`, facts `f.failed_logins_45m: 2`, `f.mins_since_sim_swap: 15`.

```bash
send <<'EOF'
{"session_id":"M-001","seq":5,"type":"TRANSFER","ts":"2026-12-10T23:20:00+06:00","received_at":"2026-12-10T23:20:03+06:00","customer":{"id":"C-1","segment":"SALARIED","age_band":"26-35","account_age_days":1460,"last_active_days":1,"avg_monthly_out":30000,"home_geo":"Dhaka"},"account_id":"A-1","amount":15000,"rail":"NPSB","device_id":"D-1","geo":"Dhaka","counterparty":{"account_id":"X-771","bank":"Eastern Bank","name":"Rakib Traders","first_seen":null},"memo":"invest bonus"}
EOF
```

Send the same transfer again. Expected: exactly the same body, balance unchanged.

Change `"amount":15000` to `9999` and send again. Expected: `{"error":"PAYLOAD_MISMATCH"}   [HTTP 409]`.

Release the hold. Expected: ACK; the next money event on A-1 sees 80000 available again.

```bash
send <<'EOF'
{"session_id":"M-001","seq":6,"type":"ANALYST_VERDICT","ts":"2026-12-10T23:25:00+06:00","received_at":"2026-12-10T23:25:00+06:00","ref_seq":5,"verdict":"FRAUD"}
EOF
```

### Validation errors (each HTTP 400)

Bad JSON. Expected: `MALFORMED_JSON`

```bash
curl -s -w '   [HTTP %{http_code}]\n' -X POST "$URL/decide" -H 'content-type: application/json' -d '{bad json'
```

Unknown type. Expected: `UNKNOWN_TYPE`

```bash
send <<'EOF'
{"session_id":"M-001","seq":7,"type":"WIRE","ts":"2026-12-10T23:30:00+06:00","received_at":"2026-12-10T23:30:00+06:00"}
EOF
```

Negative amount. Expected: `INVALID_FIELD`. Remove `"amount"` entirely for `MISSING_FIELD`; use `"account_id":"A-999"` for `UNKNOWN_ACCOUNT`.

```bash
send <<'EOF'
{"session_id":"M-001","seq":7,"type":"BILL_PAY","ts":"2026-12-10T23:30:00+06:00","received_at":"2026-12-10T23:30:00+06:00","customer":{"id":"C-1","segment":"SALARIED","age_band":"26-35","account_age_days":1460,"last_active_days":1,"avg_monthly_out":30000,"home_geo":"Dhaka"},"account_id":"A-1","amount":-50,"biller_category":"GAS"}
EOF
```

Night never started. Expected: `UNKNOWN_SESSION`

```bash
send <<'EOF'
{"session_id":"NOPE","seq":2,"type":"SESSION_END","ts":"2026-12-10T22:56:00+06:00","received_at":"2026-12-10T22:56:00+06:00"}
EOF
```

### Ordering by hand (on `M-001`)

Seq 7 is next. Send seq 8 first, then seq 7 a moment later. Both answer ACK; seq 8 waits for seq 7.

```bash
send <<'EOF' &
{"session_id":"M-001","seq":8,"type":"SIM_SWAP","ts":"2026-12-10T23:32:00+06:00","received_at":"2026-12-10T23:32:00+06:00","customer":{"id":"C-1","segment":"SALARIED","age_band":"26-35","account_age_days":1460,"last_active_days":1,"avg_monthly_out":30000,"home_geo":"Dhaka"}}
EOF
sleep 0.1
send <<'EOF'
{"session_id":"M-001","seq":7,"type":"SIM_SWAP","ts":"2026-12-10T23:31:00+06:00","received_at":"2026-12-10T23:31:00+06:00","customer":{"id":"C-1","segment":"SALARIED","age_band":"26-35","account_age_days":1460,"last_active_days":1,"avg_monthly_out":30000,"home_geo":"Dhaka"}}
EOF
wait
```

Gap timeout: send seq 10 while seq 9 never arrives. Expected: ACK after about 1.5 s.

```bash
time send <<'EOF'
{"session_id":"M-001","seq":10,"type":"SESSION_END","ts":"2026-12-10T23:40:00+06:00","received_at":"2026-12-10T23:40:00+06:00"}
EOF
```

Late copy of seq 9. Expected: `{"error":"STALE_SEQ"}   [HTTP 409]`

```bash
send <<'EOF'
{"session_id":"M-001","seq":9,"type":"SIM_SWAP","ts":"2026-12-10T23:35:00+06:00","received_at":"2026-12-10T23:35:00+06:00","customer":{"id":"C-1","segment":"SALARIED","age_band":"26-35","account_age_days":1460,"last_active_days":1,"avg_monthly_out":30000,"home_geo":"Dhaka"}}
EOF
```
