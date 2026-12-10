"""Outbound referrals (contract of #400): the rules behind listReferrals, createReferral and
updateReferralStatus.

- **Reading** (``readable``, ``list_referrals``): 404 for another clinic's referral or one made
  in a visit at a facility not the user's; then the restricted-chart check (D37: 403
  break-glass-required). A list for one patient checks that chart first. Without a patient it
  lists the referrals the user signed, leaving out any whose restricted chart the user may not
  open, and any made in a visit at a facility not theirs.
- **Creating** (``create_referral``): signed in one step by the user's practitioner (MD and
  APP hold ``orders:sign-and-send``), with its Provenance, in the caller's one transaction.
  The visit, when given, must be this patient's (422) at one of the user's facilities (404). A
  merged patient is ``409 patient-merged``. Nothing goes to a partner.
- **Moving on** (``move``): exactly the version read (``If-Match``): ``sent`` to ``scheduled``
  to ``completed``, and ``cancelled`` from ``sent`` or ``scheduled`` with a note; anything else
  is ``409 invalid-state-transition`` with ``currentState``. Each move writes its status event
  and Provenance in the same transaction.

Errors are core's (app/core/errors.py). Nothing here logs a referral: it holds clinical data.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import require_facility
from app.core.deps import CurrentUser
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed, field_error
from app.db.models import systems

from ..encounters.schemas import ClinicianRef, CodeableConcept, Coding
from ..history.service import decode_cursor, encode_cursor
from . import schemas
from .order_repository import OrderRepository, StaleVersion, WrongState
from .order_service import ChartCheck, business_rule, etag, if_match_version, stale
from .referral_repository import (
    MOVES,
    ReferralIn,
    ReferralRepository,
    ReferralRow,
    Specialty,
)

#: The contract's fixed list (ReferralSpecialty): the NUCC display and the screens' text.
SPECIALTIES: dict[str, Specialty] = {s.code: s for s in (
    Specialty("207RC0000X", "Cardiovascular Disease", "Cardiology"),
    Specialty("207N00000X", "Dermatology", "Dermatology"),
    Specialty("207RE0101X", "Endocrinology, Diabetes & Metabolism", "Endocrinology"),
    Specialty("207RG0100X", "Gastroenterology", "Gastroenterology"),
    Specialty("2084N0400X", "Neurology", "Neurology"),
    Specialty("207X00000X", "Orthopaedic Surgery", "Orthopedics"),
    Specialty("225100000X", "Physical Therapist", "Physical therapy"),
    Specialty("207RP1001X", "Pulmonary Disease", "Pulmonology"),
    Specialty("207RR0500X", "Rheumatology", "Rheumatology"),
    Specialty("208800000X", "Urology", "Urology"),
)}


def to_referral(row: ReferralRow) -> schemas.Referral:
    if row.specialty is None or row.referred_at is None or row.referrer_name is None \
            or row.referrer_practitioner_id is None:  # pragma: no cover - always signed
        raise NotFound()
    specialty = row.specialty
    return schemas.Referral(
        id=row.id, patient_id=row.patient_id, encounter_id=row.encounter_id,
        specialty=CodeableConcept(
            codings=[Coding(system=systems.NUCC, code=specialty.code,
                            display=specialty.display or None)],
            text=specialty.text or None),
        reason=(row.reason or "")[:500], urgency=row.urgency or "routine", status=row.status,
        referred_at=row.referred_at,
        referred_by=ClinicianRef(id=row.referrer_practitioner_id,
                                 display_name=row.referrer_name[:200]),
        status_updated_at=row.status_updated_at,
        note=row.note[:500] if row.note else None, version=etag(row.version))


async def _found(repo: ReferralRepository, db: AsyncSession, referral_id: UUID) -> ReferralRow:
    row = await repo.referral(db, referral_id)
    if row is None:  # pragma: no cover - written or read in this transaction
        raise NotFound()
    return row


def _trimmed(value: str | None) -> str | None:
    return value.strip() or None if value is not None else None


# ------------------------------------------------------------------------------- reading
async def readable(db: AsyncSession, repo: ReferralRepository, check: ChartCheck,
                   user: CurrentUser, referral_id: UUID) -> ReferralRow:
    """404 for another clinic's referral or one made in a visit at a facility not the user's;
    403 for a restricted chart without a grant or care-team membership (D37)."""
    row = await repo.referral(db, referral_id)
    if row is None:
        raise NotFound()
    if row.encounter_id is not None:
        require_facility(user, row.facility_id)
    await check(db, user, row.patient_id)
    return row


async def list_referrals(db: AsyncSession, repo: ReferralRepository, check: ChartCheck,
                         user: CurrentUser, *, patient_id: UUID | None, status: str | None,
                         limit: int, cursor: str | None) -> schemas.ReferralList:
    offset = decode_cursor(cursor)
    if patient_id is not None:
        await check(db, user, patient_id)
    found = await repo.referrals(db, patient_id=patient_id,
                                 sent_by=user.id if patient_id is None else None,
                                 viewer=user.id, facility_ids=user.facility_ids, status=status,
                                 limit=limit + 1, offset=offset)
    page = found[:limit]
    # A restricted chart shown through a grant is marked as such (core: purpose of use ETREAT).
    for restricted in dict.fromkeys(r.patient_id for r in page if r.restricted):
        if restricted != patient_id:
            await check(db, user, restricted)
    return schemas.ReferralList(
        items=[to_referral(r) for r in page],
        next_cursor=encode_cursor(offset + limit) if len(found) > limit else None)


# ------------------------------------------------------------------------------ creating
async def create_referral(db: AsyncSession, repo: ReferralRepository, orders: OrderRepository,
                          check: ChartCheck, user: CurrentUser, body: schemas.ReferralCreate
                          ) -> ReferralRow:
    """Created and signed, in the caller's transaction (no commit)."""
    await check(db, user, body.patient_id)
    patient = await orders.patient(db, body.patient_id)
    if patient is None:
        raise NotFound()
    if body.encounter_id is not None:
        visit = await orders.encounter(db, body.encounter_id)
        if visit is None:
            raise NotFound()
        require_facility(user, visit.facility_id)
        if visit.patient_id != body.patient_id:
            raise business_rule("/encounterId", "invalid-reference")
    if patient.merged:
        raise Conflict(code="patient-merged")
    reason = body.reason.strip()
    if len(reason) < 3:
        raise ValidationFailed(errors=[field_error("body", "/reason", "too-short")])
    practitioner = await orders.practitioner_of_user(db, user.id)
    if practitioner is None:
        raise Forbidden("Your account is not linked to a practitioner")
    referral_id = await repo.create(db, ReferralIn(
        patient_id=body.patient_id, encounter_id=body.encounter_id,
        specialty=SPECIALTIES[body.specialty], reason=reason, urgency=body.urgency,
        note=_trimmed(body.note), practitioner_id=practitioner), user.id)
    return await _found(repo, db, referral_id)


# ---------------------------------------------------------------------------- moving on
async def move(db: AsyncSession, repo: ReferralRepository, orders: OrderRepository,
               user: CurrentUser, current: ReferralRow, body: schemas.ReferralStatusUpdate,
               if_match: str | None) -> ReferralRow:
    """The next status, at exactly the version read (no commit)."""
    version = if_match_version(if_match)
    note = _trimmed(body.note)
    if body.status == "cancelled" and note is None:
        raise ValidationFailed(errors=[field_error("body", "/note", "required")])
    if body.status not in MOVES.get(current.status, frozenset()):
        raise Conflict(code="invalid-state-transition", currentState=current.status)
    if version != current.version:
        raise stale(current.version)
    try:
        await repo.move(db, current.id, body.status, note, if_version=version,
                        user_id=user.id,
                        practitioner_id=await orders.practitioner_of_user(db, user.id))
    except StaleVersion as changed:
        raise stale(changed.current_version) from None
    except WrongState as wrong:
        raise Conflict(code="invalid-state-transition", currentState=wrong.current_state
                       ) from None
    except LookupError:
        raise NotFound() from None
    return await _found(repo, db, current.id)
