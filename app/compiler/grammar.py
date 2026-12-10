"""Splits a condition sentence into all / any / not groups and leaves."""
import re

_FILLER_START = re.compile(
    r"^(?:,|\s|and\b|also\b|plus\b|then\b|that\b|on\s+top\s+of\s+(?:both\s+of\s+|all\s+of\s+)?(?:those|these|that|this|them|it)(?:\s+(?:two|three|four|five|things|conditions))*\b"
    r"|in\s+addition(?:\s+to\s+(?:that|those|this|both))?\b|additionally\b|as\s+well\s+as\b|at\s+the\s+same\s+time\b"
    r"|besides(?:\s+that)?\b|moreover\b|furthermore\b|on\s+top\s+of\s+that\b)+",
    re.I,
)
_NOT_RE = re.compile(r"^(?:it(?:'s|\s+is)\s+not\s+(?:the\s+case|true)|it\s+isn't\s+(?:the\s+case|true))\s+that\s+(.*)$", re.I)
_NUM_WORDS = r"(?:two|three|four|five|six|seven|eight|nine|ten|\d+)"
_ALL_RE = re.compile(
    r"^(?:(?:all|each|every\s+one)(?:\s+" + _NUM_WORDS + r")?\s+of\s+(?:these|the\s+following|the\s+next)(?:\s+" + _NUM_WORDS + r")?(?:\s+(?:things|conditions|checks))?"
    r"|" + _NUM_WORDS + r"\s+(?:things|conditions|checks)|the\s+following(?:\s+" + _NUM_WORDS + r")?(?:\s+things|\s+conditions)?)"
    r"[^:]*:\s*(.*)$",
    re.I,
)
_ANY_RE = re.compile(
    r"^(?:any(?:\s+one)?|at\s+least\s+one|1\s+or_more|either\s+one|one)\s+of\s+(?:these|the\s+following|the\s+next)(?:\s+" + _NUM_WORDS + r")?(?:\s+(?:things|conditions|checks))?[^:]*:\s*(.*)$",
    re.I,
)
_NONE_RE = re.compile(
    r"^none\s+of\s+(?:these|the\s+following)(?:\s+" + _NUM_WORDS + r")?(?:\s+(?:things|conditions|checks))?[^:]*:\s*(.*)$",
    re.I,
)

_TOKEN_RE = re.compile(r",|[^\s,]+")


def clean(s: str) -> str:
    s = s.strip()
    while True:
        new = _FILLER_START.sub("", s).strip()
        new = re.sub(r"[\s,.;]+$", "", new)
        if new == s:
            return s
        s = new


def _tokens(s: str) -> list[str]:
    return _TOKEN_RE.findall(s)


def _split(s: str, words: set[str], allow_comma: bool) -> list[str]:
    """Split at depth-0 connectives. 'both' waits for 'and', 'either' for 'or', 'neither' for 'nor'."""
    toks = _tokens(s)
    parts, cur, expect = [], [], []
    for i, t in enumerate(toks):
        lw = t.lower()
        nxt = toks[i + 1].lower() if i + 1 < len(toks) else ""
        if lw == "both" and nxt != "of":
            expect.append("and")
        elif lw == "either" and nxt != "of":
            expect.append("or")
        elif lw == "neither":
            expect.append("nor")
        elif expect and lw == expect[-1]:
            expect.pop()
            cur.append(t)
            continue
        if not expect and (lw in words or (allow_comma and t == ",")):
            parts.append(" ".join(cur))
            cur = []
            continue
        cur.append(t)
    parts.append(" ".join(cur))
    return [p.replace(" ,", ",") for p in parts]


def _join_incomplete(parts: list[str], is_complete) -> list[str]:
    out = []
    for p in parts:
        p = clean(p)
        if not p:
            continue
        if out and not is_complete(out[-1]):
            out[-1] = out[-1] + ", " + p
        else:
            out.append(p)
    if len(out) > 1 and not is_complete(out[-1]):
        last = out.pop()
        out[-1] = out[-1] + ", " + last
    return out


def parse_condition(s: str, leaf, is_complete):
    s = clean(s)
    if not s:
        return {"all": []}
    if s == "GROUP_TRUE":
        return {"all": []}
    if s == "GROUP_FALSE":
        return {"any": []}

    m = _NOT_RE.match(s)
    if m:
        return {"not": parse_condition(m.group(1), leaf, is_complete)}
    m = _NONE_RE.match(s)
    if m:
        return {"not": {"any": _list(m.group(1), leaf, is_complete)}}
    m = _ANY_RE.match(s)
    if m:
        return {"any": _list(m.group(1), leaf, is_complete)}
    m = _ALL_RE.match(s)
    if m:
        return {"all": _list(m.group(1), leaf, is_complete)}

    # Top-level connectives first, so "A, and both B and C" splits at the outer "and".
    and_parts = _join_incomplete(_split(s, {"and"}, allow_comma=False), is_complete)
    or_parts = _join_incomplete(_split(s, {"or"}, allow_comma=False), is_complete)
    if len(and_parts) > 1 and len(or_parts) == 1:
        return {"all": _expand(and_parts, leaf, is_complete)}
    if len(or_parts) > 1 and len(and_parts) == 1:
        return {"any": _expand(or_parts, leaf, is_complete)}

    first = s.split(" ", 1)[0].lower()
    rest = s.split(" ", 1)[1] if " " in s else ""
    if first == "both":
        parts = _join_incomplete(_split(rest, {"and"}, allow_comma=False), is_complete)
        return {"all": [parse_condition(p, leaf, is_complete) for p in parts]}
    if first == "either":
        parts = _join_incomplete(_split(rest, {"or"}, allow_comma=False), is_complete)
        return {"any": [parse_condition(p, leaf, is_complete) for p in parts]}
    if first == "neither":
        parts = _join_incomplete(_split(rest, {"nor"}, allow_comma=False), is_complete)
        return {"not": {"any": [parse_condition(p, leaf, is_complete) for p in parts]}}

    comma_parts = _join_incomplete(_split(s, set(), allow_comma=True), is_complete)
    if len(comma_parts) > 1:
        return {"all": _expand(comma_parts, leaf, is_complete)}
    return leaf(s)


def _expand(parts, leaf, is_complete):
    return [parse_condition(p, leaf, is_complete) for p in parts]


def _list(body: str, leaf, is_complete):
    """A spoken list: 'A, B, and C' / 'A; B; C' / 'A, B or C'."""
    parts = _split(body.replace(";", ","), {"and", "or"}, allow_comma=True)
    parts = _join_incomplete(parts, is_complete)
    return [parse_condition(p, leaf, is_complete) for p in parts]
