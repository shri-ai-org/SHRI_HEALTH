"""Outbound referrals (listReferrals, createReferral, updateReferralStatus; contract of #400):
``ServiceRequest`` rows in ``clinical``, under the caller's session (forced row-level security
keeps each clinic to its own rows). Built by Thulasi on Anand's tables.

**How the contract maps to the tables** (for Anand's data dictionary):
- **A referral** is a ``clinical.service_request``, intent ``order``, with one
  ``service_request_category`` SNOMED CT 3457005 (patient referral), which keeps it out of the
  lab and imaging orders (order_repository's ``_IS_ORDER``). ``code`` is SNOMED CT 3457005 too
  (``code_text`` "Referral to <specialty>"); the specialty is ``performerType`` (NUCC); the
  reason is ``service_request_reason`` rank 1 text; the urgency is ``priority``; the note for
  the specialist is its ``annotation``. It is signed when it is created (``active``, with
  ``ext_signed_at`` and its signer, and a Provenance with the signature), so its first version
  is ``"1"``. Nothing goes to a partner: ``ext_fulfillment_status`` stays ``not-sent``.
- **status**: ``revoked`` is ``cancelled`` (the note in ``ext_cancel_reason``), ``completed``
  is ``completed``; an ``active`` referral is ``scheduled`` when ``ext_fulfillment_status`` is
  ``SCHEDULED`` below, otherwise ``sent``. Each change after ``sent`` adds a
  ``service_request_status_event`` (with the user and the note) and a Provenance.
- **statusUpdatedAt** is the latest status event's time; **note** the latest event note, else
  the referral's annotation; **referredBy** the signer, named as orders name theirs.

**STAND-IN** (``SCHEDULED``): ``OrderFulfillmentStatus`` has no ``scheduled`` value, so a
scheduled referral is stored as ``acknowledged`` (the specialist took the referral and booked
the patient). When Anand's migration adds ``scheduled`` to the enum (and its two CHECK
constraints), ``SCHEDULED`` becomes ``"scheduled"``; no signature here changes.

Nothing is deleted (D14). Nothing here logs a referral: it holds clinical data.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import RESTRICTED_LABELS
from app.db.models import systems
from app.db.models.fhir.datatypes import Annotation
from app.db.models.fhir.orders import (
    ServiceRequest,
    ServiceRequestCategory,
    ServiceRequestReason,
)

from .order_repository import (
    _SIGNER_NAME,
    ABORT,
    SIGNED,
    WrongState,
    _digest,
    _locked,
    _now,
    _provenance,
    _version,
    add_status_event,
)

REFERRAL = ("3457005", "Patient referral")  # SNOMED CT: category and code
UPDATE = (systems.V3_DATA_OPERATION, "UPDATE", None)
#: STAND-IN until ``scheduled`` is in OrderFulfillmentStatus (module docstring).
SCHEDULED = "acknowledged"
#: The moves the contract allows (anything else is 409 with currentState).
MOVES: dict[str, frozenset[str]] = {
    "sent": frozenset({"scheduled", "cancelled"}),
    "scheduled": frozenset({"completed", "cancelled"}),
}
#: The fulfillment status (and status event) each new status records.
FULFILLMENT = {"scheduled": SCHEDULED, "completed": "completed", "cancelled": "cancelled"}


@dataclass(frozen=True)
class Specialty:
    code: str  # NUCC
    display: str
    text: str


@dataclass(frozen=True)
class ReferralRow:
    id: UUID
    patient_id: UUID
    encounter_id: UUID | None
    facility_id: UUID | None  # the encounter's
    status: str  # sent | scheduled | completed | cancelled
    restricted: bool  # the patient's chart is restricted (D37)
    specialty: Specialty | None
    reason: str | None
    urgency: str | None
    referred_at: datetime | None
    referrer_practitioner_id: UUID | None
    referrer_name: str | None
    status_updated_at: datetime | None
    note: str | None
    version: int


@dataclass(frozen=True)
class ReferralIn:
    patient_id: UUID
    encounter_id: UUID | None
    specialty: Specialty
    reason: str
    urgency: str
    note: str | None
    practitioner_id: UUID


def referral_status(fhir_status: str, fulfillment: str | None) -> str:
    """The contract's status from the row (the module docstring; as ``_STATUS`` in SQL)."""
    if fhir_status == "revoked":
        return "cancelled"
    if fhir_status == "active":
        return "scheduled" if fulfillment == SCHEDULED else "sent"
    return fhir_status


_STATUS = """CASE sr.status WHEN 'revoked' THEN 'cancelled'
     WHEN 'active' THEN CASE WHEN sr.ext_fulfillment_status = :scheduled THEN 'scheduled'
                             ELSE 'sent' END
     ELSE sr.status END"""
_IS_REFERRAL = """sr.intent = 'order' AND EXISTS (
    SELECT 1 FROM clinical.service_request_category c WHERE c.service_request_id = sr.id
       AND c.category_system = :snomed AND c.category_code = :referral)"""
# Restricted, and the viewer neither on the care team nor holding a grant (core's rule, D37).
_RESTRICTED = "p.meta_security && CAST(:labels AS varchar[])"
_HIDDEN = """p.meta_security && CAST(:labels AS varchar[]) AND NOT EXISTS (
    SELECT 1 FROM admin.care_team_member m
    LEFT JOIN admin.app_user u ON u.practitioner_id = m.practitioner_id
    WHERE m.patient_id = p.id AND (m.user_id = :viewer OR u.id = :viewer)
      AND m.period_start <= current_date
      AND (m.period_end IS NULL OR m.period_end >= current_date))
  AND NOT EXISTS (
    SELECT 1 FROM audit.break_glass_access g
    WHERE g.patient_id = p.id AND g.user_id = :viewer
      AND g.granted_at <= now() AND g.expires_at > now())"""
_COLUMNS = """
SELECT sr.id, sr.subject_patient_id, sr.encounter_id, e.ext_facility_id, sr.priority,
       """ + _STATUS + """ AS referral_status,
       (""" + _RESTRICTED + """) AS restricted,
       sr.performer_type_code, sr.performer_type_display, sr.performer_type_text,
       sr.ext_signed_at, sr.ext_signed_by_practitioner_id, sr.meta_version_id,
       """ + _SIGNER_NAME + """ AS signer_name,
       (SELECT r.reason_code_text FROM clinical.service_request_reason r
         WHERE r.service_request_id = sr.id ORDER BY r.rank LIMIT 1) AS reason,
       ev.occurred_at AS status_updated_at,
       coalesce((SELECT x.note FROM admin.service_request_status_event x
                  WHERE x.service_request_id = sr.id AND x.note IS NOT NULL
                  ORDER BY x.occurred_at DESC, x.created_at DESC, x.id DESC LIMIT 1),
                (SELECT a.text FROM clinical.annotation a WHERE a.service_request_id = sr.id
                  ORDER BY a.created_at, a.id LIMIT 1)) AS note
FROM clinical.service_request sr
JOIN clinical.patient p ON p.id = sr.subject_patient_id
LEFT JOIN clinical.encounter e ON e.id = sr.encounter_id
LEFT JOIN LATERAL (
    SELECT x.occurred_at FROM admin.service_request_status_event x
    WHERE x.service_request_id = sr.id
    ORDER BY x.occurred_at DESC, x.created_at DESC, x.id DESC LIMIT 1) ev ON true
"""  # noqa: S608 (joins this module's constant fragments; the values are bound)
_REFERRAL = text(_COLUMNS + "WHERE sr.id = :id AND " + _IS_REFERRAL)
_REFERRALS = text(_COLUMNS + "WHERE " + _IS_REFERRAL + """
  AND sr.status <> 'entered-in-error'
  AND (CAST(:patient AS uuid) IS NULL OR sr.subject_patient_id = CAST(:patient AS uuid))
  AND (CAST(:sender AS uuid) IS NULL OR sr.ext_signed_by_user_id = CAST(:sender AS uuid))
  -- One patient's referrals: every facility of the clinic (D138 (2)); the user's own sent
  -- list across patients: their facilities.
  AND (CAST(:patient AS uuid) IS NOT NULL OR sr.encounter_id IS NULL
       OR e.ext_facility_id = ANY(CAST(:facilities AS uuid[])))
  AND (CAST(:status AS text) IS NULL OR (""" + _STATUS + """) = CAST(:status AS text))
  AND NOT (""" + _HIDDEN + """)
ORDER BY sr.ext_signed_at DESC NULLS LAST, sr.id DESC
LIMIT :limit OFFSET :offset
""")  # noqa: S608 (joins this module's constant fragments; the values are bound)


def _params() -> dict[str, Any]:
    return {"snomed": systems.SNOMED, "referral": REFERRAL[0], "scheduled": SCHEDULED,
            "labels": list(RESTRICTED_LABELS)}


def _row(r: Any) -> ReferralRow:
    specialty = (Specialty(r.performer_type_code, r.performer_type_display or "",
                           r.performer_type_text or "")
                 if r.performer_type_code else None)
    return ReferralRow(
        id=r.id, patient_id=r.subject_patient_id, encounter_id=r.encounter_id,
        facility_id=r.ext_facility_id, status=r.referral_status, restricted=bool(r.restricted),
        specialty=specialty, reason=r.reason, urgency=r.priority, referred_at=r.ext_signed_at,
        referrer_practitioner_id=r.ext_signed_by_practitioner_id, referrer_name=r.signer_name,
        status_updated_at=r.status_updated_at, note=r.note, version=r.meta_version_id)


class ReferralRepository(Protocol):
    async def referral(self, db: AsyncSession, referral_id: UUID) -> ReferralRow | None: ...
    async def referrals(self, db: AsyncSession, *, patient_id: UUID | None,
                        sent_by: UUID | None, viewer: UUID, facility_ids: frozenset[UUID],
                        status: str | None, limit: int, offset: int) -> list[ReferralRow]: ...
    async def create(self, db: AsyncSession, data: ReferralIn, user_id: UUID) -> UUID: ...
    async def move(self, db: AsyncSession, referral_id: UUID, to: str, note: str | None, *,
                   if_version: int, user_id: UUID, practitioner_id: UUID | None) -> None: ...


class SqlReferralRepository:
    async def referral(self, db: AsyncSession, referral_id: UUID) -> ReferralRow | None:
        r = (await db.execute(_REFERRAL, _params() | {"id": referral_id})).one_or_none()
        return _row(r) if r is not None else None

    async def referrals(self, db: AsyncSession, *, patient_id: UUID | None,
                        sent_by: UUID | None, viewer: UUID, facility_ids: frozenset[UUID],
                        status: str | None, limit: int, offset: int) -> list[ReferralRow]:
        rows = (await db.execute(_REFERRALS, _params() | {
            "patient": patient_id, "sender": sent_by, "viewer": viewer,
            "facilities": sorted(facility_ids), "status": status, "limit": limit,
            "offset": offset})).all()
        return [_row(r) for r in rows]

    async def create(self, db: AsyncSession, data: ReferralIn, user_id: UUID) -> UUID:
        """Created and signed in one step, with its Provenance (no commit)."""
        now = await _now(db)
        code, display = REFERRAL
        specialty = data.specialty
        referral = ServiceRequest(
            status="active", intent="order", priority=data.urgency,
            code_system=systems.SNOMED, code_code=code, code_display=display,
            code_text=f"Referral to {specialty.text}"[:200],
            subject_patient_id=data.patient_id, encounter_id=data.encounter_id,
            requester_practitioner_id=data.practitioner_id, authored_on=now,
            performer_type_system=systems.NUCC, performer_type_code=specialty.code,
            performer_type_display=specialty.display, performer_type_text=specialty.text,
            ext_signed_at=now, ext_signed_by_user_id=user_id,
            ext_signed_by_practitioner_id=data.practitioner_id,
            created_by_user_id=user_id, updated_by_user_id=user_id)
        referral.category = [ServiceRequestCategory(category_system=systems.SNOMED,
                                                    category_code=code,
                                                    category_display=display)]
        referral.reason = [ServiceRequestReason(rank=1, reason_code_text=data.reason)]
        db.add(referral)
        await db.flush()
        if data.note:
            db.add(Annotation(service_request_id=referral.id, text=data.note, time=now,
                              author_practitioner_id=data.practitioner_id))
            await db.flush()
        version = await _version(db, referral)
        await _provenance(db, referral.id, version, SIGNED, user_id, data.practitioner_id,
                          signature=_digest(_signed_content(referral)))
        referral_id: UUID = referral.id
        return referral_id

    async def move(self, db: AsyncSession, referral_id: UUID, to: str, note: str | None, *,
                   if_version: int, user_id: UUID, practitioner_id: UUID | None) -> None:
        """The referral locked at exactly ``if_version`` (StaleVersion otherwise), moved to
        ``to`` with its Provenance and status event (no commit)."""
        referral = await _locked(db, referral_id, if_version)
        current = referral_status(referral.status, referral.ext_fulfillment_status)
        if to not in MOVES.get(current, frozenset()):
            raise WrongState(current)
        referral.ext_fulfillment_status = FULFILLMENT[to]
        if to == "completed":
            referral.status = "completed"
        elif to == "cancelled":
            referral.status, referral.ext_cancel_reason = "revoked", note
        referral.updated_by_user_id = user_id
        version = await _version(db, referral)
        await _provenance(db, referral_id, version, ABORT if to == "cancelled" else UPDATE,
                          user_id, practitioner_id, reason=note if to == "cancelled" else None)
        await add_status_event(db, referral_id, FULFILLMENT[to], user_id=user_id, note=note)


def _signed_content(referral: ServiceRequest) -> dict[str, Any]:
    return {"id": str(referral.id), "status": referral.status, "intent": referral.intent,
            "priority": referral.priority, "code": [referral.code_system, referral.code_code],
            "performerType": [referral.performer_type_system, referral.performer_type_code],
            "subject": str(referral.subject_patient_id),
            "encounter": str(referral.encounter_id) if referral.encounter_id else None,
            "requester": str(referral.requester_practitioner_id),
            "signedAt": referral.ext_signed_at}
