"""What was typed in a patient search box, read and compared (#635 W15; D117).

``read`` splits it into words, a date of birth in the usual US forms, and a full phone number,
whatever the spaces and dashes. ``slips`` says how far a patient is from it when nothing matches as
typed: the number of slips, or None when the patient isn't near.

**What counts as near** (Vimal, #635):
- a word: one slip in 4 or 5 letters, two in 6 or more; shorter words must match exactly. A slip is
  a letter missing, added, wrong, or swapped with its neighbour. Case, accents, apostrophes and
  hyphens never count, nor does a space inside a name (``Mc Donald``) or one left out;
- a word may be the start of a name, as in the exact search; the MRN is never guessed;
- **a date of birth or a phone with a slip counts only beside a name that matches:** alone it
  could bring up a stranger's chart. One digit wrong, two neighbours swapped, or the day and month
  the other way round.

Pure functions: the caller reads the candidates under row-level security, and limits them.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date

_MONTHS = {name: n for n, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_MONTH = (r"(?P<name>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
          r"|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")
_DATES = tuple(re.compile(p, re.I) for p in (
    r"(?<![\d/.-])(?P<y>\d{4})-(?P<m>\d{1,2})-(?P<d>\d{1,2})(?![\d/.-])",
    r"(?<![\d/.-])(?P<m>\d{1,2})(?P<s>[/.-])(?P<d>\d{1,2})(?P=s)(?P<y>\d{4}|\d{2})(?![\d/.-])",
    rf"\b{_MONTH}\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?,?\s+(?P<y>\d{{4}})\b",
    rf"\b(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+{_MONTH},?\s+(?P<y>\d{{4}})\b"))
_PHONE = re.compile(r"(?<![\w+])\+?\(?\d(?:[\s().-]*\d){9,10}(?!\w)")


@dataclass(frozen=True)
class Typed:
    words: tuple[str, ...]  # as typed, in lower case
    #: The date of birth. Two for a two-digit year (1925 and 2025): neither is guessed.
    birth_dates: tuple[date, ...] = ()
    phone: str | None = None  # E.164


@dataclass(frozen=True)
class Candidate:
    names: tuple[tuple[str, ...], ...]  # each name's parts: the given names, then the family name
    mrn: str
    birth_date: date | None
    phones: tuple[str, ...]  # E.164


def _dates(found: re.Match[str], today: date) -> tuple[date, ...]:
    parts = found.groupdict()
    month = int(parts["m"]) if parts.get("m") else _MONTHS[parts["name"][:3].lower()]
    years = ((1900 + int(parts["y"]), 2000 + int(parts["y"])) if len(parts["y"]) == 2
             else (int(parts["y"]),))
    read = []
    for year in years:
        try:
            read.append(date(year, month, int(parts["d"])))
        except ValueError:
            continue
    return tuple(d for d in read if date(1900, 1, 1) <= d <= today)


def read(query: str, today: date) -> Typed:
    """``query`` with its date of birth and phone number taken out; what is left are words."""
    rest = query
    dates: tuple[date, ...] = ()
    phone: str | None = None
    for pattern in _DATES:
        found = pattern.search(rest)
        if found and (dates := _dates(found, today)):
            rest = f"{rest[:found.start()]} {rest[found.end():]}"
            break
    if called := _PHONE.search(rest):
        digits = re.sub(r"\D", "", called.group())
        if len(digits) == 10 or digits.startswith("1"):
            phone = f"+1{digits[-10:]}"
            rest = f"{rest[:called.start()]} {rest[called.end():]}"
    words = (w.strip(",;") for w in rest.lower().split())
    return Typed(tuple(w for w in words if w), dates, phone)


def fold(text: str) -> str:
    """Letters and digits only, without case or accents: ``O’Brien`` and ``obrien`` are one."""
    plain = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in plain if c.isalnum())


def _allowed(word: str) -> int:
    return 0 if len(word) < 4 else 1 if len(word) < 6 else 2


def _word_slips(word: str, name: str, allowed: int) -> int | None:
    """The fewest slips between ``word`` and a start of ``name`` about as long as it (or the
    whole name), or None when too many."""
    if name.startswith(word):
        return 0
    if not allowed or len(name) < len(word) - allowed:
        return None
    # Optimal string alignment; the last row holds the distance to every start of the name.
    before: list[int] = []
    row = list(range(len(name) + 1))
    for i, a in enumerate(word, 1):
        new = [i]
        for j, b in enumerate(name, 1):
            cost = min(row[j] + 1, new[j - 1] + 1, row[j - 1] + (a != b))
            if i > 1 and j > 1 and a == name[j - 2] and word[i - 2] == b:
                cost = min(cost, before[j - 2] + 1)
            new.append(cost)
        before, row = row, new
    # A start much shorter than what was typed is no match: "tholmn" isn't "thom".
    found = min(row[min(len(word) - 1, len(name)):])
    return found if found <= allowed else None


def _digit_slip(a: str, b: str) -> bool:
    """One digit wrong, or two neighbours swapped."""
    differ = [i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]
    return len(differ) == 1 or (len(differ) == 2 and differ[1] == differ[0] + 1
                                and a[differ[0]] == b[differ[1]] and a[differ[1]] == b[differ[0]])


def _date_slips(typed: date, born: date) -> int | None:
    if typed == born:
        return 0
    turned = (typed.year, typed.month, typed.day) == (born.year, born.day, born.month)
    return 1 if turned or _digit_slip(f"{typed:%Y%m%d}", f"{born:%Y%m%d}") else None


def _readings(words: Sequence[str]) -> Iterator[list[tuple[str, int]]]:
    """Each word with the slips it may have: as typed, and with one space taken out (``mc
    donald``). A joined word is already a guess, so it may have one slip at most."""
    each = [(w, _allowed(w)) for w in words]
    yield each
    for i in range(len(words) - 1):
        joined = words[i] + words[i + 1]
        yield [*each[:i], (joined, min(1, _allowed(joined))), *each[i + 2:]]


def _names_slips(words: Sequence[str], who: Candidate) -> int | None:
    parts = {fold(p) for name in who.names for p in name}
    for name in who.names:  # the space left out: "lindathompson", "thompsonlinda"
        if len(name) > 1:
            parts |= {fold(name[0] + name[-1]), fold(name[-1] + name[0])}
    parts.discard("")
    best: int | None = None
    for reading in _readings([f for f in map(fold, words) if f]):
        total = 0
        for word, allowed in reading:
            near = [s for p in parts if (s := _word_slips(word, p, allowed)) is not None]
            if not near and not fold(who.mrn).startswith(word):
                break
            total += min(near, default=0)
        else:
            best = total if best is None else min(best, total)
    return best


def slips(typed: Typed, who: Candidate) -> int | None:
    """How many slips away ``who`` is from what was typed, or None when not near. Without a
    word there is nothing near: a wrong date or number alone finds nobody."""
    if not any(map(fold, typed.words)):
        return None
    total = _names_slips(typed.words, who)
    if total is None:
        return None
    if typed.birth_dates:
        near = [s for d in typed.birth_dates if who.birth_date is not None
                and (s := _date_slips(d, who.birth_date)) is not None]
        if not near:
            return None
        total += min(near)
    if typed.phone is not None:
        if typed.phone not in who.phones:
            if not any(len(p) == len(typed.phone) and _digit_slip(typed.phone, p)
                       for p in who.phones):
                return None
            total += 1
    return total
