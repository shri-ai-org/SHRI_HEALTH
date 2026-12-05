"""The fixed rules' results as the Copilot's chart lines (D99, D127): care gaps and medication
rules, for ``chart_answers.create``'s ``read_rules`` hook.

**The rules are never AI.** Care gaps are computed by Anand's rules (``admin.care_gaps()``, #484)
behind ``listCareGaps`` (contracts/openapi/modules/history.yaml, #493); medication rules by
Thulasi's medications service behind ``listMedicationAlerts`` (medications.yaml, #492). This
module only turns their results, as those contracts shape them, into numbered lines the model may
explain: one line per result that fires, in the rule's own words (its code, name, status or
severity, reason or message, dates and public-domain source), tied to its rule (``rule_ids``) and
to a record it rests on. Nothing is added, ranked or left out here, except a care gap that is
``met`` (the rule didn't fire).

**Ran, nothing fired (Vimal, 5 Dec).** When a kind's rules ran and none fired, the model gets one
line for that kind that starts with "Checked:", so "ran, found nothing" is never confused with
"didn't run" (which stays in ``unavailable``). It says only what the contract states:
- care gaps, every rule ``met``: the rule IDs, each rule's last-done date, "as of" the newest of
  them (else the evaluation date), citing the newest record that shows one done; no rule
  applying (an empty list): "no care-gap rule applies", as of the evaluation date, citing the
  patient (the contract doesn't name the rules that didn't apply);
- medication rules, no alert: "no concerns found by the medication rules", as of the evaluation
  date, citing the patient. ``MedicationRuleAlertList`` names neither the rules it ran nor the
  records they read when nothing fires, so the line says that rather than guess.

**Which record a line cites.** A care gap: the latest record that shows it done, else the record
that makes the rule apply (for example the diabetes Condition), else the patient (an age-only
rule never done). A medication alert: the result behind it (Observation) when there is one, else
the medication list entry (MedicationRequest, D28).

**Reading.** :func:`reader` builds the hook: ``(db, user, patient_id, intent) -> RuleLines``.
``medication-concerns`` reads the medication rules, ``care-gaps`` the care gaps, and
``investigations`` and ``follow-up-plan`` both. Each kind is read through an injectable source,
the owning module's service, which applies its own permission, facility scope and
restricted-chart check (D37) and leaves out a rule whose inputs the caller may not read
(``partial``). Until that service exists the source is missing and the kind is named in
``unavailable`` ("... (not available yet)"), never presented as "no results". A role without
the operation's permission, or a source that refuses, is "not available" too, so one part the
asker may not read never fails the whole answer.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.errors import Forbidden, NotFound

from .chart_answers import RuleLines
from .schemas import SourceRef
from .summary import ChartLine

CARE_GAPS = "care-gap results"
MEDICATION_RULES = "medication rule results"
#: The permission each contract operation names (x-permission).
CARE_GAPS_PERMISSION = "problems:read"          # listCareGaps, history.yaml
MEDICATION_RULES_PERMISSION = "medications:read"   # listMedicationAlerts, medications.yaml
#: Which kinds each rule intent reads (chart_answers.RULE_INTENTS).
KINDS: dict[str, tuple[str, ...]] = {
    "medication-concerns": (MEDICATION_RULES,),
    "care-gaps": (CARE_GAPS,),
    "investigations": (CARE_GAPS, MEDICATION_RULES),
    "follow-up-plan": (CARE_GAPS, MEDICATION_RULES),
}
_LABEL_MAX = 200     # ai.yaml AiSourceLink.label


# ----------------------------------------------------------- the contracts' shapes (read only)
class _Shape(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore",
                              frozen=True)


class GuidanceSource(_Shape):
    """components/schemas/GuidanceSource.yaml."""
    text: str
    citation: str


class CareGapRecordRef(_Shape):
    """history.yaml CareGapRecordRef."""
    resource_type: str
    resource_id: UUID


class CareGap(_Shape):
    """history.yaml CareGap."""
    rule_id: str
    title: str
    status: Literal["met", "due", "overdue", "unknown"]
    status_reason: str
    last_done_date: date | None = None
    next_due_date: date | None = None
    evidence: tuple[CareGapRecordRef, ...]
    population_evidence: tuple[CareGapRecordRef, ...]
    source: GuidanceSource
    review_status: Literal["to-be-reviewed-by-a-clinician", "reviewed-by-a-clinician"]


class CareGapList(_Shape):
    """history.yaml CareGapList (listCareGaps' 200)."""
    patient_id: UUID
    evaluated_at: datetime
    gaps: tuple[CareGap, ...]
    partial: bool


class MedicationRuleAlert(_Shape):
    """medications.yaml MedicationRuleAlert."""
    rule_id: str
    kind: str                     # x-extensible-enum: renal-function, lab-monitoring
    severity: Literal["info", "warning", "high"]
    message: str
    medication_id: UUID
    observation_id: UUID | None = None
    source: GuidanceSource


class MedicationRuleAlertList(_Shape):
    """medications.yaml MedicationRuleAlertList (listMedicationAlerts' 200)."""
    patient_id: UUID
    evaluated_at: datetime
    alerts: tuple[MedicationRuleAlert, ...]
    partial: bool


def _shape[T: _Shape](model: type[T], result: Any) -> T:
    """A source's result as its contract shape: the owning module's response model (dumped by
    its JSON names) or the response body itself."""
    if isinstance(result, BaseModel):
        result = result.model_dump(mode="json", by_alias=True)
    if not isinstance(result, Mapping):
        raise TypeError(f"{model.__name__}: expected the contract's response body")
    return model.model_validate(result)


def _same_patient(found: UUID, patient_id: UUID) -> None:
    # A result for another chart is a bug in the caller; never explain it.
    if found != patient_id:
        raise ValueError("rule results for another patient")


# --------------------------------------------------------------------------- the lines
_REVIEW = {"to-be-reviewed-by-a-clinician": "Rule not yet reviewed by a clinician.",
           "reviewed-by-a-clinician": "Rule reviewed by a clinician."}


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else text + "."


def care_gap_lines(result: Any, patient_id: UUID) -> RuleLines:
    """One line per care gap that fires (``due``, ``overdue`` or ``unknown``), in the order
    given (overdue first); a ``met`` rule adds none. ``partial`` names the rules left out."""
    found = _shape(CareGapList, result)
    _same_patient(found.patient_id, patient_id)
    lines: list[ChartLine] = []
    rule_ids: list[str | None] = []
    for gap in found.gaps:
        if gap.status == "met":
            continue
        dates = "; ".join(p for p in (
            f"last done {gap.last_done_date.isoformat()}" if gap.last_done_date else "",
            f"next due {gap.next_due_date.isoformat()}" if gap.next_due_date else "") if p)
        text = " ".join(p for p in (
            f"Rule {gap.rule_id} ({gap.title}): {gap.status}.", _sentence(gap.status_reason),
            _sentence(dates[0].upper() + dates[1:]) if dates else "",
            f"Source: {gap.source.text}, {gap.source.citation}.", _REVIEW[gap.review_status])
            if p)
        record = (gap.evidence or gap.population_evidence or (None,))[0]
        source = (SourceRef(record.resource_type, record.resource_id) if record is not None
                  else SourceRef("Patient", patient_id))
        lines.append(ChartLine(text, source, f"Care-gap rule: {gap.title}"[:_LABEL_MAX]))
        rule_ids.append(gap.rule_id)
    if not lines:
        line, rule = _care_gaps_checked(found, patient_id)
        lines.append(line)
        rule_ids.append(rule)
    unavailable = (("some care-gap rules (their records are not readable by this user)",)
                   if found.partial else ())
    return RuleLines(lines=tuple(lines), rule_ids=tuple(rule_ids), unavailable=unavailable)


def medication_alert_lines(result: Any, patient_id: UUID) -> RuleLines:
    """One line per medication rule alert, in the order given (most serious first); the list
    holds only the rules that fired. ``partial`` names the rules left out."""
    found = _shape(MedicationRuleAlertList, result)
    _same_patient(found.patient_id, patient_id)
    lines: list[ChartLine] = []
    rule_ids: list[str | None] = []
    for alert in found.alerts:
        text = (f"Rule {alert.rule_id} ({alert.kind}, severity {alert.severity}): "
                f"{_sentence(alert.message)} Source: {alert.source.text}, "
                f"{alert.source.citation}.")
        source = (SourceRef("Observation", alert.observation_id)
                  if alert.observation_id is not None
                  else SourceRef("MedicationRequest", alert.medication_id))
        lines.append(ChartLine(text, source, f"Medication rule: {alert.rule_id}"[:_LABEL_MAX]))
        rule_ids.append(alert.rule_id)
    if not lines:
        # The contract names neither the rules run nor the records read when none fires.
        lines.append(ChartLine(
            "Checked: no concerns found by the medication rules, as of "
            f"{found.evaluated_at.date().isoformat()} (when they ran). The result does not "
            "name the rules run or the records they read.",
            SourceRef("Patient", patient_id), "Medication rules checked"))
        rule_ids.append(None)
    unavailable = (("some medication rules (their results are not readable by this user)",)
                   if found.partial else ())
    return RuleLines(lines=tuple(lines), rule_ids=tuple(rule_ids), unavailable=unavailable)


def _care_gaps_checked(found: CareGapList, patient_id: UUID) -> tuple[ChartLine, str | None]:
    """The one "Checked:" line when no care-gap rule fires: every rule that applies is met, or
    none applies. The rule ID goes with it only when it covers one rule."""
    evaluated = found.evaluated_at.date().isoformat()
    if not found.gaps:
        return ChartLine(f"Checked: no care-gap rule applies to this patient, as of {evaluated} "
                         "(when the rules ran).", SourceRef("Patient", patient_id),
                         "Care-gap rules checked"), None
    done = [g for g in found.gaps if g.last_done_date is not None]
    newest = max(done, key=lambda g: g.last_done_date or date.min) if done else None
    as_of = (newest.last_done_date.isoformat() if newest and newest.last_done_date
             else f"{evaluated} (when the rules ran)")
    used = "; ".join(
        f"{g.rule_id} last done {g.last_done_date.isoformat()}" if g.last_done_date
        else f"{g.rule_id} with no date given" for g in found.gaps)
    ids = ", ".join(g.rule_id for g in found.gaps)
    record = next((r for g in ([newest] if newest else []) + list(found.gaps)
                   for r in g.evidence + g.population_evidence), None)
    source = (SourceRef(record.resource_type, record.resource_id) if record is not None
              else SourceRef("Patient", patient_id))
    text = (f"Checked: no care gaps found by {ids}, using each rule's records ({used}), "
            f"as of {as_of}.")
    rule = found.gaps[0].rule_id if len(found.gaps) == 1 else None
    return ChartLine(text, source, "Care-gap rules checked"), rule


def merge(*parts: RuleLines) -> RuleLines:
    return RuleLines(lines=tuple(line for p in parts for line in p.lines),
                     rule_ids=tuple(r for p in parts for r in p.rule_ids),
                     unavailable=tuple(u for p in parts for u in p.unavailable))


# --------------------------------------------------------------------------- the reader
#: A rule source: the owning module's service, (db, user, patient) -> its contract's response
#: (model or body). It applies that operation's permission, facility scope and D37 itself.
RuleSource = Callable[[AsyncSession, CurrentUser, UUID], Awaitable[Any]]
#: chart_answers.create's ``read_rules``: (db, user, patient, intent) -> RuleLines.
RulesReader = Callable[[AsyncSession, CurrentUser, UUID, str], Awaitable[RuleLines]]

_KIND = {CARE_GAPS: (CARE_GAPS_PERMISSION, care_gap_lines),
         MEDICATION_RULES: (MEDICATION_RULES_PERMISSION, medication_alert_lines)}


def reader(care_gaps: RuleSource | None = None,
           medication_alerts: RuleSource | None = None) -> RulesReader:
    """The ``read_rules`` hook. A kind whose source is None (its backend isn't built yet) is
    "not available yet"; one the asker's role may not read, or whose source refuses
    (403, 404), is "not available"."""
    sources: dict[str, RuleSource | None] = {CARE_GAPS: care_gaps,
                                             MEDICATION_RULES: medication_alerts}

    async def read(db: AsyncSession, user: CurrentUser, patient_id: UUID,
                   intent: str) -> RuleLines:
        parts: list[RuleLines] = []
        for kind in KINDS.get(intent, ()):
            permission, lines_of = _KIND[kind]
            source = sources[kind]
            if source is None:
                parts.append(RuleLines(unavailable=(f"{kind} (not available yet)",)))
            elif not user.can(permission):
                parts.append(RuleLines(unavailable=(f"{kind} (not readable by this role)",)))
            else:
                try:
                    result = await source(db, user, patient_id)
                except (Forbidden, NotFound):
                    parts.append(RuleLines(unavailable=(f"{kind} (not available)",)))
                else:
                    parts.append(lines_of(result, patient_id))
        return merge(*parts)

    return read
