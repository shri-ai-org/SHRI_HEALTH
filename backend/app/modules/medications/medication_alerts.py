"""`listMedicationAlerts` (D127): the fixed medication rules (medication_rules.py) on the patient's
active medication list against their latest results. Computed on every read; nothing is stored.

- The chart check comes first (404, or 403 `break-glass-required`, D37).
- Results are read through Anand's timeline helper (`db/timeline.lab_series`) as the caller:
  `results:read`, the chart check and final results only. Without `results:read` a rule that
  needs a result is not run and the list is `partial`; an alert never shows a result the
  caller could not open directly.
- A result is read only when a medication on the list makes its rule apply.
- `evaluated` lists every rule that ran, fired or not, with the records it read: the
  medications it looked at and the results it compared, each with its date in the clinic's
  time zone (#550). Only IDs and dates: nothing here is logged.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.db import timeline

from . import medication_rules as mr
from . import schemas
from .repository import MedicationRepository

#: (db, user, patient, LOINC code) → the results oldest first, or None when the caller may not
#: read results.
LabReader = Callable[[AsyncSession, CurrentUser, UUID, str],
                     Awaitable[Sequence[mr.LabValue] | None]]
ChartCheck = Callable[[AsyncSession, CurrentUser, UUID], Awaitable[object]]

LIST_MAX = 100  # active medications looked at
INPUTS_MAX = 20  # MedicationRuleEvaluation.inputs maxItems


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _day(moment: datetime | None, zone: ZoneInfo) -> date | None:
    if moment is None:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone(zone).date()


def _evaluation(e: mr.Evaluation, zone: ZoneInfo) -> schemas.MedicationRuleEvaluation:
    """The results it compared always; the medications it looked at up to the limit."""
    labs = [schemas.MedicationRuleInput(resource_type="Observation", resource_id=v.observation_id,
                                        effective_date=_day(v.at, zone)) for v in e.labs]
    room = max(INPUTS_MAX - len(labs), 0)
    medications = [schemas.MedicationRuleInput(resource_type="MedicationRequest",
                                               resource_id=m.id,
                                               effective_date=_day(m.recorded_at, zone))
                   for m in e.medications[:room]]
    return schemas.MedicationRuleEvaluation(
        rule_id=e.rule_id, fired=e.fired, inputs=medications + labs,
        source=schemas.GuidanceSource(text=e.source_text, citation=e.source_citation))


async def read_labs(db: AsyncSession, user: CurrentUser, patient_id: UUID, code: str
                    ) -> Sequence[mr.LabValue] | None:
    if not user.can("results:read"):
        return None
    series = await timeline.lab_series(db, patient_id, code, user=user)
    return [mr.LabValue(p.observation_id, p.value, p.unit, p.date)
            for p in series.points if p.value is not None]


async def list_medication_alerts(db: AsyncSession, repo: MedicationRepository,
                                 check: ChartCheck, labs: LabReader, user: CurrentUser,
                                 patient_id: UUID) -> schemas.MedicationRuleAlertList:
    await check(db, user, patient_id)
    rows = await repo.medications(db, patient_id, ["active"], limit=LIST_MAX, offset=0)
    codes = {r.drug.code for r in rows if r.drug.code}
    found = await repo.drug_ingredients(db, codes)
    medications = [mr.Medication(r.id, r.drug.display or r.drug.text or "A medication",
                                 found.get(r.drug.code, frozenset()) if r.drug.code
                                 else frozenset(), r.recorded_at)
                   for r in rows]
    wanted = {mr.RULE_INPUTS[rule] for rule in mr.RULE_INPUTS
              if mr.applies(rule, medications)}
    results = {code: await labs(db, user, patient_id, code) for code in sorted(wanted)}
    alerts, partial, evaluations = mr.evaluate(medications, results)
    zone = _zone(await repo.practice_time_zone(db))
    return schemas.MedicationRuleAlertList(
        patient_id=patient_id, evaluated_at=datetime.now(UTC), partial=partial,
        alerts=[schemas.MedicationRuleAlert(
            rule_id=a.rule_id, kind=a.kind, severity=a.severity, message=a.message,
            medication_id=a.medication_id, observation_id=a.observation_id,
            source=schemas.GuidanceSource(text=a.source_text, citation=a.source_citation))
            for a in alerts],
        evaluated=[_evaluation(e, zone) for e in evaluations])
