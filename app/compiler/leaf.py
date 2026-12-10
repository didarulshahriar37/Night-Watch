"""Turns one leaf phrase ('the amount is 50000 Taka or more') into {fact, op, value}."""
import re

from app.catalog import (BILL, CARD, CASHOUT, DEVCHG, FEATURES, LOGIN, OUT, RESET, SIM, TRANSFER)
from app.compiler.text import LST_RE, STR_RE, Prepared

I = re.I

# ---------- enum vocab ----------
SEGMENTS = {"student": "STUDENT", "students": "STUDENT", "salaried": "SALARIED", "business": "BUSINESS",
            "elderly": "ELDERLY", "expat family": "EXPAT_FAMILY", "expat_family": "EXPAT_FAMILY",
            "expat families": "EXPAT_FAMILY", "expat": "EXPAT_FAMILY", "general": "GENERAL"}
RAILS = {"npsb": "NPSB", "beftn": "BEFTN", "rtgs": "RTGS", "internal": "INTERNAL"}
ENTRY = {"online": "ONLINE", "pos": "POS", "point of sale": "POS", "point-of-sale": "POS", "in person": "POS"}
VERDICTS = {"fraud": "FRAUD", "legit": "LEGIT", "legitimate": "LEGIT"}
AGE = {"18-25": "18-25", "26-35": "26-35", "36-45": "36-45", "46-59": "46-59", "60+": "60+"}
TYPES = {
    "login": "LOGIN", "log in": "LOGIN", "sim swap": "SIM_SWAP", "password reset": "PASSWORD_RESET",
    "device change": "DEVICE_CHANGE", "beneficiary add": "BENEFICIARY_ADD", "transfer": "TRANSFER",
    "mfs cash-out": "MFS_CASHOUT", "mfs cashout": "MFS_CASHOUT", "mfs cash out": "MFS_CASHOUT",
    "cash-out": "MFS_CASHOUT", "card payment": "CARD_TXN", "bill payment": "BILL_PAY",
    "salary credit": "SALARY_CREDIT", "incoming remittance": "REMITTANCE_IN", "remittance": "REMITTANCE_IN",
    "analyst verdict": "ANALYST_VERDICT", "session start": "SESSION_START", "session end": "SESSION_END",
    "rules update": "RULES_UPDATE",
}
TYPE_CODES = {"LOGIN", "SIM_SWAP", "PASSWORD_RESET", "DEVICE_CHANGE", "BENEFICIARY_ADD", "TRANSFER", "MFS_CASHOUT",
              "CARD_TXN", "BILL_PAY", "SALARY_CREDIT", "REMITTANCE_IN", "ANALYST_VERDICT", "SESSION_START",
              "SESSION_END", "RULES_UPDATE"}
ENUMS = {
    "event.customer.segment": SEGMENTS, "event.rail": RAILS, "event.entry_mode": ENTRY,
    "event.verdict": VERDICTS, "event.customer.age_band": AGE, "event.type": TYPES,
}
ENUM_CODES = {
    "event.customer.segment": set(SEGMENTS.values()), "event.rail": set(RAILS.values()),
    "event.entry_mode": set(ENTRY.values()), "event.verdict": set(VERDICTS.values()),
    "event.customer.age_band": set(AGE.values()), "event.type": TYPE_CODES,
}


def _strip_article(w: str) -> str:
    return re.sub(r"^(?:an?|the)\s+", "", w.strip(), flags=I).strip()


def enum_lookup(fact: str | None, word: str):
    """Map a plain word to an enum value. Returns (fact, value) or None."""
    w = _strip_article(word).lower().rstrip("s") if fact != "event.customer.age_band" else word.strip().lower()
    w_full = _strip_article(word).lower()
    facts = [fact] if fact in ENUMS else list(ENUMS)
    for f in facts:
        table = ENUMS[f]
        for cand in (w_full, w, w_full.rstrip("s")):
            if cand in table:
                return f, table[cand]
        up = word.strip().upper()
        if up in ENUM_CODES[f]:
            return f, up
    return None


# ---------- regexes ----------
WINDOW_RES = [
    re.compile(r"\b(?:in|within|during|over|across|from)?\s*the\s+(?:last\s+|past\s+|previous\s+|preceding\s+)?(\d+)\s+minutes?\s+"
               r"(?:right\s+|just\s+|immediately\s+)?(?:before|prior\s+to|preceding|leading\s+up\s+to|up\s+to)\s+(?:this|the\s+current|the|it)"
               r"(?:\s+(?:one|event|transaction|payment|transfer|cash[\s\-]?out|login|card\s+payment|bill\s+payment|request|attempt|withdrawal))?\b", I),
    re.compile(r"\b(?:in|within|during|over)\s+the\s+(?:last|past|previous|preceding)\s+(\d+)\s+minutes?\b", I),
    re.compile(r"\b(?:in|within)\s+(\d+)\s+minutes?\s+(?:before|prior\s+to)\s+(?:this|it)(?:\s+one)?\b", I),
]
INC_RE = re.compile(
    r"\(?\s*,?\s*(?:including|counting|plus|together\s+with|along\s+with|as\s+well\s+as)\s+(?:this|the\s+current|the\s+present)\s+(?:one|event|transfer|payment|transaction|cash[\s\-]?out|card\s+payment|bill\s+payment)(?:\s+itself)?\s*\)?"
    r"|\(?\s*,?\s*(?:with\s+)?(?:this|the\s+current)\s+(?:one|event|transfer|payment|transaction|cash[\s\-]?out|card\s+payment)(?:\s+itself)?\s+(?:included|counted|counting|counts(?:\s+too)?|too|as\s+well)\s*\)?", I)
EXC_RE = re.compile(
    r"\(?\s*,?\s*(?:not\s+(?:counting|including)|excluding|without(?:\s+counting)?|apart\s+from|other\s+than|leaving\s+out|except(?:\s+for)?)\s+(?:this|the\s+current)\s+(?:one|event|transfer|payment|transaction|cash[\s\-]?out|card\s+payment)(?:\s+itself)?\s*\)?", I)

_FILL = r"(?P<f>(?:\s+(?!or_)[a-z'%\-]+){0,4}?)"
NUM_OPS = [  # (op, regex) in priority order
    ("gte", re.compile(r"\b(?:at\s+least|no\s+less\s+than|not\s+less\s+than|no\s+fewer\s+than|not\s+fewer\s+than|a\s+minimum\s+of|no\s+earlier\s+than)\s+(?:the\s+(?:number|integer|value)\s+)?(?P<n>-?\d+)", I)),
    ("lte", re.compile(r"\b(?:no\s+more\s+than|not\s+more\s+than|at\s+most|no\s+greater\s+than|not\s+greater\s+than|a\s+maximum\s+of|no\s+later\s+than|no\s+longer\s+than)\s+(?:the\s+(?:number|integer|value)\s+)?(?P<n>-?\d+)", I)),
    ("gte", re.compile(r"(?<![\w\-])(?:the\s+(?:number|integer|value)\s+)?(?P<n>-?\d+)" + _FILL + r"\s+or_(?:more|greater|higher|above|over|older|later|longer)\b", I)),
    ("lte", re.compile(r"(?<![\w\-])(?:the\s+(?:number|integer|value)\s+)?(?P<n>-?\d+)" + _FILL + r"\s+or_(?:less|fewer|lower|below|under|younger|earlier)\b", I)),
    ("gt", re.compile(r"\b(?:more\s+than|greater\s+than|higher\s+than|larger\s+than|bigger\s+than|longer\s+than|later\s+than|exceeds|exceeding|exceed|above|over)\s+(?:the\s+(?:number|integer|value)\s+)?(?P<n>-?\d+)", I)),
    ("lt", re.compile(r"\b(?:less\s+than|fewer\s+than|lower\s+than|smaller\s+than|shorter\s+than|earlier\s+than|below|under)\s+(?:the\s+(?:number|integer|value)\s+)?(?P<n>-?\d+)", I)),
]

MISSING_RE = re.compile(r"\b(?:is|are|was|were)\s+(?:either\s+)?(?:missing_or_null|missing|null|absent|not\s+set|not\s+present|not\s+given)\b|\bhas\s+no\s+value\b", I)
PRESENT_RE = re.compile(r"\b(?:is|are|was)\s+(?:not\s+missing|present|set|given)\b|\bexists\b|\bisn't\s+missing\b", I)
CONTAINS_RE = re.compile(r"\b(?:contains?|containing|includes?|including|mentions?|has|have)\s+(?:any|one)\s+of\s+(?P<v>⟪\d+⟫|⟦\d+⟧)", I)
NOTIN_RE = re.compile(r"\b(?:(?:is|are|was)\s+)?(?:none\s+of|not\s+(?:one|any)\s+of|(?:is|are)\s+not\s+(?:one|any)\s+of)\s+(?P<v>⟪\d+⟫)", I)
IN_RE = re.compile(r"\b(?:(?:is|are|was)\s+)?(?:one|any)\s+of\s+(?P<v>⟪\d+⟫)", I)
NEQ_RE = re.compile(r"\b(?:is|was|are)\s+(?:not\s+equal\s+to|something\s+other\s+than|anything\s+other\s+than|anything\s+but|other\s+than|different\s+from|not)\s+|\b(?:does\s+not|doesn't|do\s+not|don't)\s+equal\s+|\b(?:isn't|wasn't|aren't)\s+(?:equal\s+to\s+)?", I)
EQ_RE = re.compile(r"\b(?:is\s+equal\s+to|is\s+exactly|equals|equal\s+to|is\s+set\s+to|is|was|are|=)\s+", I)


class LeafParser:
    def __init__(self, prepared: Prepared):
        self.p = prepared

    # ---------- values ----------
    def value(self, v: str):
        """Parse a spoken value. Returns (ok, value, is_word)."""
        v = v.strip().rstrip(".,;").strip()
        m = re.fullmatch(r"(?:the\s+(?:string|text|word|value)\s+)?⟦(\d+)⟧", v, I)
        if m:
            return True, self.p.strings[int(m.group(1))], False
        m = re.fullmatch(r"(?:the\s+(?:number|integer|value)\s+)?(-?\d+)(?:\s+(?:taka|tk|minutes?|days?|times?|percent))?", v, I)
        if m:
            return True, int(m.group(1)), False
        m = re.fullmatch(r"(?:the\s+(?:boolean|value)\s+)?(true|false)", v, I)
        if m:
            return True, m.group(1).lower() == "true", False
        if re.fullmatch(r"(?:the\s+value\s+)?null", v, I):
            return True, None, False
        if re.fullmatch(r"[A-Za-z0-9_+\-]+(?:[\s\-][A-Za-z]+){0,2}", v) and len(v) < 30:
            return True, v, True
        return False, None, False

    def list_value(self, token: str, fact: str | None):
        if token.startswith("⟦"):
            return [self.p.strings[int(STR_RE.fullmatch(token).group(1))]]
        vals = self.p.lists[int(LST_RE.fullmatch(token).group(1))]
        out = []
        for v in vals:
            if isinstance(v, tuple):
                hit = enum_lookup(fact, v[1])
                out.append(hit[1] if hit and (fact is None or hit[0] == fact) else v[1])
            else:
                out.append(v)
        return out

    # ---------- operator detection ----------
    def _numeric(self, t: str):
        found = []
        taken = []
        for op, rx in NUM_OPS:
            for m in rx.finditer(t):
                if any(m.start() < e and s < m.end() for s, e in taken):
                    continue
                taken.append((m.start(), m.end()))
                found.append((op, int(m.group("n")), m))
        found.sort(key=lambda x: x[2].start())
        return found

    def find_op(self, t: str):
        """Returns (op, value, residual, filters) or None."""
        m = re.search(r"\baged?\s+60\s*(?:or_(?:more|older|over|above)|\+|and\s+(?:over|above|older))|\b60\s+or_(?:older|over)\b", t, I)
        if m:
            return "eq", "60+", "the age band", set()
        m = MISSING_RE.search(t)
        if m:
            return "is_missing", None, t[:m.start()] + t[m.end():], set()
        m = PRESENT_RE.search(t)
        if m:
            return "present", None, t[:m.start()] + t[m.end():], set()
        m = CONTAINS_RE.search(t)
        if m:
            return "contains_any", m.group("v"), t[:m.start()] + t[m.end():], set()
        m = NOTIN_RE.search(t)
        if m:
            return "not_in", m.group("v"), t[:m.start()] + t[m.end():], set()
        m = IN_RE.search(t)
        if m:
            return "in", m.group("v"), t[:m.start()] + t[m.end():], set()

        nums = self._numeric(t)
        filters = set()
        if len(nums) > 1:
            keep = []
            for op, n, m in nums:
                if op in ("gte", "gt") and n == 10000:
                    filters.add("big")
                elif op in ("lte", "lt") and n == 100:
                    filters.add("small")
                else:
                    keep.append((op, n, m))
            if keep and len(keep) < len(nums):
                for op, n, m in nums:
                    if (op, n, m) not in keep:
                        t = t[:m.start()] + " " * (m.end() - m.start()) + t[m.end():]
                nums = keep
        if nums:
            op, n, m = nums[-1] if len(nums) > 1 else nums[0]
            filler = m.groupdict().get("f") or ""
            return op, n, t[:m.start()] + " " + filler + " " + t[m.end():], filters

        for rx, op in ((NEQ_RE, "neq"), (EQ_RE, "eq")):
            for m in reversed(list(rx.finditer(t))):
                ok, val, is_word = self.value(t[m.end():])
                if ok and is_word and not (enum_lookup(None, val) or re.fullmatch(r"[A-Z0-9_+\-]+", val)):
                    continue
                if ok:
                    return op, (val, is_word), t[:m.start()], set()
        return None

    def is_complete(self, s: str) -> bool:
        return self.find_op(s) is not None or self._statement(s) is not None

    # ---------- statements without an operator ----------
    def _statement(self, t: str):
        lt = t.lower()
        neg = bool(re.search(r"\b(?:not|isn't|wasn't|hasn't|haven't|never|no)\b", lt))
        if re.search(r"never\s+(?:been\s+)?(?:paid|sent\s+(?:money\s+)?to|transferred\s+to|used)|new\s+payee|payee\s+(?:is\s+)?new|first\s+time\s+(?:paying|sending|they)|"
                     r"(?:hasn't|has\s+not|haven't|have\s+not|had\s+not|hadn't)\s+(?:ever\s+)?paid", lt):
            return "counterparty.is_new", "eq", True
        if re.search(r"(?:already|previously)\s+paid|paid\s+(?:them|this\s+payee|the\s+payee)\s+before|known\s+payee|payee\s+(?:is\s+)?not\s+new|isn't\s+new", lt):
            return "counterparty.is_new", "eq", False
        if re.search(r"confirmed\s+(?:as\s+)?(?:a\s+)?fraud|known\s+fraudster|confirmed\s+fraudster|fraudster", lt):
            return "counterparty.confirmed_fraud", "eq", not neg
        if re.search(r"(?:home|usual)\s+(?:city|district|area|location|geo|place|town)", lt) and not re.search(r"⟦", lt):
            away = re.search(r"outside|away\s+from|not\s+(?:in|from|at)|other\s+than|different\s+from|elsewhere", lt)
            return "txn.geo_is_home", "eq", not away
        m = re.search(r"(?:sent|made|goes|going|paid|happens?|travel\w*)\s+(?:by|over|via|through|on|using)\s+(?:the\s+)?(npsb|beftn|rtgs|internal)", lt)
        if m:
            return "event.rail", "neq" if neg else "eq", RAILS[m.group(1)]
        m = re.search(r"\b(npsb|beftn|rtgs|internal)\s+transfer", lt)
        if m:
            return "event.rail", "neq" if neg else "eq", RAILS[m.group(1)]
        if re.search(r"\bonline\b", lt):
            return "event.entry_mode", "neq" if neg else "eq", "ONLINE"
        if re.search(r"point[\s\-]of[\s\-]sale|\bpos\b|in\s+person", lt):
            return "event.entry_mode", "neq" if neg else "eq", "POS"
        m = re.search(r"\b(18-25|26-35|36-45|46-59|60\+)\b", lt)
        if m:
            return "event.customer.age_band", "neq" if neg else "eq", m.group(1)
        m = re.search(r"\b(students?|salaried|business|elderly|expat\s+famil(?:y|ies)|general)\b", lt)
        if m and re.search(r"customer|segment|client|account\s+holder|person|\bthey\b", lt):
            return "event.customer.segment", "neq" if neg else "eq", enum_lookup("event.customer.segment", m.group(1))[1]
        if re.search(r"login\s+(?:attempt\s+)?(?:failed|was\s+unsuccessful|did\s+not\s+work)", lt):
            return "event.success", "eq", False
        if re.search(r"login\s+(?:attempt\s+)?(?:succeeded|worked|was\s+successful)", lt):
            return "event.success", "eq", True
        m = re.search(r"\b(?:it|this|the\s+event)(?:'s|\s+is|\s+was)\s+(?:not\s+)?(?:an?\s+)?(sim\s+swap|password\s+reset|device\s+change|beneficiary\s+add|"
                      r"transfer|mfs\s+cash[\s\-]?out|cash[\s\-]?out|card\s+payment|bill\s+payment|login|salary\s+credit|incoming\s+remittance|remittance)\b", lt)
        if m:
            code = TYPES.get(re.sub(r"cash\s+out|cashout", "cash-out", m.group(1)), None) or TYPES.get(m.group(1))
            if code:
                return "event.type", "neq" if neg else "eq", code
        return None

    # ---------- fact resolution ----------
    def resolve(self, phrase: str, ctx: str, window, inc, filters, op):
        ph = " " + phrase.lower() + " "
        cx = ctx.lower()
        latest = re.search(r"\b(?:latest|last|most\s+recent|previous|earlier|prior|preceding)\b", ph)

        if re.search(r"beneficiar|(?:saved|added)\s+(?:this|the|that)\s+payee", ph):
            if re.search(r"\bbank\b", ph):
                return "event.beneficiary.bank"
            if re.search(r"\bname\b", ph):
                return "event.beneficiary.name"
            if re.search(r"minute|ago|since|passed|elapsed|how\s+long", ph) or op in ("gt", "gte", "lt", "lte"):
                return "counterparty.mins_since_beneficiary_add"
            if re.search(r"account", ph):
                return "event.beneficiary.account_id"
            return "counterparty.mins_since_beneficiary_add"
        if re.search(r"first\s+(?:paid|sent|payment|transfer|paying)|first[_\s]seen|first\s+time\s+.*paid", ph):
            if op in ("gt", "gte", "lt", "lte") or re.search(r"\bdays?\b", ph):
                return "counterparty.first_seen_days"
            return "event.counterparty.first_seen"

        kinds = self._kinds(ph)
        agg = self._agg(ph, latest, window)
        if agg:
            key = self._key(ph)
            if not kinds and key == "payee":
                kinds = {TRANSFER}
            if not kinds and agg == "last" and re.search(r"memo|note|message", ph):
                kinds = {TRANSFER}
            filt = self._filter(cx, filters, kinds, agg)
            return self._match_feature(agg, frozenset(kinds), window, filt, inc, key, ph)
        return self._event_fact(ph, op)

    def _kinds(self, ph: str) -> set:
        k = set()
        if "kind_out" in ph or re.search(r"outgoing\s+(?:payments?|transactions?)|payments?\s+out\b|money\s+out\b", ph):
            k |= OUT
        if "kind_trcash" in ph:
            k |= {TRANSFER, CASHOUT}
        if "kind_trlogin" in ph:
            k |= {TRANSFER, LOGIN}
        if k:
            return k
        if re.search(r"\btransfer", ph):
            k.add(TRANSFER)
        if re.search(r"cash[\s\-]?outs?|cashouts?|\bmfs\b|withdraw", ph):
            k.add(CASHOUT)
        if re.search(r"\bcard\b", ph):
            k.add(CARD)
        if re.search(r"\bbills?\b", ph):
            k.add(BILL)
        if re.search(r"log(?:ged)?[\s\-]?ins?\b|\blog\s+in\b|sign(?:ed)?[\s\-]?ins?\b|\blogin", ph):
            k.add(LOGIN)
        if re.search(r"\bsim\b", ph):
            k.add(SIM)
        if re.search(r"password|\breset", ph):
            k.add(RESET)
        if re.search(r"device\s+change|changed\s+(?:their\s+|the\s+|his\s+|her\s+)?(?:phone|device)|(?:moved|switched)\b.*\bdevice|device\s+(?:was\s+)?(?:changed|switched)|new\s+device", ph):
            k.add(DEVCHG)
        return k

    def _agg(self, ph, latest, window):
        if re.search(r"\bmemo|\bnote\b|\bmessage\b", ph) and latest:
            return "last"
        if latest and re.search(r"\bmethod\b|how\s+(?:the|their)\s+password\s+was\s+reset|how\s+.*reset", ph) and not re.search(r"minute|ago|since", ph):
            return "last"
        if latest and re.search(r"new\s+device|device\s+(?:they|the\s+customer)\s+(?:moved|switched|changed)\s+to|device\s+after|moved\s+to", ph) and not re.search(r"minute|ago|since", ph):
            return "last"
        if window is None and re.search(r"\bmin(?:ute)?s?\b|\bhow\s+long\b", ph) and re.search(r"\b(?:since|ago|passed|elapsed|gone\s+by|after)\b", ph):
            return "since"
        if window is None:
            return None
        if re.search(r"\b(?:largest|biggest|highest|maximum|max|single\s+largest|top)\b", ph):
            return "max"
        if re.search(r"\b(?:different|distinct|unique|separate)\b", ph):
            return "distinct"
        if re.search(r"\b(?:total|sum|combined|added\s+up|add\s+up|in\s+total|altogether|together|summed|worth)\b", ph):
            return "sum"
        return "count"

    def _key(self, ph):
        if re.search(r"payee|recipient|counterparty|receiving\s+account|beneficiary\s+account|sent\s+(?:money\s+)?to\s+(?:this|the|that)", ph):
            return "payee"
        if re.search(r"\bcard\b", ph):
            return "card"
        if re.search(r"\bdevice\b|\bphone\b", ph):
            return "device"
        if re.search(r"\baccount\b", ph):
            return "account"
        return "customer"

    def _filter(self, cx, filters, kinds, agg):
        if "big" in filters:
            return "big"
        if "small" in filters:
            return "small"
        if kinds == {LOGIN}:
            if re.search(r"fail|unsuccessful|wrong\s+password|did\s+not\s+(?:succeed|work)|didn't\s+(?:succeed|work)|incorrect|bad\s+password", cx):
                return "fail"
            if re.search(r"success|succeeded|worked", cx):
                return "success"
        if agg == "sum" and kinds == {TRANSFER} and re.search(r"never\s+(?:been\s+)?paid|new\s+payees?|first[_\s]seen|first\s+time|not\s+paid\s+before|had\s+never|never\s+sent", cx):
            return "newpayee"
        return None

    def _match_feature(self, agg, kinds, window, filt, inc, key, ph):
        cands = [n for n, f in FEATURES.items()
                 if f.agg == agg and f.kinds == kinds and f.window == window and f.filter == filt]
        if agg == "last" and len(cands) > 1:
            field = "memo" if re.search(r"memo|note|message", ph) else ("method" if "method" in ph or "reset" in ph else "new_device_id")
            cands = [n for n in cands if FEATURES[n].field == field]
        if len(cands) > 1:
            exact = [n for n in cands if FEATURES[n].include_current == inc]
            cands = exact or cands
        if len(cands) > 1:
            keyed = [n for n in cands if FEATURES[n].key == key]
            cands = keyed or cands
        if cands:
            return sorted(cands)[0]
        return "unknown:" + re.sub(r"\s+", " ", ph).strip()

    EVENT_PATTERNS = [
        (r"percent|percentage|%|\bpct\b|times\s+(?:their|the)\s+(?:usual|average|monthly)", "txn.amount_pct_of_monthly_avg"),
        (r"average\s+monthly|monthly\s+average|avg\s+monthly|monthly\s+outgoing|usually\s+sends?.*month|per\s+month|a\s+month", "event.customer.avg_monthly_out"),
        (r"balance|could\s+still\s+spend|can\s+still\s+spend|still\s+(?:has|have)\s+to\s+spend|available\s+(?:funds|money|amount)|spendable|left\s+to\s+spend", "account.balance"),
        (r"\bhour\b|o'clock|\bclock\b|time\s+of\s+day", "txn.hour"),
        (r"segment|customer\s+type|kind\s+of\s+customer|type\s+of\s+customer", "event.customer.segment"),
        (r"age\s+band|age\s+group|age\s+bracket|age\s+range|\baged?\b|how\s+old\s+the\s+customer", "event.customer.age_band"),
        (r"account\s+(?:was\s+)?opened|account\s+age|age\s+of\s+(?:the|their|this)\s+account|account\s+is\s+\S*\s*days?\s+old|account\s+has\s+(?:existed|been\s+open)|days?\s+old|\bopened\b|since\s+(?:the\s+)?(?:account\s+)?open", "event.customer.account_age_days"),
        (r"last\s+active|inactive|activity|dormant|was\s+last\s+(?:seen|active)|active\s+before|been\s+active", "event.customer.last_active_days"),
        (r"home\s+(?:city|district|area|geo|location|town|place)|usual\s+(?:city|district|area|location|place|town)", "event.customer.home_geo"),
        (r"\brail\b|sent\s+(?:by|over|via|through)|payment\s+(?:rail|network|system)|network", "event.rail"),
        (r"\bmemo|\bnote\b|\bmessage\b|narration|description|reference\s+text|wrote|written", "event.memo"),
        (r"(?:payee|recipient|counterparty|receiver)'?s?\s+bank|bank\s+of\s+the\s+(?:payee|recipient)|receiving\s+bank|\bbank\b", "event.counterparty.bank"),
        (r"(?:payee|recipient|counterparty|receiver)'?s?\s+name|name\s+of\s+the\s+(?:payee|recipient)|(?:payee|recipient)\s+(?:is\s+)?(?:called|named)|\bname\b", "event.counterparty.name"),
        (r"(?:payee|recipient|counterparty|receiver)'?s?\s+account|account\s+(?:being\s+paid|receiving)|payee\s+account|paid\s+into|sent\s+to\s+account", "event.counterparty.account_id"),
        (r"\bagent\b", "event.agent_id"),
        (r"merchant'?s?\s+(?:category|type|kind)|merchant\s+sells|(?:kind|type|category)\s+of\s+(?:the\s+)?merchant|merchant\s+category|sells|what\s+the\s+merchant", "event.merchant.category"),
        (r"merchant'?s?\s+country|country\s+of\s+(?:the\s+)?merchant|merchant\s+(?:is\s+)?(?:based|located)|merchant\s+.*country", "event.merchant.country"),
        (r"merchant", "event.merchant.id"),
        (r"entry\s+mode|how\s+the\s+card\s+was\s+(?:used|presented|entered)|online|point\s+of\s+sale", "event.entry_mode"),
        (r"\bcard\b", "event.card_id"),
        (r"biller|(?:kind|type|sort|category)\s+of\s+bill|bill\s+(?:category|type|kind)", "event.biller_category"),
        (r"salary|employer|who\s+paid|payer\s+of\s+the\s+salary|source\s+of\s+(?:the\s+)?salary", "event.source"),
        (r"remittance|source\s+country|came\s+from|sent\s+from|\bcountry\b|origin", "event.source_country"),
        (r"verdict", "event.verdict"),
        (r"ref(?:erenced)?[\s_]seq|refers\s+to|sequence\s+number", "event.ref_seq"),
        (r"old\s+device|previous\s+device|device\s+before|former\s+device", "event.old_device_id"),
        (r"new\s+device|device\s+after", "event.new_device_id"),
        (r"method|how\s+(?:the|their)\s+password\s+was\s+reset", "event.method"),
        (r"success|succeeded|worked", "event.success"),
        (r"\bdevice\b|\bphone\b", "event.device_id"),
        (r"customer'?s?\s+id|customer\s+id|customer\s+identifier|which\s+customer|customer\s+number", "event.customer.id"),
        (r"account\s+id|own\s+account|account\s+number|which\s+account|source\s+account|from\s+account|sending\s+account|\baccount\b", "event.account_id"),
        (r"\bgeo\b|\bcity\b|district|location|\bwhere\b|\bplace\b|made\s+from|made\s+in|\bfrom\b", "event.geo"),
        (r"event\s+type|type\s+of\s+(?:the\s+)?event|kind\s+of\s+event|\btype\b", "event.type"),
        (r"amount|\bsum\b|\btaka\b|how\s+much|\bvalue\b|\bsize\b|\bsending\b|\bpaying\b", "event.amount"),
    ]

    def _event_fact(self, ph, op):
        for rx, fact in self.EVENT_PATTERNS:
            if re.search(rx, ph, I):
                return fact
        return None

    # ---------- entry point ----------
    def __call__(self, seg: str):
        ctx = seg
        work = seg
        window = None
        for rx in WINDOW_RES:
            m = rx.search(work)
            if m:
                window = int(m.group(1))
                work = work[:m.start()] + " " + work[m.end():]
                break
        inc = False
        m = EXC_RE.search(work)
        if m:
            work = work[:m.start()] + " " + work[m.end():]
        else:
            m = INC_RE.search(work)
            if m:
                inc = True
                work = work[:m.start()] + " " + work[m.end():]

        found = self.find_op(work)
        if found is None:
            st = self._statement(work)
            if st is None:
                return {"fact": "unknown:" + seg.strip(), "op": "eq", "value": True}
            fact, op, value = st
            return {"fact": fact, "op": op, "value": value}

        op, value, residual, filters = found
        if op == "eq" and value == "60+" and residual == "the age band":
            return {"fact": "event.customer.age_band", "op": "eq", "value": "60+"}

        fact = self.resolve(residual, ctx, window, inc, filters, op)

        if op in ("eq", "neq"):
            val, is_word = value
            if is_word:
                hit = enum_lookup(fact if fact in ENUMS else None, val)
                if hit and (fact not in ENUMS or hit[0] == fact):
                    fact, val = hit
            if fact == "event.customer.home_geo" and isinstance(val, bool):
                fact = "txn.geo_is_home"
            if fact is None:
                st = self._statement(work)
                if st:
                    return {"fact": st[0], "op": st[1], "value": st[2]}
                fact = "unknown:" + seg.strip()
            return {"fact": fact, "op": op, "value": val}

        if fact is None:
            fact = "unknown:" + seg.strip()
        if op == "is_missing":
            return {"fact": fact, "op": "is_missing", "value": None}
        if op == "present":
            return {"not": {"fact": fact, "op": "is_missing", "value": None}}
        if op in ("in", "not_in", "contains_any"):
            return {"fact": fact, "op": op, "value": self.list_value(value, fact)}
        return {"fact": fact, "op": op, "value": value}
