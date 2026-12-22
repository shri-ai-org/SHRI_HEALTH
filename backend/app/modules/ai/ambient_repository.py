"""Reads for ambient drafting (#635 Stage 2): recording consents and ambient suggestions.

Both live in tables that exist already, written through Anand's helpers (ambient.py): a
recording consent is a ``clinical.consent`` of kind ``ambient-recording``
(``FhirStore.create_consent``), and a suggestion is an ``admin.ai_suggestion`` with
``target_resource_type`` ``ambient-suggestion`` (``AIRepository.record_suggestion``). RLS shows
the session's own clinic only.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# The SQL below names schemas.AMBIENT_SUGGESTION ("ambient-suggestion") literally; a test
# checks that they agree.
KIND = "ambient-recording"


@dataclass(frozen=True)
class ConsentRow:
    id: UUID
    patient_id: UUID
    agreed_at: datetime
    status: str
    provision: str | None
    created_at: datetime
    user_id: UUID | None
    practitioner_id: UUID | None
    user_name: str | None
    #: The visit the agreement covers (0050); None on one recorded before it named its visit.
    encounter_id: UUID | None = None


@dataclass(frozen=True)
class Visit:
    id: UUID
    patient_id: UUID
    started_at: datetime | None
    ended_at: datetime | None


@dataclass(frozen=True)
class SuggestionRow:
    id: UUID
    encounter_id: UUID
    patient_id: UUID
    content: dict[str, Any]
    confidence: str
    rationale: str
    decision: str
    target_id: UUID | None
    created_at: datetime


_CONSENT = text("""
SELECT c.id, c.patient_id, c.date_time, c.status, c.provision_type, c.created_at,
       c.ext_encounter_id, u.id AS user_id, u.practitioner_id, u.display_name
FROM clinical.consent c
LEFT JOIN admin.app_user u ON u.id = c.created_by_user_id
WHERE c.id = :id AND c.ext_kind = 'ambient-recording'
""")
# The consent recorded after this one for the patient: a deny withdrew it.
_NEXT = text("""
SELECT provision_type, date_time FROM clinical.consent
WHERE patient_id = :patient AND ext_kind = 'ambient-recording' AND created_at > :created
ORDER BY created_at, id LIMIT 1
""")
_VISIT = text("""
SELECT id, subject_patient_id, period_start, period_end FROM clinical.encounter WHERE id = :id
""")
# The visit that was open when the patient agreed (the newest one started by then).
_VISIT_AT = text("""
SELECT id FROM clinical.encounter
WHERE subject_patient_id = :patient AND period_start <= :at
  AND (period_end IS NULL OR period_end >= :at)
ORDER BY period_start DESC, id LIMIT 1
""")
# The visit's standing agreement, the same rule require_consent applies to a draft's consent (#742
# gap, 22 Dec): the newest active permit that names this visit (0050). One recorded before
# consents named their visit counts for the visit that was open when the patient agreed.
_STANDING = text("""
SELECT c.id FROM clinical.consent c
JOIN clinical.encounter e ON e.id = :visit AND e.subject_patient_id = c.patient_id
WHERE c.ext_kind = 'ambient-recording' AND c.status = 'active' AND c.provision_type = 'permit'
  AND (c.ext_encounter_id = e.id
       OR (c.ext_encounter_id IS NULL AND e.period_start IS NOT NULL
           AND c.date_time >= e.period_start
           AND (e.period_end IS NULL OR c.date_time <= e.period_end)))
ORDER BY c.date_time DESC, c.created_at DESC, c.id
LIMIT 1
""")
_NOW = text("SELECT now()")
_SUGGESTIONS = text("""
SELECT s.id, s.encounter_id, s.patient_id, s.content, s.confidence, s.rationale, s.decision,
       s.target_id, s.created_at
FROM admin.ai_suggestion s
WHERE s.encounter_id = :encounter AND s.target_resource_type = 'ambient-suggestion'
  AND (CAST(:decision AS text) IS NULL OR s.decision::text = CAST(:decision AS text))
ORDER BY (s.decision = 'pending') DESC, s.created_at DESC, s.id
LIMIT :limit OFFSET :offset
""")
_SUGGESTION = text("""
SELECT s.id, s.encounter_id, s.patient_id, s.content, s.confidence, s.rationale, s.decision,
       s.target_id, s.created_at
FROM admin.ai_suggestion s
WHERE s.id = :id AND s.target_resource_type = 'ambient-suggestion'
""")


def _suggestion(r: Any) -> SuggestionRow:
    return SuggestionRow(
        id=r["id"], encounter_id=r["encounter_id"], patient_id=r["patient_id"],
        content=dict(r["content"]), confidence=str(r["confidence"]),
        rationale=r["rationale"], decision=str(r["decision"]), target_id=r["target_id"],
        created_at=r["created_at"])


class AmbientRepository:
    async def now(self, db: AsyncSession) -> datetime:
        found: datetime = (await db.execute(_NOW)).scalar_one()
        return found

    async def consent(self, db: AsyncSession, consent_id: UUID) -> ConsentRow | None:
        r = (await db.execute(_CONSENT, {"id": consent_id})).mappings().first()
        if r is None:
            return None
        return ConsentRow(
            id=r["id"], patient_id=r["patient_id"], agreed_at=r["date_time"],
            status=str(r["status"]),
            provision=str(r["provision_type"]) if r["provision_type"] else None,
            created_at=r["created_at"], user_id=r["user_id"],
            practitioner_id=r["practitioner_id"], user_name=r["display_name"],
            encounter_id=r["ext_encounter_id"])

    async def withdrawn_at(self, db: AsyncSession, consent: ConsentRow) -> datetime | None:
        """When a later deny ended this consent; None while it stands, or when a later
        agreement (another visit's) replaced it."""
        r = (await db.execute(_NEXT, {"patient": consent.patient_id,
                                      "created": consent.created_at})).mappings().first()
        if r is None or str(r["provision_type"]) != "deny":
            return None
        found: datetime = r["date_time"]
        return found

    async def standing_consent(self, db: AsyncSession, encounter_id: UUID) -> UUID | None:
        """The visit's standing agreement to recording, or None."""
        found: UUID | None = (await db.execute(_STANDING, {"visit": encounter_id})
                              ).scalar_one_or_none()
        return found

    async def visit(self, db: AsyncSession, encounter_id: UUID) -> Visit | None:
        r = (await db.execute(_VISIT, {"id": encounter_id})).mappings().first()
        if r is None:
            return None
        return Visit(r["id"], r["subject_patient_id"], r["period_start"], r["period_end"])

    async def visit_at(self, db: AsyncSession, patient_id: UUID, at: datetime) -> UUID | None:
        found: UUID | None = (await db.execute(_VISIT_AT, {"patient": patient_id, "at": at})
                              ).scalar_one_or_none()
        return found

    async def suggestions(self, db: AsyncSession, encounter_id: UUID, *,
                          decision: str | None, limit: int, offset: int
                          ) -> list[SuggestionRow]:
        rows = (await db.execute(_SUGGESTIONS, {
            "encounter": encounter_id, "decision": decision, "limit": limit,
            "offset": offset})).mappings().all()
        return [_suggestion(r) for r in rows]

    async def suggestion(self, db: AsyncSession, suggestion_id: UUID) -> SuggestionRow | None:
        r = (await db.execute(_SUGGESTION, {"id": suggestion_id})).mappings().first()
        return None if r is None else _suggestion(r)
