"""Understanding a history-search question without the model (#635 Plan v2 item 0.1; D125).

Any wording works: typos ("uncontroled diabeties"), shorthand (pts, htn, dm2, afib, a1c, bp) and
everyday words ("smokers", "on blood thinners", "over 65"). This layer reads the typed text with
fixed rules first:

- spelling is fixed against our own vocabulary (the concept table, the common names of
  history_translation and the routing words), one or two letters, never a code;
- shorthand is expanded; lab comparisons ("a1c over 9", "ldl >= 160", "egfr < 60"), ages ("over
  65", "65+", "elderly"), sex, time windows ("last year", "past 6 months") and visit reasons
  ("seen for chest pain") are read by pattern;
- clinical concepts come from the reviewed table (clinical_concepts), diagnoses from the common
  names, medicines from our RxNorm table.

What it reads fully needs no model call at all (cheaper, faster, and it works with the AI off or
unavailable). What it can't place goes to the model with the whole text, and the two are merged;
the model's terms still go through the same code tables (history_translation.map_terms).

The typed text is never logged or stored, as before.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any

from . import clinical_concepts as cc
from .history_translation import (
    COMMON_CONDITIONS,
    COMMON_LABS,
    DRUG_CLASSES,
    MAX_AGE,
    CodeLookup,
    _edits,
    _names_ingredient,
    _norm,
)

# ----------------------------------------------------------------------------- words and spelling
SHORTHAND: dict[str, str] = {
    "what's": "what is", "who's": "who is", "it's": "it is", "that's": "that is",
    "there's": "there is", "he's": "he is", "she's": "she is", "whats": "what is",
    "hows": "how is", "how's": "how is", "where's": "where is",
    "pts": "patients", "pt": "patient", "ppl": "patients", "people": "patients",
    "w/": "with", "w/o": "without", "yo": "years old", "y/o": "years old", "yrs": "years",
    "yr": "year", "mos": "months", "mo": "months", "mths": "months", "wks": "weeks",
    "wk": "week", "dxd": "diagnosed", "&": "and", "hb1ac": "hba1c", "ha1c": "hba1c",
    "a1": "a1c", "hgba1c": "hba1c", "bmis": "bmi", "egfrs": "egfr", "ldls": "ldl",
    "a1cs": "a1c", "bps": "bp", "diabetic": "diabetics", "hypertensives": "hypertensive",
    "afib": "afib", "a-fib": "afib", "dm-2": "dm2", "t2d": "t2dm", "t1d": "t1dm",
    "ckd's": "ckd", "gfr": "egfr", "smokes": "smoke", "smoked": "smoke", "thinner": "thinners",
}

#: Always dropped before matching: question words, pronouns, the patient noun, joiners.
STOP = frozenset((
    "which", "who", "whom", "whose", "what", "show", "list", "find", "get", "give", "pull",
    "display", "tell", "me", "my", "our", "all", "the", "a", "an", "any", "of", "with", "on",
    "taking", "take", "takes", "using", "use", "uses", "have", "has", "had", "having", "is",
    "are", "was", "were", "be", "been", "being", "in", "for", "and", "or", "that", "there",
    "i", "we", "you", "can", "could", "would", "please", "pls", "how", "many", "much",
    "number", "count", "patients", "patient", "persons", "ones", "those", "them", "they",
    "do", "does", "did", "currently", "now", "today", "up", "about", "known", "diagnosed",
    "dx", "hx", "history", "diagnosis", "at", "by", "from", "who's", "whos", "who've",
    "clinic", "practice", "panel", "here", "these", "this", "it", "its", "their", "his",
    "her", "out", "some", "also", "still", "already", "being", "need", "needs", "want",
    "looking", "look", "search", "searching", "everyone", "everybody", "anyone", "anybody",
    "where", "whether", "if", "so", "too", "very", "really", "just", "only", "like", "such",
    "as", "per", "into", "under", "over", "than",
))
#: Dropped after the concepts and diagnoses are matched (they help a phrase, never stand alone).
SOFT = frozenset((
    "medication", "medications", "meds", "med", "medicine", "medicines", "drug", "drugs",
    "prescribed", "prescription", "prescriptions", "rx", "lab", "labs", "result", "results",
    "level", "levels", "value", "values", "test", "tests", "tested", "reading", "readings",
    "checked", "done", "recent", "recently", "latest", "last", "active", "existing",
    "documented", "recorded", "noted", "listed", "condition", "conditions", "disease",
    "problem", "problems", "issues", "issue", "chart", "charts", "record", "records",
))
#: Words that start a negation the search can't apply ("not on statins", "no A1c").
NEGATION = frozenset(("not", "no", "without", "never", "isn't", "aren't", "none", "missing"))

_COMPARE_WORDS = (
    "over", "above", "greater", "more", "higher", "exceeding", "least", "under", "below",
    "less", "lower", "most", "than", "or", "plus", "equal", "equals", "between")
_AGE_WORDS = ("elderly", "seniors", "senior", "geriatric", "older", "adults", "adult",
              "children", "child", "kids", "pediatric", "paediatric", "minors", "teens",
              "teenagers", "adolescents", "years", "year", "old", "aged", "age", "ages")
_SEX_WORDS = ("women", "woman", "female", "females", "ladies", "lady", "men", "man", "male",
              "males", "gentlemen")
_TIME_WORDS = ("last", "past", "previous", "months", "month", "weeks", "week", "days", "day",
               "year", "years", "since", "within", "during")
_VISIT_WORDS = ("seen", "visit", "visits", "visited", "came", "come", "presented",
                "presenting", "appointment", "appointments", "complaining", "complaints",
                "consult", "consults", "consultation", "consultations")


#: The bubble's routing words (assistant_routing), so a typo in one is fixed to it and a real
#: word is never "fixed" into another ("order" stays "order", never "older").
ROUTING_WORDS = frozenset((
    "schedule", "agenda", "appointment", "appointments", "consultation", "consultations",
    "upcoming", "tomorrow", "yesterday", "week", "morning", "afternoon", "waiting", "arrived",
    "checked", "next", "seeing", "pending", "unsigned", "sign", "inbox", "messages", "message",
    "refill", "refills", "request", "requests", "acknowledge", "review", "unread", "todo",
    "tasks", "task", "outstanding", "left", "summarize", "summarise", "summary", "overview",
    "background", "history", "problems", "diagnoses", "trend", "trending", "graph", "plot",
    "over", "time", "results", "labs", "interactions", "interaction", "dose", "doses",
    "dosing", "side", "effects", "allergies", "allergic", "allergy", "polypharmacy", "order",
    "orders", "investigations", "investigation", "workup", "work", "tests", "test", "refer",
    "referral", "referrals", "follow", "followup", "return", "recall", "book", "again",
    "come", "back", "care", "gaps", "gap", "overdue", "screening", "screenings", "vaccine",
    "vaccines", "vaccination", "vaccinations", "immunization", "immunizations", "shots",
    "mammogram", "mammograms", "colonoscopy", "colonoscopies", "retinal", "exam", "exams",
    "foot", "eye", "preventive", "prevention", "missing", "lapsed", "behind", "flu",
    "pneumococcal", "married", "contact", "insurance", "emergency", "else", "flags", "going",
    "catch", "brief", "tell", "chart", "stop", "safe", "kidney", "function", "creatinine",
    "glucose", "sugars", "potassium", "sodium", "cholesterol", "readings", "pressure"))


def _vocabulary() -> frozenset[str]:
    words: set[str] = set(STOP) | set(SOFT) | set(NEGATION) | set(_COMPARE_WORDS)
    words |= set(_AGE_WORDS) | set(_SEX_WORDS) | set(_TIME_WORDS) | set(_VISIT_WORDS)
    for phrase in (*cc.BY_PHRASE, *COMMON_CONDITIONS, *COMMON_LABS, *DRUG_CLASSES):
        words.update(phrase.split())
    for concept in cc.CONCEPTS:
        for name in concept.ingredients:
            words.update(name.replace(",", " ").split())
    words |= ROUTING_WORDS
    words |= {"diabetes", "diabetics", "hypertension", "uncontrolled", "controlled",
              "control", "cholesterol", "pressure", "blood", "kidney", "patients", "smokers",
              "overdue", "screening", "screenings", "gaps", "gap", "care", "due", "schedule",
              "waiting", "pending", "unsigned", "notes", "summary", "summarize", "trend"}
    return frozenset(w for w in words if w.isascii())


VOCABULARY = _vocabulary()


def _fix(word: str) -> str:
    """A misspelt word fixed to our vocabulary: same first letter, at most one change for a word
    of five letters and two for longer ones (two swapped letters count as one), and only when
    one word is closest. Numbers, known words and words under five letters stay as typed (a
    medicine's name is matched later, in RxNorm)."""
    if len(word) < 5 or word in VOCABULARY or not word.isalpha():
        return word
    limit = 1 if len(word) <= 5 else 2
    best: list[tuple[int, int, str]] = []
    for known in VOCABULARY:
        if known[0] != word[0] or abs(len(known) - len(word)) > limit:
            continue
        d = _osa(word, known)
        if d <= limit:
            best.append((d, abs(len(known) - len(word)), known))
    if not best:
        return word
    best.sort()
    if len(best) > 1 and best[0][:2] == best[1][:2]:
        return word            # two equally close words: leave it to the model
    return best[0][2]


def _osa(a: str, b: str) -> int:
    """Edit distance where two swapped neighbouring letters count as one ("athsma")."""
    prev2: list[int] = []
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        row = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            row[j] = min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                row[j] = min(row[j], prev2[j - 2] + 1)
        prev2, prev = prev, row
    return prev[-1]


_SPLIT = re.compile(r"(>=|<=|≥|≤|>|<|=|%|\+|\?|!|,|;|:|\(|\)|\"|“|”)")


def tokens(text: str) -> list[str]:
    """Lower case, symbols spaced out and named, shorthand expanded, spelling fixed."""
    s = text.casefold().replace("’", "'").replace("‘", "'")
    s = s.replace("≥", " >= ").replace("≤", " <= ")
    s = _SPLIT.sub(r" \1 ", s)
    s = re.sub(r"\b(\d+(?:\.\d+)?)([a-z]+)\b", r"\1 \2", s)  # "9mg" -> "9 mg"; "65yo"
    out: list[str] = []
    for raw in s.split():
        word = raw.strip(".'")
        if word in ("?", "!", ",", ";", ":", "(", ")", '"', "“", "”") or not word:
            continue
        if word not in SHORTHAND and word.endswith("'s") and len(word) > 3:
            word = word[:-2]
        word = SHORTHAND.get(word, word)
        out.extend(_fix(w) for w in word.split())
    return out


# ----------------------------------------------------------------------------- what was understood
@dataclass
class Understood:
    """The text read by rules: ``terms`` in the shape the model returns (plus ``concepts``),
    ``leftover`` the words it couldn't place, ``said`` the corrected text."""
    terms: dict[str, Any] = field(default_factory=dict)
    leftover: list[str] = field(default_factory=list)
    said: str = ""

    @property
    def complete(self) -> bool:
        return not self.leftover and self.has_criteria

    @property
    def has_criteria(self) -> bool:
        t = self.terms
        return bool(t.get("concepts") or t.get("conditions") or t.get("medications")
                    or t.get("labs") or t.get("visitReasons"))


def _lab_names() -> list[str]:
    names = [n for n in COMMON_LABS if len(n) >= 3 and n not in ("sugar", "weight", "pulse")]
    names += ["bmi", "body mass index"]
    return sorted(set(names), key=len, reverse=True)


_LABS = "|".join(re.escape(n) for n in _lab_names())
_NUM = r"(?P<num>\d{1,6}(?:\.\d{1,4})?)"
_UNIT = (r"(?:\s?(?P<unit>%|percent|mg/dl|mmol/l|g/dl|mg/g|ml/min(?:/1\.73 ?m2)?|kg/m2|"
         r"mmhg|bpm|u/l|ng/ml|lbs?|pounds))?")
_PRE = {
    "gt": r"over|above|greater than|more than|higher than|exceeding|>",
    "ge": r"at least|>=|no less than|of at least|equal to or (?:greater|more|higher) than",
    "lt": r"under|below|less than|lower than|<",
    "le": r"at most|<=|no more than|no higher than",
}
_POST = {"ge": r"or more|or higher|or above|or greater|\+|plus|and above|and up|and over",
         "le": r"or less|or lower|or below|or under|and below|and under"}
_FILL = r"(?:\s(?:level|levels|value|result|results|reading|is|was|are|of|at|still))*"


def _lab_patterns() -> list[tuple[re.Pattern[str], str | None]]:
    out: list[tuple[re.Pattern[str], str | None]] = []
    for op, words in _PRE.items():
        out.append((re.compile(rf"\b(?P<lab>{_LABS}){_FILL}\s(?:{words})\s{_NUM}{_UNIT}"), op))
    for op, words in _POST.items():
        out.append((re.compile(
            rf"\b(?P<lab>{_LABS}){_FILL}\s{_NUM}{_UNIT}\s?(?:{words})(?=\s|$)"), op))
    out.append((re.compile(rf"\b(?P<lab>{_LABS}){_FILL}\s(?:=|equal to|equals)\s{_NUM}{_UNIT}"),
                "eq"))
    return out


LAB_PATTERNS = _lab_patterns()
LAB_MENTION = re.compile(rf"\b(?P<lab>{_LABS})\b")
_UNITS = {"%": "%", "percent": "%", "mg/dl": "mg/dL", "mmol/l": "mmol/L", "g/dl": "g/dL",
          "mg/g": "mg/g", "kg/m2": "kg/m2", "mmhg": "mm[Hg]", "bpm": "/min", "u/l": "U/L",
          "ng/ml": "ng/mL", "lb": "[lb_av]", "lbs": "[lb_av]", "pounds": "[lb_av]"}
_LAB_UNITS = {"4548-4": "%", "13457-7": "mg/dL", "98979-8": cc.EGFR_UNIT, "39156-5": "kg/m2"}


def _lab_term(name: str) -> str:
    return "body mass index" if name in ("bmi", "body mass index") else name


def _unit_for(name: str, typed: str | None) -> str | None:
    if typed:
        return _UNITS.get(typed.replace(" ", ""), typed)
    if name in ("bmi", "body mass index"):
        return "kg/m2"
    common = COMMON_LABS.get(name)
    return common[1] if common else None


# Ages: (pattern, how to read it). "over 65" is an age only once the lab patterns have run.
_AGE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(?:aged?\s|ages\s|between\s)(?P<a>\d{1,3})\s?(?:to|-|and)\s?(?P<b>\d{1,3})"
                r"(?:\s(?:years?|yrs?)(?:\sold)?)?"), "range"),
    (re.compile(r"\b(?P<a>\d{1,3})\s?(?:to|-)\s?(?P<b>\d{1,3})\s(?:years?|yrs?)(?:\sold)?"),
     "range"),
    (re.compile(r"\b(?P<a>\d{1,3})\s?(?:years?\s?(?:old\s)?)?(?:and|or)\s(?:older|over|above|up)"),
     "from"),
    (re.compile(r"\b(?P<a>\d{1,3})\s?(?:\+|plus)(?:\s(?:years?|yrs?)(?:\sold)?)?"), "from"),
    (re.compile(r"\bat least\s(?P<a>\d{1,3})\s(?:years?|yrs?)"), "from"),
    (re.compile(r"\b(?:over|older than|above|greater than)\s(?:the\s)?(?:age\s(?:of\s)?)?"
                r"(?P<a>\d{1,3})(?:\s(?:years?|yrs?)(?:\sold)?)?"), "over"),
    (re.compile(r"\b(?P<a>\d{1,3})\s?(?:years?\s?(?:old\s)?)?(?:and|or)\s(?:younger|under|below)"),
     "to"),
    (re.compile(r"\b(?:under|younger than|below|less than)\s(?:the\s)?(?:age\s(?:of\s)?)?"
                r"(?P<a>\d{1,3})(?:\s(?:years?|yrs?)(?:\sold)?)?"), "under"),
    (re.compile(r"\b(?:aged|age)\s(?P<a>\d{1,3})\b"), "exact"),
)
_AGE_WORDS_RANGE: tuple[tuple[re.Pattern[str], int | None, int | None], ...] = (
    (re.compile(r"\b(?:elderly|seniors?|geriatric|older adults|older patients|old people|"
                r"older people|over sixty[- ]five)\b"), 65, None),
    (re.compile(r"\b(?:children|child|kids|pediatric|paediatric|minors|under eighteen)\b"),
     None, 17),
    (re.compile(r"\b(?:teens|teenagers|adolescents)\b"), 13, 17),
    (re.compile(r"\b(?:adults|adult)\b"), 18, None),
)
_SEX = ((re.compile(r"\b(?:women|woman|female|females|ladies|lady|girls?)\b"), "female"),
        (re.compile(r"\b(?:men|man|male|males|gentlemen|boys?)\b"), "male"))

_UNITS_OF_TIME = {"day": 1, "days": 1, "week": 7, "weeks": 7, "month": 30, "months": 30,
                  "year": 365, "years": 365}
_TIME_PATTERNS = (
    re.compile(r"\b(?:in\s|during\s|over\s|within\s|for\s)?(?:the\s)?(?:last|past|previous)\s"
               r"(?P<n>\d{1,3})\s(?P<u>days?|weeks?|months?|years?)\b"),
    re.compile(r"\b(?:in\s|during\s|over\s|within\s)?(?:the\s)?(?:last|past|previous)\s"
               r"(?P<u>week|month)\b"),
    re.compile(r"\b(?:in\s|during\s)?last\syear\b"),
    re.compile(r"\b(?:in\s|during\s)?this\syear\b"),
    re.compile(r"\b(?:in\s|during\s)(?P<y>20\d\d)\b"),
)
_VISIT = re.compile(
    r"\b(?:seen|visits?|visited|came\sin|come\sin|presented|presenting|appointments?|"
    r"consults?|consultations?)\s(?:for|with|about|because\sof|due\sto)\s"
    r"(?P<r>[a-z][a-z' -]{1,60}?)(?=\s(?:in|during|last|this|since|over|within|and|who|"
    r"with|on|past)\b|$|\s\|)")
_COMPLAINT = re.compile(r"\b(?:complaining\sof|complaints?\sof|c/o)\s(?P<r>[a-z][a-z' -]{1,60}?)"
                        r"(?=\s(?:in|during|last|this|since|and|who|with|on|past)\b|$|\s\|)")


def _window(s: str, today: dt.date) -> tuple[dt.date | None, dt.date | None, str]:
    """The time window the text gives, if any, and the text without it."""
    for i, pattern in enumerate(_TIME_PATTERNS):
        m = pattern.search(s)
        if not m:
            continue
        rest = (s[:m.start()] + " | " + s[m.end():]).strip()
        if i == 0:
            days = int(m["n"]) * _UNITS_OF_TIME[m["u"]]
            return today - dt.timedelta(days=days), today, rest
        if i == 1:
            return today - dt.timedelta(days=_UNITS_OF_TIME[m["u"]]), today, rest
        if i == 2:
            return dt.date(today.year - 1, 1, 1), dt.date(today.year - 1, 12, 31), rest
        if i == 3:
            return dt.date(today.year, 1, 1), today, rest
        year = int(m["y"])
        return dt.date(year, 1, 1), min(dt.date(year, 12, 31), today), rest
    return None, None, s


def _cut(s: str, m: re.Match[str]) -> str:
    return s[:m.start()] + " | " + s[m.end():]


def _ngrams(words: list[str], longest: int) -> list[tuple[int, int, str]]:
    found = []
    for n in range(min(longest, len(words)), 0, -1):
        for i in range(len(words) - n + 1):
            found.append((i, i + n, " ".join(words[i:i + n])))
    return found


def _phrase_key(phrase: str) -> str:
    return " ".join(w for w in tokens(phrase) if w not in STOP)


#: Concept phrases and common diagnosis names, as the matcher sees them (stop words removed).
_CONCEPT_KEYS: dict[str, cc.Concept] = {}
for _c in cc.CONCEPTS:
    for _p in _c.phrases:
        _CONCEPT_KEYS.setdefault(_phrase_key(_p), _c)
_CONDITION_KEYS: dict[str, str] = {}
for _p in COMMON_CONDITIONS:
    _CONDITION_KEYS.setdefault(_phrase_key(_p), _p)
for _p in list(COMMON_CONDITIONS):
    if "diabetes" in _p:
        for _v in ("diabetics", "diabetic"):
            _CONDITION_KEYS.setdefault(_phrase_key(_p.replace("diabetes", _v)), _p)
_CONDITION_KEYS.update({"diabetics": "diabetes", "diabetic": "diabetes",
                        "hypertensive": "hypertension", "hypertensives": "hypertension",
                        "asthmatics": "asthma", "afib": "atrial fibrillation"})
_LONGEST = max(len(k.split()) for k in (*_CONCEPT_KEYS, *_CONDITION_KEYS))


def _add(terms: dict[str, Any], key: str, value: Any) -> None:
    items = terms.setdefault(key, [])
    if value not in items:
        items.append(value)


async def understand(text: str, today: dt.date, lookup: CodeLookup | None = None) -> Understood:
    """The text read by rules (see the module). ``lookup`` (the code tables) places medicine
    names and other diagnoses; without it only the tables in code are used."""
    words = tokens(text)
    s = " ".join(words)
    out = Understood(said=s)
    terms = out.terms
    active = bool(re.search(r"\b(?:on|taking|currently|current|active)\b", s))

    start, end, s = _window(s, today)
    # Lab comparisons first, so "a1c over 9" is never read as an age.
    for pattern, op in LAB_PATTERNS:
        while (m := pattern.search(s)) is not None:
            name = m["lab"]
            unit = _unit_for(name, m["unit"])
            lab: dict[str, Any] = {"term": _lab_term(name), "comparator": op, "value": m["num"]}
            if unit:
                lab["unit"] = unit
            if start and end:
                lab["from"], lab["to"] = start.isoformat(), end.isoformat()
            else:
                lab["latestOnly"] = True
            _add(terms, "labs", lab)
            s = _cut(s, m)
    # Ages and sex.
    for pattern, how in _AGE_PATTERNS:
        if (m := pattern.search(s)) is None:
            continue
        a = int(m["a"])
        b = int(m["b"]) if "b" in m.groupdict() and m["b"] else None
        if how == "range" and b is not None:
            terms["ageFrom"], terms["ageTo"] = min(a, b), max(a, b)
        elif how == "from":
            terms["ageFrom"] = a
        elif how == "over":
            terms["ageFrom"] = a + 1
        elif how == "to":
            terms["ageTo"] = a
        elif how == "under":
            terms["ageTo"] = max(a - 1, 0)
        elif how == "exact":
            terms["ageFrom"] = terms["ageTo"] = a
        s = _cut(s, m)
    for pattern, low, high in _AGE_WORDS_RANGE:
        if (m := pattern.search(s)) is None:
            continue
        if low is not None and "ageFrom" not in terms:
            terms["ageFrom"] = low
        if high is not None and "ageTo" not in terms:
            terms["ageTo"] = high
        s = _cut(s, m)
    for key in ("ageFrom", "ageTo"):
        if key in terms and not 0 <= terms[key] <= MAX_AGE:
            del terms[key]
    sexes = {sex for pattern, sex in _SEX if pattern.search(s)}
    if len(sexes) == 1:
        terms["sex"] = sexes.pop()
    for pattern, _ in _SEX:
        s = pattern.sub(" | ", s)
    # Visit reasons.
    for pattern in (_VISIT, _COMPLAINT):
        while (m := pattern.search(s)) is not None:
            reason = " ".join(w for w in m["r"].split() if w not in STOP)[:100].strip()
            if len(reason) >= 2:
                _add(terms, "visitReasons", reason)
            s = _cut(s, m)
    if terms.get("visitReasons") and start and end:
        terms["visitReasonsFrom"], terms["visitReasonsTo"] = start.isoformat(), end.isoformat()

    # Concepts and common diagnoses, phrase by phrase (longest first), in each remaining part.
    leftover: list[str] = []
    for part in s.split("|"):
        part_words = [w for w in part.split() if w not in STOP]
        used = [False] * len(part_words)
        negated = [False] * len(part_words)
        for i, w in enumerate(part_words):
            if w in NEGATION:
                negated[i] = True
        for i, j, phrase in _ngrams(part_words, _LONGEST):
            if any(used[i:j]):
                continue
            if i > 0 and negated[i - 1]:
                continue            # "not on statins": the search can't apply a negation
            if (concept := _CONCEPT_KEYS.get(phrase)) is not None:
                _add(terms, "concepts", concept.key)
                used[i:j] = [True] * (j - i)
            elif (name := _CONDITION_KEYS.get(phrase)) is not None:
                _add(terms, "conditions", {"term": name})
                used[i:j] = [True] * (j - i)
        rest = [w for w, u in zip(part_words, used, strict=True) if not u]
        # Lab names said without a comparison ("had an a1c last year").
        joined = " ".join(rest)
        for m in list(LAB_MENTION.finditer(joined)):
            lab = {"term": _lab_term(m["lab"])}
            if start and end:
                lab["from"], lab["to"] = start.isoformat(), end.isoformat()
            _add(terms, "labs", lab)
        joined = LAB_MENTION.sub(" ", joined)
        rest = [w for w in joined.split() if w not in SOFT]
        # Medicines by name, then other diagnoses, through our code tables.
        if lookup is not None and rest:
            rest = await _names(rest, terms, lookup, active)
        leftover += [w for w in rest if not re.fullmatch(r"[\d.]+|[a-z]", w)]
    out.leftover = [w for w in leftover if w not in NEGATION or len(leftover) > 1]
    return out


async def _names(words: list[str], terms: dict[str, Any], lookup: CodeLookup,
                 active: bool) -> list[str]:
    """Medicine names (one or two words) from RxNorm, then diagnoses (one to three words) whose
    name in our ICD-10-CM table contains the words typed. Returns the words still unplaced."""
    used = [False] * len(words)
    for i, j, phrase in _ngrams(words, 2):
        if any(used[i:j]) or len(phrase) < 4 or words[i] in NEGATION:
            continue
        hit = await lookup("rxnorm-ingredient", phrase)
        if hit is not None and _is_ingredient(phrase, hit.display):
            _add(terms, "medications", {"term": phrase, "activeOnly": active})
            used[i:j] = [True] * (j - i)
    for i, j, phrase in _ngrams(words, 3):
        if any(used[i:j]) or len(phrase) < 4 or words[i] in NEGATION:
            continue
        hit = await lookup("icd-10-cm", phrase)
        if hit is not None and all(_stem(w) in _norm(hit.display) for w in phrase.split()):
            _add(terms, "conditions", {"term": phrase})
            used[i:j] = [True] * (j - i)
    return [w for w, u in zip(words, used, strict=True) if not u]


def _is_ingredient(phrase: str, name: str) -> bool:
    """The phrase is the ingredient's name (or a near-miss spelling of a one-word name), not just
    a phrase that contains it: "amoxicillin seen" is amoxicillin followed by another word."""
    said, named = _norm(phrase).split(), _norm(name).split()
    return said == named or (len(said) == 1 and _names_ingredient(phrase, name))


def _stem(word: str) -> str:
    return word[:5] if len(word) > 5 else word


def _term_of(item: Any) -> str:
    return _norm(str(item.get("term") if isinstance(item, dict) else item))


def merge(model: dict[str, Any], rules: dict[str, Any]) -> dict[str, Any]:
    """The model's terms and the rules' together: lists joined without repeats; the rules' ages,
    sex and dates win (they were read exactly); the model's ``other`` stays (what neither
    placed)."""
    out: dict[str, Any] = {}
    for key in ("concepts", "conditions", "medications", "labs", "visitReasons"):
        items: list[Any] = []
        for item in [*rules.get(key, []), *model.get(key, [])]:
            if not any(_term_of(x) == _term_of(item) for x in items):
                items.append(item)
        if items:
            out[key] = items
    for key in ("ageFrom", "ageTo", "sex", "visitReasonsFrom", "visitReasonsTo"):
        if key in rules:
            out[key] = rules[key]
        elif key in model:
            out[key] = model[key]
    if model.get("other"):
        out["other"] = list(model["other"])
    return out


# ----------------------------------------------------------------------------- suggestions
DEFAULT_SUGGESTIONS = (
    "Patients with uncontrolled diabetes",
    "Women over 65 on blood thinners",
    "Patients with a latest eGFR under 60",
)


def suggestions(leftover: list[str], has_criteria: bool) -> list[str]:
    """Two or three questions that work, for an answer that would otherwise end empty: a "Did
    you mean" from our vocabulary first, then fixed examples (each is a tested search)."""
    out: list[str] = []
    for word in leftover:
        close = sorted((_edits(word, k), k) for k in _CONCEPT_KEYS | _CONDITION_KEYS
                       if abs(len(k) - len(word)) <= 3 and k[:1] == word[:1])
        if close and close[0][0] <= 3:
            phrase = close[0][1]
            label = (_CONCEPT_KEYS[phrase].label if phrase in _CONCEPT_KEYS
                     else _CONDITION_KEYS[phrase])
            out.append(f"Patients with {label}")
    for s in DEFAULT_SUGGESTIONS:
        if len(out) >= (2 if has_criteria else 3):
            break
        if s not in out:
            out.append(s)
    return out[:3]


def concept_named(term: str) -> cc.Concept | None:
    """The reviewed concept a whole term names ("uncontrolled diabeties" included), if any."""
    return _CONCEPT_KEYS.get(_phrase_key(term))
