"""Normalizes a rule text: quoted strings and value lists become placeholders, multi-word
phrases that contain 'and'/'or' are protected so the grouping parser can split safely."""
import re
from dataclasses import dataclass, field

STR = "⟦{}⟧"     # quoted string placeholder
LST = "⟪{}⟫"     # value list placeholder
STR_RE = re.compile(r"⟦(\d+)⟧")
LST_RE = re.compile(r"⟪(\d+)⟫")


@dataclass
class Prepared:
    text: str
    strings: list = field(default_factory=list)
    lists: list = field(default_factory=list)


_VAL = r"(?:⟦\d+⟧|-?\d+|true|false|null|[A-Z][A-Z0-9_+\-]+|\d{2}-\d{2}|60\+)"
_SEP = r"(?:\s*,\s*(?:(?i:or)\s+|(?i:and)\s+)?|\s+(?i:or)\s+|\s+(?i:and)\s+)"
_LIST_RE = re.compile(
    r"\b((?i:one|none|any)\s+(?i:of))(\s+(?i:these|the\s+following)(?:\s+(?i:values|strings|words|phrases|numbers|ones))?)?"
    r"(\s*,?\s*(?i:ignoring\s+case))?(\s*:)?\s*(" + _VAL + r"(?:" + _SEP + _VAL + r")*)"
)
_EMPTY_VALUES_RE = re.compile(
    r"\b((?:one|none|any)\s+of)\s+(?:these:?\s*)?an\s+empty\s+list(?:\s+of\s+(?:values|strings|words))?"
    r"(?:\s*,?\s*(?:which|so\s+it|and\s+that)\s+is\s+(?:never|always)\s+true)?",
    re.I,
)
_EMPTY_GROUP_RE = re.compile(
    r"\b(all|any)(?:\s+one)?\s+of\s+an\s+empty\s+list\s+of\s+conditions"
    r"(?:\s+(?:are|is)\s+(?:met|true)|\s+holds?|\s+applies|\s+apply)?"
    r"(?:\s*,?\s*(?:which|so\s+it|and\s+that)\s+is\s+(?:always|never)\s+true)?",
    re.I,
)

_KIND = {
    "cash": r"(?:an?\s+)?mfs\s+cash[\s\-]?outs?",
    "tr": r"(?:an?\s+)?transfers?",
    "card": r"(?:an?\s+)?card\s+(?:payments?|transactions?)",
    "bill": r"(?:an?\s+)?bill\s+payments?",
    "login": r"(?:an?\s+)?log[\s\-]?ins?",
}
_PROTECT = [
    (re.compile(r"\(?\s*" + _KIND["tr"] + r"\s*,\s*" + _KIND["cash"] + r"\s*,\s*" + _KIND["card"]
                + r"\s*,?\s*(?:or|and)\s+" + _KIND["bill"] + r"\s*\)?", re.I), " KIND_OUT "),
    (re.compile(r"\(?\s*" + _KIND["tr"] + r"\s+(?:or|and)\s+" + _KIND["cash"] + r"\s*\)?", re.I), " KIND_TRCASH "),
    (re.compile(r"\(?\s*" + _KIND["cash"] + r"\s+(?:or|and)\s+" + _KIND["tr"] + r"\s*\)?", re.I), " KIND_TRCASH "),
    (re.compile(r"\(?\s*" + _KIND["tr"] + r"\s+(?:or|and)\s+" + _KIND["login"] + r"\s*\)?", re.I), " KIND_TRLOGIN "),
    (re.compile(r"\(?\s*" + _KIND["login"] + r"\s+(?:or|and)\s+" + _KIND["tr"] + r"\s*\)?", re.I), " KIND_TRLOGIN "),
    (re.compile(r"\bmissing\s+or\s+null\b|\bnull\s+or\s+missing\b", re.I), "missing_or_null"),
    (re.compile(r"\bor\s+(more|less|fewer|greater|higher|lower|older|younger|above|below|over|under|later|earlier|longer)\b", re.I),
     lambda m: "or_" + m.group(1).lower()),
    (re.compile(r"\bone\s+or_more\b", re.I), "1 or_more"),
    (re.compile(r"\bor_more\s+or\s+less\b", re.I), "roughly"),
]


def _parse_list(body: str, strings: list) -> list:
    out = []
    for tok in re.findall(_VAL, body):
        m = STR_RE.fullmatch(tok)
        if m:
            out.append(strings[int(m.group(1))])
        elif re.fullmatch(r"-?\d+", tok):
            out.append(int(tok))
        elif tok == "true":
            out.append(True)
        elif tok == "false":
            out.append(False)
        elif tok == "null":
            out.append(None)
        else:
            out.append(("WORD", tok))
    return out


def prepare(raw: str) -> Prepared:
    p = Prepared(text="")
    s = raw.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')

    def grab(m):
        p.strings.append(m.group(1))
        return STR.format(len(p.strings) - 1)

    s = re.sub(r'"([^"]*)"', grab, s)
    s = re.sub(r"\s+", " ", s).strip()
    for rx, rep in _PROTECT:
        s = rx.sub(rep, s)

    def empty_values(m):
        p.lists.append([])
        return f"{m.group(1)} {LST.format(len(p.lists) - 1)}"

    s = _EMPTY_GROUP_RE.sub(lambda m: " GROUP_TRUE " if m.group(1).lower() == "all" else " GROUP_FALSE ", s)
    s = _EMPTY_VALUES_RE.sub(empty_values, s)

    def values(m):
        p.lists.append(_parse_list(m.group(5), p.strings))
        return f"{m.group(1)} {LST.format(len(p.lists) - 1)}"

    s = _LIST_RE.sub(values, s)
    s = re.sub(r",?\s*ignoring\s+case\s*,?", " ", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip()
    p.text = s
    return p
