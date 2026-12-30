"""Care gaps for one patient (migration 0034): ``admin.care_gaps(patient, as_of)`` through the
caller's session, so the clinic and its row security are the request's own.

Each active platform rule whose population includes the patient on ``as_of`` comes back once,
``met``, ``due`` (within 30 days of its interval ending), ``overdue`` (past it, or never done) or
``unknown`` (a matching record with no readable date, or a chart without the date of birth or
sex the rule needs), always with a reason, with the records it rests on and the guideline it
follows. Every platform rule is still ``to-be-reviewed-by-a-clinician``: show that with the
result.

The records come back typed (``RecordRef``: FHIR resource type and ID), as contract #493's
``CareGapRecordRef`` (``resourceType``, ``resourceId``): ``evidence`` the records that show it
done (the latest first; Observation, Procedure or Immunization), ``population_evidence`` the
Conditions that put the patient in scope.

The function reads the chart as the caller; break-glass for a restricted chart (D37) is the
caller's check, as for any chart read. A patient the session can't see gives an empty list.

Given the asker (``user``), a gap resting on a record that carries a sensitivity label the
asker may not see on this chart (``labelled_records.sees_label``) is left out whole, as if the
rule didn't apply: its status, reason and dates too. A record's labels are its own and, for a
result, its report's.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.sensitivity import SENSITIVE_LABELS
from app.db import labelled_records

#: The statuses ``admin.care_gaps`` returns.
STATUSES = ("met", "due", "overdue", "unknown")
#: The FHIR resource types a care gap's records can have.
RESOURCE_TYPES = ("Observation", "Procedure", "Immunization", "Condition")


@dataclass(frozen=True)
class RecordRef:
    """A chart record a care gap rests on: contract #493's ``CareGapRecordRef``."""
    resource_type: str                # Observation | Procedure | Immunization | Condition
    resource_id: uuid.UUID


def _refs(ids: list[uuid.UUID], types: list[str]) -> tuple[RecordRef, ...]:
    """The function returns each record's ID and type in two arrays, in the same order."""
    return tuple(RecordRef(t, i) for i, t in zip(ids, types, strict=True))


@dataclass(frozen=True)
class CareGap:
    rule_code: str
    rule_name: str
    status: str                       # met | due | overdue | unknown
    status_reason: str                # never None: every status says why
    last_done: date | None
    next_due: date | None             # None: never done, once is enough, or at the next visit
    evidence: tuple[RecordRef, ...]   # Observation, Procedure or Immunization, the latest first
    population_evidence: tuple[RecordRef, ...]   # the Conditions that put the patient in scope
    source_text: str
    source_citation: str
    review_status: str


#: Each record's labels by its FHIR type: its own and, for a result, its reports'.
_LABELS = text("""
SELECT 'Observation' AS kind, o.id, o.meta_security AS labels FROM clinical.observation o
 WHERE o.id = ANY(CAST(:observations AS uuid[]))
UNION ALL
SELECT 'Observation', l.observation_id, r.meta_security FROM clinical.diagnostic_report_result l
  JOIN clinical.diagnostic_report r ON r.id = l.diagnostic_report_id
 WHERE l.observation_id = ANY(CAST(:observations AS uuid[]))
UNION ALL
SELECT 'Procedure', p.id, p.meta_security FROM clinical.procedure p
 WHERE p.id = ANY(CAST(:procedures AS uuid[]))
UNION ALL
SELECT 'Immunization', i.id, i.meta_security FROM clinical.immunization i
 WHERE i.id = ANY(CAST(:immunizations AS uuid[]))
UNION ALL
SELECT 'Condition', c.id, c.meta_security FROM clinical.condition c
 WHERE c.id = ANY(CAST(:conditions AS uuid[]))""")


async def care_gaps(db: AsyncSession, patient_id: uuid.UUID,
                    as_of: date | None = None, *, user: CurrentUser | None = None
                    ) -> list[CareGap]:
    """The patient's care gaps on ``as_of`` (None: today in the clinic's time zone), ordered by
    rule code. With ``user``, only the gaps that rest on no record carrying a sensitivity label
    the user may not see (the module's docstring)."""
    rows = (await db.execute(text(
        "SELECT rule_code, rule_name, status, status_reason, last_done, next_due, evidence, "
        "evidence_types, population_evidence, population_evidence_types, source_text, "
        "source_citation, review_status "
        "FROM admin.care_gaps(CAST(:patient AS uuid), CAST(:as_of AS date))"),
        {"patient": patient_id, "as_of": as_of})).all()
    gaps = [CareGap(rule_code=r.rule_code, rule_name=r.rule_name, status=r.status,
                    status_reason=r.status_reason, last_done=r.last_done, next_due=r.next_due,
                    evidence=_refs(r.evidence, r.evidence_types),
                    population_evidence=_refs(r.population_evidence,
                                              r.population_evidence_types),
                    source_text=r.source_text, source_citation=r.source_citation,
                    review_status=r.review_status) for r in rows]
    if user is None:
        return gaps
    return await _shown(db, user, patient_id, gaps)


async def _shown(db: AsyncSession, user: CurrentUser, patient_id: uuid.UUID,
                 gaps: list[CareGap]) -> list[CareGap]:
    """The gaps whose records carry no sensitivity label the user may not see. A record of a
    type not read here counts as carrying every one."""
    refs = {r for g in gaps for r in (*g.evidence, *g.population_evidence)}
    if not refs:
        return gaps
    ids = {kind: [r.resource_id for r in refs if r.resource_type == kind]
           for kind in RESOURCE_TYPES}
    labels: dict[RecordRef, set[str]] = {
        r: (set() if r.resource_type in RESOURCE_TYPES else set(SENSITIVE_LABELS))
        for r in refs}
    rows = await db.execute(_LABELS, {"observations": ids["Observation"],
                                      "procedures": ids["Procedure"],
                                      "immunizations": ids["Immunization"],
                                      "conditions": ids["Condition"]})
    for row in rows:
        labels[RecordRef(row.kind, row.id)].update(row.labels)
    carried = set().union(*labels.values())
    hidden = set(await labelled_records.hidden_labels(db, user, patient_id, carried))
    return [g for g in gaps
            if not any(labels[r] & hidden for r in (*g.evidence, *g.population_evidence))]
