"""Evaluates a compiled ruleset against the facts of one event."""
import unicodedata
from dataclasses import dataclass, field

from app.catalog import is_known
from app.compiler.compiler import CompiledRuleset
from app.features import MISSING, FactContext

SEVERITY = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}


def _kind(v):
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, int):
        return "int"
    if isinstance(v, str):
        return "str"
    return None


def _norm(s: str) -> str:
    return unicodedata.normalize("NFC", s).lower()


def eval_leaf(fact_value, op: str, value) -> bool:
    if op == "is_missing":
        return fact_value is MISSING
    if fact_value is MISSING:
        return False
    fk = _kind(fact_value)
    if op in ("eq", "neq"):
        if fk is None or fk != _kind(value):
            return False
        return (fact_value == value) if op == "eq" else (fact_value != value)
    if op in ("gt", "gte", "lt", "lte"):
        if fk != "int" or _kind(value) != "int":
            return False
        return {"gt": fact_value > value, "gte": fact_value >= value,
                "lt": fact_value < value, "lte": fact_value <= value}[op]
    if op in ("in", "not_in"):
        if not isinstance(value, list) or fk is None:
            return False
        hit = any(_kind(v) == fk and v == fact_value for v in value)
        return hit if op == "in" else not hit
    if op == "contains_any":
        if fk != "str" or not isinstance(value, list):
            return False
        hay = _norm(fact_value)
        return any(isinstance(v, str) and _norm(v) in hay for v in value)
    return False


def eval_condition(cond: dict, ctx: FactContext) -> bool:
    if "all" in cond:
        return all(eval_condition(c, ctx) for c in cond["all"])
    if "any" in cond:
        return any(eval_condition(c, ctx) for c in cond["any"])
    if "not" in cond:
        return not eval_condition(cond["not"], ctx)
    fact = cond["fact"]
    value = ctx.get(fact) if is_known(fact) else MISSING
    return eval_leaf(value, cond["op"], cond.get("value"))


@dataclass
class RuleResult:
    decision: str
    reason_codes: list
    matched_rules: list
    freeze: bool
    facts: dict = field(default_factory=dict)


def evaluate(ruleset: CompiledRuleset | None, default: tuple[str, str], ctx: FactContext) -> RuleResult:
    if ruleset is None:
        return RuleResult(default[0], [default[1]], [], False, {})

    facts = {f: ctx.get(f) for f in ruleset.facts}
    matched = []
    for rule in ruleset.rules:
        if eval_condition(rule.when, ctx):
            matched.append(rule)
            if rule.stop:
                break

    if not matched:
        return RuleResult(ruleset.default_decision, [ruleset.default_reason], [], False, facts)

    decision = max((r.decision for r in matched), key=lambda d: SEVERITY[d])
    reasons = []
    for r in matched:
        if r.decision == decision and r.reason not in reasons:
            reasons.append(r.reason)
    if len(reasons) > 1 and "NONE" in reasons:
        reasons.remove("NONE")
    freeze = decision == "DECLINE" and any(r.decision == "DECLINE" and r.freeze for r in matched)
    return RuleResult(decision, reasons, [r.id for r in matched], freeze, facts)
