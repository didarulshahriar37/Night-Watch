import json

from app.compiler.compiler import compile_ruleset
from app.features import FactContext
from app.rules import eval_leaf, evaluate
from app.timeutil import parse_ts


def test_leaf_strict_types():
    assert eval_leaf(True, "eq", True)
    assert not eval_leaf(True, "eq", 1)
    assert not eval_leaf(1, "eq", True)
    assert not eval_leaf(7000, "eq", "7000")
    assert not eval_leaf(None, "neq", "x")
    assert not eval_leaf(None, "not_in", ["x"])
    assert eval_leaf(None, "is_missing", None)
    assert not eval_leaf("", "is_missing", None)
    assert not eval_leaf(True, "gt", 0)
    assert eval_leaf(5, "gte", 5) and not eval_leaf(5, "gt", 5)
    assert not eval_leaf(1, "in", [True, "1"])
    assert eval_leaf(1, "not_in", [True, "1"])
    assert not eval_leaf("a", "in", [])
    assert eval_leaf("a", "not_in", [])
    assert eval_leaf("Bonus INVEST", "contains_any", ["invest"])
    assert eval_leaf("abc", "contains_any", [""])
    assert not eval_leaf("abc", "contains_any", [])
    assert not eval_leaf(5, "contains_any", ["5"])
    assert eval_leaf("café", "contains_any", ["CAFÉ"])
    assert eval_leaf(2 ** 40, "gt", 2 ** 33)


def rs(*rules, default=("APPROVE", "NONE")):
    return compile_ruleset({"version": "t", "default": {"decision": default[0], "reason": default[1]},
                            "rules": [{"id": i, "priority": p, "enabled": True, "text": t} for i, p, t in rules]})


def run(ruleset, amount):
    e = {"type": "TRANSFER", "ts": "2026-12-10T22:00:00+06:00", "amount": amount, "account_id": "A-1",
         "customer": {"id": "C-1"}, "counterparty": {"account_id": "X-1", "first_seen": None}}
    c = FactContext(e, parse_ts(e["ts"]), [], [], 100000, set())
    return evaluate(ruleset, ("APPROVE", "NONE"), c)


def test_severity_and_reasons():
    r = rs(("R1", 1, "If the amount is at least 10, hold it as mule activity and keep checking the rest."),
           ("R2", 2, "If the amount is at least 20, decline it as an account takeover and freeze the account, and keep checking the rest."),
           ("R3", 3, "If the amount is at least 30, approve it with no fraud reason and keep checking the rest."))
    res = run(r, 50)
    assert res.decision == "DECLINE" and res.matched_rules == ["R1", "R2", "R3"]
    assert res.reason_codes == ["ACCOUNT_TAKEOVER"] and res.freeze
    res = run(r, 15)
    assert res.decision == "HOLD" and res.reason_codes == ["MULE_ACTIVITY"] and not res.freeze


def test_stop_and_default():
    r = rs(("R1", 1, "If the amount is at least 10, approve it with no fraud reason and don't check any further rules."),
           ("R2", 2, "If the amount is at least 5, decline it as mule activity and keep checking the rest."),
           default=("HOLD", "CARD_TESTING"))
    assert run(r, 50).matched_rules == ["R1"] and run(r, 50).decision == "APPROVE"
    assert run(r, 7).matched_rules == ["R2"]
    res = run(r, 1)
    assert res.decision == "HOLD" and res.reason_codes == ["CARD_TESTING"] and res.matched_rules == []


def test_freeze_only_from_decline_rule():
    r = rs(("R1", 1, "If the amount is at least 10, decline it as mule activity and keep checking the rest."),
           ("R2", 2, "If the amount is at least 10, decline it as mule activity, freeze the account, and keep checking the rest."))
    assert run(r, 20).freeze


def test_facts_listed_for_all_enabled_rules():
    r = rs(("R1", 1, "If the amount is at least 10, approve it with no fraud reason and don't check any further rules."),
           ("R2", 2, "If the customer's SIM was swapped 60 minutes ago or less, decline it as an account takeover and keep checking the rest."))
    res = run(r, 50)
    assert res.facts == {"f.mins_since_sim_swap": None}


def test_night0_seq6_facts():
    night = json.load(open("docs/Night_Watch_Night_0.json"))
    events = [d["event"] for d in night["deliveries"]]
    ruleset = compile_ruleset(events[4]["rules"])
    history = events[1:4]
    cur = events[5]
    c = FactContext(cur, parse_ts(cur["ts"]), history, [parse_ts(e["ts"]) for e in history], 80000, set())
    res = evaluate(ruleset, ("APPROVE", "NONE"), c)
    expected = night["deliveries"][5]["body"]
    assert res.facts == expected["facts"]
    assert res.decision == expected["decision"]
    assert res.reason_codes == expected["reason_codes"]
    assert res.matched_rules == expected["matched_rules"]


def test_reasons_only_from_winning_decision_and_none_dropped():
    r = rs(("R1", 1, "If the amount is at least 10, hold it as mule activity and keep checking the rest."),
           ("R2", 2, "If the amount is at least 10, hold it with no fraud reason and keep checking the rest."),
           ("R3", 3, "If the amount is at least 10, hold it as card testing and keep checking the rest."),
           ("R4", 4, "If the amount is at least 10, approve it as an account takeover and keep checking the rest."),
           ("R5", 5, "If the amount is at least 10, hold it as mule activity and keep checking the rest."))
    res = run(r, 50)
    assert res.decision == "HOLD"
    assert res.reason_codes == ["MULE_ACTIVITY", "CARD_TESTING"]
    assert res.matched_rules == ["R1", "R2", "R3", "R4", "R5"]


def test_only_none_reason_kept():
    r = rs(("R1", 1, "If the amount is at least 10, decline it with no fraud reason and keep checking the rest."),
           ("R2", 2, "If the amount is at least 10, hold it as mule activity and keep checking the rest."))
    res = run(r, 50)
    assert (res.decision, res.reason_codes) == ("DECLINE", ["NONE"])
