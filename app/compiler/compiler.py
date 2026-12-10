"""Compiles a spoken ruleset into executable rules."""
import re
from dataclasses import dataclass

from app.catalog import is_known
from app.compiler.grammar import parse_condition
from app.compiler.leaf import LeafParser
from app.compiler.text import prepare

DECISION_RE = re.compile(r"\b(approve[sd]?|approving|decline[sd]?|declining|hold|holds|holding|held)\b", re.I)
_OBJ = r"(?=\s+(?:it\b|this\b|that\b|them\b|the\s+(?:payment|transaction|transfer|event|request|cash[\s\-]?out|card\s+payment|bill\s+payment)\b|as\b|for\b|with\b)|\s*[,.]?\s*$)"
DECISION_OBJ_RE = re.compile(r"\b(approve|decline|hold)\b" + _OBJ, re.I)
REASONS = [
    (r"account\s+takeover", "ACCOUNT_TAKEOVER"),
    (r"mule\s+activity|\bmule\b", "MULE_ACTIVITY"),
    (r"social\s+engineering(?:\s+scam)?", "SOCIAL_ENGINEERING_SCAM"),
    (r"card\s+testing", "CARD_TESTING"),
    (r"dormant\s+reactivation", "DORMANT_REACTIVATION"),
    (r"no\s+fraud\s+reason", "NONE"),
]
STOP_RE = re.compile(r"(?:don't|do\s+not|dont|never)\s+(?:check|evaluate|look\s+at|consider|run)\s+(?:any\s+)?(?:further|more|other|later|remaining|subsequent)", re.I)
CONTINUE_RE = re.compile(r"(?:keep|continue|carry\s+on|go\s+on)\s+(?:checking|evaluating|with)", re.I)

_OUTCOME_SPANS = [
    re.compile(r"(?:,?\s*(?:and\s+)?(?:then\s+)?)(?:you\s+should\s+|we\s+should\s+|please\s+|should\s+)?\b(?:approve|decline|hold)\b" + _OBJ +
               r"(?:\s+(?:it|this(?:\s+one)?|that|the\s+(?:payment|transaction|transfer|event|request|cash[\s\-]?out|card\s+payment|bill\s+payment)))?"
               r"(?:\s+for\s+(?:the\s+)?analysts?(?:'s?)?(?:\s+to\s+review|\s+review)?)?", re.I),
    re.compile(r"(?:,?\s*)\b(?:as\s+(?:an?\s+)?(?:account\s+takeover|mule\s+activity|social\s+engineering\s+scam|card\s+testing|dormant\s+reactivation)|with\s+no\s+fraud\s+reason)(?:\s+case)?", re.I),
    re.compile(r"(?:,?\s*(?:and\s+)?(?:also\s+)?)\bfreez\w*\s+(?:the|their|this|that)\s+account", re.I),
    re.compile(r"(?:,?\s*(?:and\s+)?(?:then\s+)?)(?:don't|do\s+not|dont|never)\s+(?:check|evaluate|look\s+at|consider|run)\s+(?:any\s+)?(?:further|more|other|later|remaining|subsequent)\s+rules?(?:\s+after\s+(?:this|that)(?:\s+one)?)?", re.I),
    re.compile(r"(?:,?\s*(?:and\s+)?)(?:keep|continue|carry\s+on|go\s+on)\s+(?:checking|evaluating|with)\s+(?:the\s+)?(?:rest|remaining|other|later|next)(?:\s+(?:of\s+the\s+)?rules?)?", re.I),
    re.compile(r"\b(?:once|when|if)\s+(?:that|this|it|the\s+rule)\s+(?:matches|applies|fires|happens|is\s+the\s+case)\s*,?", re.I),
    re.compile(r"\b(?:in\s+that\s+case|if\s+so|when\s+that\s+happens|after\s+that)\s*,?", re.I),
]
_LEAD_RE = re.compile(r"^(?:,|\s|and\b|then\b|so\b|but\b)*(?:if|when|whenever|where|in\s+case|provided\s+that|should)\b\s*,?\s*", re.I)
_TRAIL_RE = re.compile(r"(?:[\s,;:]|\bthen\b|\band\b)+$", re.I)


class CompileError(Exception):
    pass


@dataclass
class CompiledRule:
    id: str
    priority: int
    when: dict
    decision: str
    reason: str
    freeze: bool
    stop: bool


@dataclass
class CompiledRuleset:
    version: str
    default_decision: str
    default_reason: str
    rules: list          # enabled rules only, in evaluation order
    facts: list          # known fact keywords read by the enabled rules


def _outcome(text: str):
    decisions = []
    for m in DECISION_OBJ_RE.finditer(text) or ():
        w = m.group(1).lower()
        decisions.append("APPROVE" if w.startswith("approv") else "DECLINE" if w.startswith("declin") else "HOLD")
    for m in ([] if decisions else DECISION_RE.finditer(text)):
        w = m.group(1).lower()
        decisions.append("APPROVE" if w.startswith("approv") else "DECLINE" if w.startswith("declin") else "HOLD")
    if not decisions:
        raise CompileError("no decision")
    reason = "NONE"
    for rx, code in REASONS:
        if re.search(r"\b(?:as\s+(?:an?\s+)?|with\s+)" + rx, text, re.I) or re.search(rx, text, re.I):
            reason = code
            break
    freeze = bool(re.search(r"\bfreez\w*\s+(?:the|their|this|that)\s+account", text, re.I))
    stop = bool(STOP_RE.search(text)) and not CONTINUE_RE.search(text)
    return decisions[0], reason, freeze, stop


def _condition_text(text: str) -> list[str]:
    s = text
    for rx in _OUTCOME_SPANS:
        s = rx.sub(" ", s)
    sentences = re.split(r"(?<=[.!?])\s+|\.$", s)
    out = []
    for sent in sentences:
        c = sent.strip().rstrip(".!?").strip()
        c = _LEAD_RE.sub("", c)
        c = _TRAIL_RE.sub("", c).strip()
        c = re.sub(r"^\s*,\s*", "", c)
        c = re.sub(r"\s+,", ",", re.sub(r"\s+", " ", c)).strip()
        if c and re.search(r"[a-z0-9⟦⟪]", c, re.I):
            out.append(c)
    return out


def compile_text(text: str) -> tuple[dict, str, str, bool, bool]:
    prepared = prepare(text)
    decision, reason, freeze, stop = _outcome(prepared.text)
    leaf = LeafParser(prepared)
    parts = _condition_text(prepared.text)
    conds = [parse_condition(p, leaf, leaf.is_complete) for p in parts]
    when = conds[0] if len(conds) == 1 else {"all": conds}
    return when, decision, reason, freeze and decision == "DECLINE", stop


def facts_of(cond: dict, out: list):
    if "all" in cond or "any" in cond:
        for c in cond.get("all", cond.get("any", [])):
            facts_of(c, out)
    elif "not" in cond:
        facts_of(cond["not"], out)
    else:
        f = cond["fact"]
        if is_known(f) and not f.startswith("event.") and f not in out:
            out.append(f)


def compile_ruleset(ruleset: dict) -> CompiledRuleset:
    try:
        default = ruleset.get("default") or {"decision": "APPROVE", "reason": "NONE"}
        rules = []
        for r in ruleset.get("rules", []):
            if not r.get("enabled", True):
                continue
            when, decision, reason, freeze, stop = compile_text(r["text"])
            rules.append(CompiledRule(r["id"], r["priority"], when, decision, reason, freeze, stop))
        rules.sort(key=lambda r: (r.priority, r.id))
        facts = []
        for r in rules:
            facts_of(r.when, facts)
        return CompiledRuleset(ruleset.get("version", ""), default["decision"], default["reason"], rules, facts)
    except CompileError:
        raise
    except Exception as e:
        raise CompileError(str(e)) from e
