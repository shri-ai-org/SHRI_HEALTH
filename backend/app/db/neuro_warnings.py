"""Deterioration warnings on a visit's NIHSS and GCS scores (#635 W8, contract #670).

A warning is a DetectedIssue: deterministic, severity high, from the platform rule
``nihss-rise`` or ``gcs-fall`` (``admin.cds_rule``, migration 0043), implicating two scores of
one visit, the visit's best total before it and the total that raised it. The rules themselves
(how many points, which totals compare) are the encounters service's (D99); these helpers only
store what it decides, in the request's transaction, and never commit:

- ``raise_neuro_warning(db, rule, best_id, latest_id, detail) -> Written``;
- ``acknowledge_neuro_warning(db, warning_id) -> Written``: the doctor has seen it, a
  mitigation with who and when (the current user's practitioner, the transaction's time);
- ``withdraw_neuro_warning(db, warning_id) -> Written``: a correction means the rule no longer
  holds; status ``cancelled``, with who and when as that version's ``updated_by_user_id`` and
  ``meta_last_updated``. It stays in the list;
- ``neuro_warnings(db, encounter_id) -> list[NeuroWarning]``: the visit's warnings, newest
  first, withdrawn ones included.

Nothing is deleted; an acknowledged warning can still be withdrawn, a withdrawn one can't be
acknowledged.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import fhir_store as fs
from app.db.models.admin.practice import CdsRule
from app.db.models.fhir.clinical import Observation
from app.db.models.fhir.medication import (
    DetectedIssue,
    DetectedIssueImplicated,
    DetectedIssueMitigation,
)

#: Each rule and the total it compares (LOINC): NIHSS rises, GCS falls.
RULE_CODES = {"nihss-rise": "72089-6", "gcs-fall": "9269-2"}
#: The warning's code, in words: no ActCode names a deterioration.
WARNING_TEXT = "Possible neurological deterioration"
#: A scored entry that a warning may compare: pending or verified, never corrected away.
_LIVE = ("preliminary", "final")


@dataclass(frozen=True)
class NeuroWarning:
    id: uuid.UUID
    rule: str
    best_id: uuid.UUID
    latest_id: uuid.UUID
    raised_at: datetime
    version: int
    acknowledged_by_user_id: uuid.UUID | None
    acknowledged_at: datetime | None
    withdrawn_by_user_id: uuid.UUID | None
    withdrawn_at: datetime | None


async def raise_neuro_warning(db: AsyncSession, rule: str, best_id: uuid.UUID,
                              latest_id: uuid.UUID, detail: str) -> fs.Written:
    """A new warning from ``rule``, implicating the best total and the latest one. Both must be
    live (pending or verified) scores of the rule's scale at the same visit, the best taken
    before the latest; ``InvalidInput`` otherwise, or for a blank ``detail``."""
    return await _raise_neuro_warning(db, rule, best_id, latest_id, detail,
                                      await fs._db_now(db))


async def _raise_neuro_warning(db: AsyncSession, rule: str, best_id: uuid.UUID,
                               latest_id: uuid.UUID, detail: str, at: datetime) -> fs.Written:
    """``raise_neuro_warning`` at ``at``: now there; only the demo seed's stroke stay passes the
    time of the score that raised it, which is never before that score."""
    if rule not in RULE_CODES:
        raise fs.InvalidInput(f"unknown deterioration rule: {rule!r}", field="rule")
    if not detail.strip():
        raise fs.InvalidInput("a warning needs its detail", field="detail")
    rows = {o.id: o for o in (await db.execute(
        select(Observation).where(Observation.id.in_((best_id, latest_id))))).scalars()}
    best, latest = rows.get(best_id), rows.get(latest_id)
    if (best is None or latest is None or best_id == latest_id
            or any(o.status not in _LIVE or o.code_code != RULE_CODES[rule]
                   for o in (best, latest))
            or latest.encounter_id is None or best.encounter_id != latest.encounter_id
            or best.effective_date_time is None or latest.effective_date_time is None
            or best.effective_date_time >= latest.effective_date_time):
        raise fs.InvalidInput("a warning compares two live scores of one visit, best first")
    if at < latest.effective_date_time or at > await fs._db_now(db):
        raise fs.InvalidInput("a warning is raised after its latest score, never in the future")
    rule_id = (await db.execute(
        select(CdsRule.id).where(CdsRule.code == rule, CdsRule.is_active)
        .order_by(CdsRule.tenant_id.is_(None)).limit(1))).scalar_one_or_none()
    if rule_id is None:
        raise fs.InvalidInput(f"no active CDS rule {rule!r}", field="rule")
    issue = DetectedIssue(status="final", code_text=WARNING_TEXT, severity="high",
                          patient_id=latest.subject_patient_id,
                          identified_date_time=at, detail=detail.strip(),
                          ext_rule_source="deterministic", ext_cds_rule_id=rule_id)
    db.add(await fs._new(db, issue))
    await db.flush()
    db.add_all(DetectedIssueImplicated(detected_issue_id=issue.id, observation_id=o)
               for o in (best_id, latest_id))
    return await fs._written(db, issue)


async def acknowledge_neuro_warning(db: AsyncSession, warning_id: uuid.UUID) -> fs.Written:
    """The doctor has seen it: a mitigation by the current user's practitioner, now, once.
    ``InvalidTransition`` with ``withdrawn`` or ``acknowledged``."""
    return await _acknowledge_neuro_warning(db, warning_id, await fs._db_now(db))


async def _acknowledge_neuro_warning(db: AsyncSession, warning_id: uuid.UUID, at: datetime
                                     ) -> fs.Written:
    """``acknowledge_neuro_warning`` at ``at``: now there; only the demo seed's stroke stay
    passes an earlier time, never before the warning."""
    issue = await _warning(db, warning_id)
    if issue.status == "cancelled":
        raise fs.InvalidTransition("withdrawn")
    if (await db.execute(select(DetectedIssueMitigation.id).where(
            DetectedIssueMitigation.detected_issue_id == warning_id))).first() is not None:
        raise fs.InvalidTransition("acknowledged")
    if (issue.identified_date_time is not None and at < issue.identified_date_time) \
            or at > await fs._db_now(db):
        raise fs.InvalidInput("an acknowledgement follows its warning and is never in the future")
    user = await fs._practitioner(db)
    db.add(DetectedIssueMitigation(detected_issue_id=warning_id, action_text="Acknowledged",
                                   date=at,
                                   author_practitioner_id=user.practitioner_id,
                                   ext_reason="Seen by the clinician"))
    return await fs._written(db, issue)


async def withdraw_neuro_warning(db: AsyncSession, warning_id: uuid.UUID) -> fs.Written:
    """A correction means the rule no longer holds: ``cancelled``, by the current user, now.
    ``InvalidTransition`` with ``withdrawn`` when it already is."""
    issue = await _warning(db, warning_id)
    if issue.status == "cancelled":
        raise fs.InvalidTransition("withdrawn")
    issue.status = "cancelled"
    return await fs._written(db, issue)


async def neuro_warnings(db: AsyncSession, encounter_id: uuid.UUID) -> list[NeuroWarning]:
    """The visit's warnings, newest first, with who and when for each step."""
    rows = (await db.execute(text(
        "SELECT d.id, r.code AS rule, d.identified_date_time AS raised_at, "
        "       d.meta_version_id AS version, "
        "       (SELECT i.observation_id FROM clinical.detected_issue_implicated i "
        "          JOIN clinical.observation o ON o.id = i.observation_id "
        "         WHERE i.detected_issue_id = d.id "
        "         ORDER BY o.effective_date_time LIMIT 1) AS best_id, "
        "       (SELECT i.observation_id FROM clinical.detected_issue_implicated i "
        "          JOIN clinical.observation o ON o.id = i.observation_id "
        "         WHERE i.detected_issue_id = d.id "
        "         ORDER BY o.effective_date_time DESC LIMIT 1) AS latest_id, "
        "       u.id AS acknowledged_by_user_id, m.date AS acknowledged_at, "
        "       CASE WHEN d.status = 'cancelled' THEN d.updated_by_user_id END "
        "         AS withdrawn_by_user_id, "
        "       CASE WHEN d.status = 'cancelled' THEN d.meta_last_updated END AS withdrawn_at "
        "FROM clinical.detected_issue d "
        "JOIN admin.cds_rule r ON r.id = d.ext_cds_rule_id AND r.code = ANY(:rules) "
        "LEFT JOIN clinical.detected_issue_mitigation m ON m.detected_issue_id = d.id "
        "LEFT JOIN admin.app_user u ON u.practitioner_id = m.author_practitioner_id "
        "WHERE EXISTS (SELECT 1 FROM clinical.detected_issue_implicated i "
        "              JOIN clinical.observation o ON o.id = i.observation_id "
        "              WHERE i.detected_issue_id = d.id AND o.encounter_id = :e) "
        "ORDER BY d.identified_date_time DESC, d.id"),
        {"e": encounter_id, "rules": list(RULE_CODES)})).mappings().all()
    return [NeuroWarning(**r) for r in rows]


async def _warning(db: AsyncSession, warning_id: uuid.UUID) -> DetectedIssue:
    """A deterioration warning, locked; ``ResourceNotFound`` for any other DetectedIssue."""
    issue = await fs._locked(db, DetectedIssue, warning_id, None)
    rule = (await db.execute(select(CdsRule.code).where(
        CdsRule.id == issue.ext_cds_rule_id))).scalar_one_or_none()
    if rule not in RULE_CODES:
        raise fs.ResourceNotFound
    return issue
