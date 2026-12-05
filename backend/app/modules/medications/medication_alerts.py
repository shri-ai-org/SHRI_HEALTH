"""`listMedicationAlerts` (D127): the fixed medication rules (medication_rules.py) on the patient's
active medication list against their latest results. Computed on every read; nothing is stored.

- The chart check comes first (404, or 403 `break-glass-required`, D37).
- Results are read through Anand's timeline helper (`db/timeline.lab_series`) as the caller:
  `results:read`, the chart check and final results only. Without `results:read` a rule that
  needs a result is not run and the list is `partial`; an alert never shows a result the
  caller could not open directly.
- A result is read only when a medication on the list makes its rule apply.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime
from uuid import UUID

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
                                 else frozenset())
                   for r in rows]
    wanted = {mr.RULE_INPUTS[rule] for rule in mr.RULE_INPUTS
              if mr.applies(rule, medications)}
    results = {code: await labs(db, user, patient_id, code) for code in sorted(wanted)}
    alerts, partial = mr.run(medications, results)
    return schemas.MedicationRuleAlertList(
        patient_id=patient_id, evaluated_at=datetime.now(UTC), partial=partial,
        alerts=[schemas.MedicationRuleAlert(
            rule_id=a.rule_id, kind=a.kind, severity=a.severity, message=a.message,
            medication_id=a.medication_id, observation_id=a.observation_id,
            source=schemas.GuidanceSource(text=a.source_text, citation=a.source_citation))
            for a in alerts])
