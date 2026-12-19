"""The follow-up plan's own lines and its one draft (D127, D98).

**Lines.** ``follow-up-plan`` answers from the chart and the rule lines (care gaps with their next
due dates, the medication rules), plus what only a plan needs, read here through each owning
module's service as the asker (``api.plan_reader``):

* the patient's **upcoming appointments** (``appointments:read``; facility scope, D37), each
  citing its Appointment;
* the **supply of each active prescription** (``prescriptions:read``): days' supply and refills
  from the prescription, counted from the date it was prescribed, each citing its
  MedicationRequest;
* the **HbA1c's last values** (``results:read``, final results only), each citing its
  Observation.

A part the asker may not read is named in ``unavailable`` ("... (no permission)"), never
presented as "nothing found".

**The draft.** :func:`actions` proposes at most one ``follow-up`` (``SuggestedAction``), by a
fixed rule, never by the model (D99): only when the question names a visit (D98); its interval
is the booked revisit after the visit when there is one, else the earliest care-gap due date or
prescription run-out after the visit. It cites the lines it rests on. ``canCreateDraft`` is true
for MD and APP only (D127); nothing is created and no reminder is set until the clinician
confirms it through ``setFollowUpRequest``.
"""
from __future__ import annotations

import datetime as dt
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser

from .schemas import LabTrend, SourceRef
from .summary import ChartLine

#: The roles that may confirm a follow-up draft (D127).
DRAFT_ROLES = frozenset({"MD", "APP"})
#: Appointment statuses that still lie ahead.
UPCOMING = ("booked", "arrived", "checked-in")
#: How many of the HbA1c's latest values the plan cites.
LAB_POINTS = 3
MAX_WEEKS = 104
_TEXT_MAX = 500
_SOURCES_MAX = 20


@dataclass(frozen=True)
class Upcoming:
    appointment_id: UUID
    day: dt.date            # in the facility's time zone (D40)
    type_name: str
    provider: str | None
    status: str


@dataclass(frozen=True)
class Supply:
    medication_id: UUID
    name: str
    prescribed_on: dt.date
    days_supply: int
    refills: int

    @property
    def runs_out(self) -> dt.date:
        return self.prescribed_on + dt.timedelta(days=self.days_supply * (1 + self.refills))


@dataclass(frozen=True)
class PlanFacts:
    visit_day: dt.date | None = None
    appointments: tuple[Upcoming, ...] = ()
    supplies: tuple[Supply, ...] = ()
    lab: LabTrend | None = None
    unavailable: tuple[str, ...] = ()


#: ``api.plan_reader``: (db, user, patient, visit or None) -> PlanFacts.
PlanReader = Callable[[AsyncSession, CurrentUser, UUID, UUID | None], Awaitable[PlanFacts]]


@dataclass(frozen=True)
class PlanLines:
    lines: tuple[ChartLine, ...]
    #: Per line: ("appointment" | "supply" | "lab", the date it is about, what to check).
    kinds: tuple[tuple[str, dt.date, str], ...]


def lines(facts: PlanFacts) -> PlanLines:
    """The plan's lines; the reader gives only appointments from today on (facility time)."""
    out: list[ChartLine] = []
    kinds: list[tuple[str, dt.date, str]] = []
    for a in sorted(facts.appointments, key=lambda a: a.day):
        if a.status not in UPCOMING:
            continue
        with_whom = f", with {a.provider}" if a.provider else ""
        out.append(ChartLine(
            f"Upcoming appointment: {a.day.isoformat()}, {a.type_name}{with_whom}, {a.status}",
            SourceRef("Appointment", a.appointment_id), f"Appointment of {a.day.isoformat()}"))
        kinds.append(("appointment", a.day, ""))
    for s in facts.supplies:
        refills = "no refills" if s.refills == 0 else f"{s.refills} refill(s)"
        out.append(ChartLine(
            f"Prescription supply: {s.name}: {s.days_supply} days' supply with {refills}, "
            f"prescribed {s.prescribed_on.isoformat()}; the supply runs out about "
            f"{s.runs_out.isoformat()}", SourceRef("MedicationRequest", s.medication_id),
            "Prescription"))
        kinds.append(("supply", s.runs_out, f"renewal of {s.name}"))
    if facts.lab is not None:
        for p in facts.lab.points[-LAB_POINTS:]:
            day = p.effective_at.date()
            flag = f" ({p.interpretation})" if p.interpretation else ""
            out.append(ChartLine(
                f"Lab value: {facts.lab.display} {p.value} {p.unit} on {day.isoformat()}{flag}"
                .replace("  ", " "), SourceRef("Observation", p.observation_id),
                f"{facts.lab.display} of {day.isoformat()}"[:120]))
            kinds.append(("lab", day, facts.lab.display))
    return PlanLines(tuple(out), tuple(kinds))


def can_create_draft(user: CurrentUser) -> bool:
    return bool(DRAFT_ROLES & set(user.roles)) and user.can("encounters:update")


def actions(*, user: CurrentUser, encounter_id: UUID | None, visit_day: dt.date | None,
            chart_lines: Sequence[ChartLine], plan_start: int,
            kinds: Sequence[tuple[str, dt.date, str]], rule_ids: Sequence[str | None],
            rule_due: Sequence[dt.date | None]) -> list[dict[str, Any]]:
    """The one ``follow-up`` draft, by the fixed rule in the module docstring; ``[]`` when there
    is no visit or nothing to time it by. ``chart_lines`` is the whole chart the answer cites;
    the plan's lines start at ``plan_start``; ``rule_ids`` and ``rule_due`` run over the whole
    chart too (None where a line has no rule or no due date)."""
    if encounter_id is None or visit_day is None:
        return []
    after = [(day, plan_start + i, kind) for i, (kind, day, _) in enumerate(kinds)
             if day > visit_day and kind != "lab"]
    due = [(day, i, "care-gap") for i, day in enumerate(rule_due)
           if day is not None and day > visit_day]
    booked = sorted(x for x in after if x[2] == "appointment")
    target = booked[0] if booked else min(
        [x for x in after if x[2] == "supply"] + due, default=None)
    if target is None:
        return []
    day, line, why = target
    weeks = max(1, min(MAX_WEEKS, round((day - visit_day).days / 7)))
    # What to check at it: the care gaps due and the supplies running out by then, and the lab.
    cited = [line]
    checks: list[str] = []
    for i, d in enumerate(rule_due):
        if d is not None and d <= day:
            cited.append(i)
            checks.append(chart_lines[i].label.removeprefix("Care-gap rule: "))
    for i, (kind, d, check) in enumerate(kinds):
        if kind == "supply" and d <= day + dt.timedelta(days=7):
            cited.append(plan_start + i)
            checks.append(check)
    labs = [(plan_start + i, check) for i, (kind, _, check) in enumerate(kinds) if kind == "lab"]
    if labs:
        cited.append(labs[-1][0])
        checks.append(labs[-1][1])
    reason = {"appointment": f"the revisit already booked for {day.isoformat()}",
              "supply": f"the prescription supply that runs out about {day.isoformat()}",
              "care-gap": f"care due by {day.isoformat()}"}[why]
    text = f"Follow-up visit in {weeks} week{'s' if weeks != 1 else ''}, matching {reason}."
    if checks:
        text += " To check at it: " + "; ".join(dict.fromkeys(checks)) + "."
    action: dict[str, Any] = {
        "sequence": 1, "kind": "follow-up", "text": text[:_TEXT_MAX],
        "followUpWeeks": weeks, "canCreateDraft": can_create_draft(user),
        "sources": [{"resourceType": chart_lines[i].source.resource_type,
                     "resourceId": str(chart_lines[i].source.resource_id),
                     "label": chart_lines[i].label}
                    for i in dict.fromkeys(cited)][:_SOURCES_MAX]}
    rule = rule_ids[line] if why == "care-gap" and line < len(rule_ids) else None
    if rule:
        action["ruleId"] = rule
    return [action]
