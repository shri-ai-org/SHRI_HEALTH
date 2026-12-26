"""The stroke flowsheet's fixed rules (#635 W8): the two scales and what a valid entry is, when a
score means possible deterioration, and when the next neuro check is late. Plain code with its
tests, never AI (D99); nothing here reads the database.

- **Scales.** The NIH Stroke Scale's 15 items and the Glasgow Coma Scale's 3, with their LOINC 2.83
  codes (looked up in the loaded table) and limits. The NIHSS limits, and the items that may be
  "untestable" (arms, legs, limb ataxia, dysarthria), are the NINDS form's (March 2025).
- **Deterioration.** The NIHSS is ``nihss_rise`` (4) or more above the visit's best total so far,
  or the GCS ``gcs_fall`` (2) or more below it. Only totals with the same items scored are
  compared: an untestable item changes what a total can reach, so it would raise or hide a
  warning by itself. A total is compared only with earlier ones: two at the same minute disagree,
  they don't show a change. One warning per episode: the next is raised when the score gets worse
  still, or again after it had recovered, not for every check that stays the same.
- **Late checks.** ``late`` from the time it's due, ``overdue`` from 10 minutes after.

The points are settings (``Limits``), so a practice's clinicians can change them without code.
"""

from __future__ import annotations

import os
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from app.core.errors import field_error

Kind = Literal["nihss", "gcs"]
Rule = Literal["nihss-rise", "gcs-fall"]
NotTestable = Literal["intubated", "eyes-swollen-shut", "sedated-or-paralyzed",
                      "amputation-or-joint-fusion", "language-barrier", "other"]
CheckStatus = Literal["waiting", "late", "overdue"]


@dataclass(frozen=True)
class Item:
    display: str
    lowest: int
    highest: int
    may_be_untestable: bool = False


@dataclass(frozen=True)
class Scale:
    code: str  # the total's LOINC code
    display: str
    lowest: int
    highest: int
    items: Mapping[str, Item]  # in the scale's own order


SCALES: Mapping[str, Scale] = {
    "nihss": Scale("72089-6", "Total score [NIH Stroke Scale]", 0, 42, {
        "70184-7": Item("Level of consciousness", 0, 3),
        "70185-4": Item("LOC questions", 0, 2),
        "70186-2": Item("LOC commands", 0, 2),
        "70187-0": Item("Best gaze", 0, 2),
        "70188-8": Item("Visual", 0, 3),
        "70189-6": Item("Facial palsy", 0, 3),
        "70190-4": Item("Motor left arm", 0, 4, True),
        "70967-5": Item("Motor right arm", 0, 4, True),
        "70191-2": Item("Motor left leg", 0, 4, True),
        "70968-3": Item("Motor right leg", 0, 4, True),
        "70192-0": Item("Limb ataxia", 0, 2, True),
        "70193-8": Item("Sensory", 0, 2),
        "70194-6": Item("Best language", 0, 3),
        "70195-3": Item("Dysarthria", 0, 2, True),
        "70196-1": Item("Extinction and inattention", 0, 2),
    }),
    "gcs": Scale("9269-2", "Glasgow coma score total", 3, 15, {
        "9267-6": Item("Eye opening", 1, 4, True),
        "9270-0": Item("Verbal", 1, 5, True),
        "9268-4": Item("Motor", 1, 6, True),
    }),
}


@dataclass(frozen=True)
class Scored:
    """One item as sent: a score or why there's none."""
    code: str
    value: int | None = None
    not_testable: NotTestable | None = None


def problems(kind: str, total: int, items: Sequence[Scored]) -> list[dict[str, str]]:
    """What is wrong with an entry, with the contract's field codes; empty when it's valid."""
    scale = SCALES[kind]
    errors: list[dict[str, str]] = []
    given: dict[str, Scored] = {}
    for i, item in enumerate(items):
        at = f"/items/{i}"
        known = scale.items.get(item.code)
        if known is None:
            errors.append(field_error("body", f"{at}/code", "not-allowed-value"))
            continue
        if item.code in given:
            errors.append(field_error("body", f"{at}/code", "conflicting-fields"))
            continue
        given[item.code] = item
        if item.value is None and item.not_testable is None:
            errors.append(field_error("body", f"{at}/value", "required"))
        elif item.value is not None and item.not_testable is not None:
            errors.append(field_error("body", f"{at}/notTestable", "conflicting-fields"))
        elif item.not_testable is not None and not known.may_be_untestable:
            errors.append(field_error("body", f"{at}/notTestable", "not-allowed-value"))
        elif item.value is not None and not known.lowest <= item.value <= known.highest:
            errors.append(field_error("body", f"{at}/value", "out-of-range"))
    if errors:
        return errors
    scores = [item.value for item in given.values() if item.value is not None]
    if len(given) < len(scale.items) or not scores:
        return [field_error("body", "/items", "required")]
    if sum(scores) != total:  # each item in its limits, so the total is in the scale's too
        return [field_error("body", "/total", "out-of-range")]
    return []


# ------------------------------------------------------------------------------ deterioration
NIHSS_RISE_ENV = "SHRI_FLOWSHEET_NIHSS_RISE_POINTS"
GCS_FALL_ENV = "SHRI_FLOWSHEET_GCS_FALL_POINTS"


@dataclass(frozen=True)
class Limits:
    nihss_rise: int = 4
    gcs_fall: int = 2

    def __post_init__(self) -> None:
        if not 1 <= self.nihss_rise <= 42 or not 1 <= self.gcs_fall <= 12:
            raise ValueError("a deterioration limit is at least 1 point, and within the scale")


def limits_from_env(env: Mapping[str, str] | None = None) -> Limits:
    """The server's limits; unset means the defaults. A value that isn't a number, or is out of
    the scale, stops the API from starting rather than silence the warnings."""
    env = os.environ if env is None else env
    return Limits(nihss_rise=int(env.get(NIHSS_RISE_ENV) or Limits.nihss_rise),
                  gcs_fall=int(env.get(GCS_FALL_ENV) or Limits.gcs_fall))


@dataclass(frozen=True)
class Reading:
    """One total of the visit. ``scored``: the codes of the items that have a score."""
    entry_id: UUID
    kind: Kind
    total: int
    effective_at: datetime
    recorded_at: datetime
    scored: frozenset[str]


@dataclass(frozen=True)
class Deterioration:
    rule: Rule
    best: Reading
    latest: Reading
    change: int


#: Totals that can be compared: one scale, with the same items scored.
type _Group = tuple[Kind, frozenset[str]]


def _worse_by(kind: Kind, than: int, total: int) -> int:
    """How many points worse ``total`` is; negative when it's better."""
    return total - than if kind == "nihss" else than - total


def deteriorations(readings: Sequence[Reading], limits: Limits) -> list[Deterioration]:
    """Every warning these readings of one visit call for, in time order. Worked out from all of
    them each time, so a late or corrected entry gives the same answer as one entered in order."""
    found: list[Deterioration] = []
    best: dict[_Group, Reading] = {}
    warned: dict[_Group, Reading] = {}
    waiting: dict[_Group, list[Reading]] = {}  # at the latest minute, not yet a "best so far"
    for r in sorted(readings, key=lambda r: (r.effective_at, r.recorded_at, str(r.entry_id))):
        group = (r.kind, r.scored)
        if waiting.get(group) and waiting[group][0].effective_at < r.effective_at:
            for earlier in waiting.pop(group):
                if group not in best or _worse_by(r.kind, best[group].total, earlier.total) < 0:
                    best[group] = earlier
        so_far = best.get(group)
        if so_far is not None:
            change = _worse_by(r.kind, so_far.total, r.total)
            if change < (limits.nihss_rise if r.kind == "nihss" else limits.gcs_fall):
                warned.pop(group, None)
            elif group not in warned or _worse_by(r.kind, warned[group].total, r.total) > 0:
                found.append(Deterioration("nihss-rise" if r.kind == "nihss" else "gcs-fall",
                                           so_far, r, change))
                warned[group] = r
        waiting.setdefault(group, []).append(r)
    return found


def not_comparable(readings: Iterable[Reading]) -> set[UUID]:
    """The readings that follow an earlier one of their scale, but none with the same items
    scored: "not comparable (different items tested)". They raise and hide no warning."""
    found, earlier = set(), list(readings)
    for r in earlier:
        before = [o.scored for o in earlier
                  if o.kind == r.kind and o.effective_at < r.effective_at]
        if before and r.scored not in before:
            found.add(r.entry_id)
    return found


def unsettled(corrections: Mapping[UUID, UUID], pending: Collection[UUID]) -> set[UUID]:
    """The corrected entries whose newest correction nobody has verified yet. ``corrections``: each
    correction's ID and the entry it replaces; ``pending``: the entries that are pending."""
    by_replaced = {old: new for new, old in corrections.items()}
    found = set()
    for entry in by_replaced:
        newest = entry
        while newest in by_replaced:
            newest = by_replaced[newest]
        if newest in pending:
            found.add(entry)
    return found


# -------------------------------------------------------------------------------- late checks
OVERDUE_AFTER = timedelta(minutes=10)


def check_status(next_due_at: datetime, now: datetime) -> CheckStatus:
    if now < next_due_at:
        return "waiting"
    return "late" if now < next_due_at + OVERDUE_AFTER else "overdue"
