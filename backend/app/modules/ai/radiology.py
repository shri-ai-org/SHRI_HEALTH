"""The radiology report from dictation (#635 W13): a note draft (AI-01) with stricter rules.

A report is a note of type LOINC 18748-4 (diagnostic imaging study), from the clinic's "Radiology
report" template. Everything else is the note draft's: each AI section is accepted, edited or
rejected, and the clinician signs.

**A fixed check, never the model's** (``undictated``): a number or a side (left, right, both) that
the draft has and the dictation doesn't is named in that section's rationale, and the section's
confidence is low. It can't see two sides swapped when both were dictated, nor a wrong word, so the
clinician still compares every section with what was said.
"""

from __future__ import annotations

import re

#: The note type, and the prompt a clinic can publish its own version of.
NOTE_TYPE = "18748-4"
PROMPT_CODE = "radiology-report"

PROMPT_V1 = "\n".join((
    "You put a clinician's dictated reading of an imaging study into a structured radiology "
    "report, for the clinician to review, edit and sign. You never see the images.",
    "Return only a JSON object, with no other text:",
    '{"sections": [{"code": "<section code>", "text": "<section text>"}], '
    '"unknowns": ["<item>"]}',
    "Rules:",
    "- Use only the section codes listed below, each once, in the order listed.",
    "- Use only what was dictated. Never add a finding, a normal finding, a measurement, a "
    "diagnosis, a cause, a recommendation or a follow-up that was not said. Never write that "
    "something is normal, unremarkable or absent unless that was said.",
    "- Keep every number with its unit, and every side (left, right, both), exactly as dictated. "
    "Never convert a unit, round a number or calculate one.",
    "- Keep the clinician's degree of certainty: \"possible\" stays \"possible\".",
    "- When the clinician corrects an earlier statement, use the correction only.",
    "- Findings: one short sentence per finding, grouped by region, in the order dictated.",
    "- Impression: when the clinician dictated one, use it. Otherwise a short numbered list of the "
    "dictated findings, the most important first, adding nothing to them.",
    '- When nothing was dictated for a section, leave its text empty ("").',
    '- Put anything a complete report would need but was not dictated in "unknowns".',
    "- The chart lines are background. Never copy them into the report unless the dictation "
    "refers to them.",
    "- Plain clinical English; no Markdown.",
    "Sections:",
    "$sections",
))

_ONES = {w: n for n, w in enumerate((
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
    "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen",
    "nineteen"))}
_TENS = {w: 10 * n for n, w in enumerate((
    "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"), start=2)}
_TOKEN = re.compile(r"\d+(?:\.\d+)?|[a-z]+")
_LIST_NUMBER = re.compile(r"^\s*\d{1,2}[.)]\s+", re.M)
_SIDES = {"left": "left", "right": "right", "bilateral": "both sides", "bilaterally": "both sides"}


def _plain(number: str) -> str:
    """One spelling per number: 2.50 and 2.5 are the same, and so are 07 and 7."""
    whole, _, part = number.partition(".")
    part = part.rstrip("0")
    return (whole.lstrip("0") or "0") + (f".{part}" if part else "")


def numbers(text: str) -> set[str]:
    """Every number in the text, in digits, whether it was written in digits or in words
    ("two point five", "thirty-seven", "one hundred and twelve")."""
    tokens = _TOKEN.findall(text.lower())
    found, i = set(), 0
    while i < len(tokens):
        if tokens[i][0].isdigit():
            found.add(_plain(tokens[i]))
            i += 1
            continue
        value, j = _in_words(tokens, i)
        if value is None:
            i += 1
            continue
        if j < len(tokens) - 1 and tokens[j] == "point":
            digits, k = "", j + 1
            while k < len(tokens) and tokens[k] in _ONES and _ONES[tokens[k]] < 10:
                digits += str(_ONES[tokens[k]])
                k += 1
            if digits:
                found.add(_plain(f"{value}.{digits}"))
                i = k
                continue
        found.add(str(value))
        i = j
    return found


def _in_words(tokens: list[str], i: int) -> tuple[int | None, int]:
    """A whole number below 1,000 spelled out from ``tokens[i]``, and where it ends."""
    total: int | None = None
    if tokens[i] in _ONES and i + 1 < len(tokens) and tokens[i + 1] == "hundred":
        total, i = _ONES[tokens[i]] * 100, i + 2
        if i + 1 < len(tokens) and tokens[i] == "and" and (
                tokens[i + 1] in _ONES or tokens[i + 1] in _TENS):
            i += 1
    if i < len(tokens) and tokens[i] in _TENS:
        total, i = (total or 0) + _TENS[tokens[i]], i + 1
        if i < len(tokens) and 0 < _ONES.get(tokens[i], 0) < 10:
            total, i = total + _ONES[tokens[i]], i + 1
    elif i < len(tokens) and tokens[i] in _ONES:
        total, i = (total or 0) + _ONES[tokens[i]], i + 1
    return total, i


def sides(text: str) -> set[str]:
    """The sides the text names. "Both" counts only as "bilateral" does, or as left and right."""
    words = set(re.findall(r"[a-z]+", text.lower()))
    return {side for word, side in _SIDES.items() if word in words} | (
        {"both sides"} if "both" in words or {"left", "right"} <= words else set())


def undictated(section: str, dictation: str) -> tuple[str, ...]:
    """The numbers and sides in the section that the dictation doesn't have. An impression's own
    list numbers don't count."""
    written = _LIST_NUMBER.sub("", section)
    extra = sorted(numbers(written) - numbers(dictation), key=float)
    said = sides(dictation)
    # "Both sides" already covers each one, however it was said.
    allowed = said | ({"left", "right"} if "both sides" in said else set())
    return (*extra, *sorted(sides(written) - allowed))


def rationale(extra: tuple[str, ...], usual: str) -> str:
    """What the clinician reads next to the section."""
    if not extra:
        return usual
    return (f"Not in the dictation: {', '.join(extra[:10])}. Check this section against what you "
            f"said. {usual}")
