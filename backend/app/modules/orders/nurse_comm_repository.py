"""Nurse communications' storage (D135; #635 W3): a ``clinical.service_request`` of category
and code SNOMED CT 9632001 (nursing procedure), the contract's ``nurse-communication``, signed
on create with its Provenance (D8), and its one inbox item (``admin.work_item``, item_type
``nurse-communication``, subject the order), written in the caller's one transaction through
its tenant session (RLS forced).

Where each part lives:
  instruction      the order's first note (its author the ordering practitioner), and the inbox
                   item's body, which is what the assignee reads in the inbox. Never logged.
  completion note  the order's second note, when the assignee gives one
  completed        the order ``completed``; the inbox item ``completed`` with who and when
  cancelled        the order ``revoked`` with its reason; the inbox item ``cancelled``
  mistake          the order ``entered-in-error`` (a NULLIFY Provenance); the item ``cancelled``
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import systems
from app.db.models.fhir.datatypes import Annotation
from app.db.models.fhir.orders import ServiceRequest, ServiceRequestCategory

from .order_repository import (
    ABORT,
    NULLIFY,
    SIGNED,
    WrongState,
    _digest,
    _locked,
    _now,
    _provenance,
    _signed_content,
    _version,
)

#: SNOMED CT nursing procedure: the order's category and code. The contract's
#: ``nurse-communication`` category would need its own code system registered (a migration).
NURSING = ("9632001", "Nursing procedure")
UPDATE = (systems.V3_DATA_OPERATION, "UPDATE", None)
#: Inbox priority (1 first): stat sorts first and sets the urgent badge (D77).
INBOX_PRIORITY = {"stat": 1, "asap": 2, "urgent": 2, "routine": 3}
#: Roles a nurse communication may be assigned to (D135).
ASSIGNABLE_ROLES = frozenset({"RN", "MA"})
#: Roles whose users may complete one (core's nurse-communications:complete).
COMPLETING_ROLES = frozenset({"RN", "MA", "MD", "APP"})


@dataclass(frozen=True)
class NurseCommIn:
    patient_id: UUID
    encounter_id: UUID
    facility_id: UUID | None
    instruction: str
    priority: str
    assignee_type: str  # user | role
    assignee_id: UUID
    due_at: datetime | None
    practitioner_id: UUID


@dataclass(frozen=True)
class NurseCommRow:
    id: UUID
    patient_id: UUID
    encounter_id: UUID
    facility_id: UUID | None
    instruction: str
    priority: str
    status: str
    version: int
    assignee_type: str
    assignee_id: UUID
    assignee_code: str | None  # the role's code, for a role assignee
    due_at: datetime | None
    ordered_at: datetime
    ordered_by: UUID | None
    ordered_by_name: str
    completed_at: datetime | None
    completed_by: UUID | None
    completed_by_name: str | None
    completion_note: str | None
    cancelled_at: datetime | None
    cancelled_by: UUID | None
    cancelled_by_name: str | None
    cancel_reason: str | None
    inbox_item_id: UUID


class NurseCommRepository(Protocol):
    async def role_code(self, db: AsyncSession, role_id: UUID) -> str | None: ...
    async def role_id(self, db: AsyncSession, code: str) -> UUID | None: ...
    async def roles_at(self, db: AsyncSession, user_id: UUID, facility_id: UUID | None
                       ) -> frozenset[str]: ...
    async def active_user(self, db: AsyncSession, user_id: UUID) -> bool: ...
    async def create(self, db: AsyncSession, data: NurseCommIn, user_id: UUID) -> UUID: ...
    async def nurse_comm(self, db: AsyncSession, comm_id: UUID) -> NurseCommRow | None: ...
    async def for_patient(self, db: AsyncSession, patient_id: UUID, *, status: str | None,
                          limit: int, offset: int) -> list[NurseCommRow]: ...
    async def complete(self, db: AsyncSession, comm_id: UUID, note: str | None, *,
                       if_version: int, user_id: UUID, practitioner_id: UUID | None
                       ) -> None: ...
    async def cancel(self, db: AsyncSession, comm_id: UUID, reason: str, *, if_version: int,
                     user_id: UUID, practitioner_id: UUID | None) -> None: ...
    async def enter_in_error(self, db: AsyncSession, comm_id: UUID, reason: str, *,
                             if_version: int, user_id: UUID, practitioner_id: UUID | None
                             ) -> None: ...


_ROLE = text("SELECT code FROM admin.role WHERE id = :id")
# A role by code (#848): the clinic's own row if it has one, else the platform's (tenant NULL).
_ROLE_BY_CODE = text("SELECT id FROM admin.role WHERE code = :code "
                     "ORDER BY tenant_id NULLS LAST, id LIMIT 1")
_ACTIVE_USER = text("SELECT 1 FROM admin.app_user WHERE id = :id AND is_active")
# A user's roles valid today at this facility (or at every facility: facility_id NULL).
_ROLES_AT = text("""
SELECT DISTINCT r.code FROM admin.user_role ur JOIN admin.role r ON r.id = ur.role_id
JOIN admin.app_user u ON u.id = ur.user_id AND u.is_active
WHERE ur.user_id = :user
  AND (ur.facility_id IS NULL OR ur.facility_id = CAST(:facility AS uuid))
  AND (ur.valid_from IS NULL OR ur.valid_from <= current_date)
  AND (ur.valid_to IS NULL OR ur.valid_to >= current_date)
""")
_ITEM = text("""
INSERT INTO admin.work_item (id, tenant_id, item_type, status, priority, title, body,
    assigned_user_id, assigned_role_id, facility_id, due_at, patient_id, encounter_id,
    service_request_id, escalation_level, created_by_user_id, updated_by_user_id)
VALUES (gen_random_uuid(), CAST(current_setting('app.current_tenant_id') AS uuid),
    'nurse-communication', 'open', :priority, 'Nurse communication', :body, :user_assignee,
    :role_assignee, :facility, :due, :patient, :visit, :order, 0, :by, :by)
RETURNING id
""")
_SELECT = """
SELECT sr.id, sr.subject_patient_id, sr.encounter_id, e.ext_facility_id, sr.priority,
       sr.status, sr.meta_version_id, sr.authored_on, sr.ext_signed_by_user_id,
       sr.ext_cancel_reason, sr.updated_at, sr.updated_by_user_id,
       w.id AS item_id, w.assigned_user_id, w.assigned_role_id, w.due_at, w.completed_at,
       w.completed_by_user_id,
       (SELECT r.code FROM admin.role r WHERE r.id = w.assigned_role_id) AS assigned_role_code,
       (SELECT n.text FROM clinical.annotation n WHERE n.service_request_id = sr.id
         ORDER BY n.time, n.id LIMIT 1) AS instruction,
       (SELECT n.text FROM clinical.annotation n WHERE n.service_request_id = sr.id
         ORDER BY n.time, n.id OFFSET 1 LIMIT 1) AS completion_note,
       (SELECT u.display_name FROM admin.app_user u WHERE u.id = sr.ext_signed_by_user_id)
         AS ordered_by_name,
       (SELECT u.display_name FROM admin.app_user u WHERE u.id = w.completed_by_user_id)
         AS completed_by_name,
       (SELECT u.display_name FROM admin.app_user u WHERE u.id = sr.updated_by_user_id)
         AS updated_by_name
FROM clinical.service_request sr
JOIN admin.work_item w ON w.service_request_id = sr.id AND w.item_type = 'nurse-communication'
LEFT JOIN clinical.encounter e ON e.id = sr.encounter_id
"""
_ONE = text(_SELECT + " WHERE sr.id = :id")
_FOR_PATIENT = text(_SELECT + """
WHERE sr.subject_patient_id = :patient
  AND (CAST(:status AS text) IS NULL OR sr.status = CAST(:status AS text))
ORDER BY sr.authored_on DESC, sr.id
LIMIT :limit OFFSET :offset
""")
_CLOSE_ITEM = text("""
UPDATE admin.work_item
SET status = CAST(:status AS text),
    completed_at = CASE WHEN CAST(:status AS text) = 'completed' THEN now() END,
    completed_by_user_id = CASE WHEN CAST(:status AS text) = 'completed'
                                THEN CAST(:user AS uuid) END,
    updated_by_user_id = :user
WHERE service_request_id = :order AND item_type = 'nurse-communication'
  AND status IN ('open', 'in-progress', 'on-hold')
""")


def _row(r: Any) -> NurseCommRow:
    revoked = r.status == "revoked"
    return NurseCommRow(
        id=r.id, patient_id=r.subject_patient_id, encounter_id=r.encounter_id,
        facility_id=r.ext_facility_id, instruction=r.instruction or "",
        priority=r.priority or "routine", status=r.status, version=r.meta_version_id,
        assignee_type="user" if r.assigned_user_id is not None else "role",
        assignee_id=r.assigned_user_id or r.assigned_role_id,
        assignee_code=r.assigned_role_code if r.assigned_user_id is None else None,
        due_at=r.due_at,
        ordered_at=r.authored_on, ordered_by=r.ext_signed_by_user_id,
        ordered_by_name=r.ordered_by_name or "", completed_at=r.completed_at,
        completed_by=r.completed_by_user_id, completed_by_name=r.completed_by_name,
        completion_note=r.completion_note if r.status == "completed" else None,
        cancelled_at=r.updated_at if revoked else None,
        cancelled_by=r.updated_by_user_id if revoked else None,
        cancelled_by_name=r.updated_by_name if revoked else None,
        cancel_reason=r.ext_cancel_reason, inbox_item_id=r.item_id)


class SqlNurseCommRepository:
    async def role_code(self, db: AsyncSession, role_id: UUID) -> str | None:
        found: str | None = (await db.execute(_ROLE, {"id": role_id})).scalar_one_or_none()
        return found

    async def role_id(self, db: AsyncSession, code: str) -> UUID | None:
        found: UUID | None = (await db.execute(_ROLE_BY_CODE, {"code": code})
                              ).scalar_one_or_none()
        return found

    async def roles_at(self, db: AsyncSession, user_id: UUID, facility_id: UUID | None
                       ) -> frozenset[str]:
        rows = (await db.execute(_ROLES_AT, {"user": user_id, "facility": facility_id})
                ).scalars().all()
        return frozenset(rows)

    async def active_user(self, db: AsyncSession, user_id: UUID) -> bool:
        return (await db.execute(_ACTIVE_USER, {"id": user_id})).first() is not None

    async def create(self, db: AsyncSession, data: NurseCommIn, user_id: UUID) -> UUID:
        """Created and signed in one step, with its Provenance and inbox item (no commit)."""
        now = await _now(db)
        code, display = NURSING
        order = ServiceRequest(
            status="active", intent="order", priority=data.priority,
            code_system=systems.SNOMED, code_code=code, code_display=display,
            code_text=display, subject_patient_id=data.patient_id,
            encounter_id=data.encounter_id, requester_practitioner_id=data.practitioner_id,
            authored_on=now, occurrence_date_time=data.due_at,
            ext_signed_at=now, ext_signed_by_user_id=user_id,
            ext_signed_by_practitioner_id=data.practitioner_id,
            created_by_user_id=user_id, updated_by_user_id=user_id)
        order.category = [ServiceRequestCategory(category_system=systems.SNOMED,
                                                 category_code=code, category_display=display)]
        db.add(order)
        await db.flush()
        db.add(Annotation(service_request_id=order.id, text=data.instruction, time=now,
                          author_practitioner_id=data.practitioner_id))
        await db.flush()
        version = await _version(db, order)
        await _provenance(db, order.id, version, SIGNED, user_id, data.practitioner_id,
                          signature=_digest(_signed_content(order)))
        await db.execute(_ITEM, {
            "priority": INBOX_PRIORITY.get(data.priority, 3), "body": data.instruction,
            "user_assignee": data.assignee_id if data.assignee_type == "user" else None,
            "role_assignee": data.assignee_id if data.assignee_type == "role" else None,
            "facility": data.facility_id, "due": data.due_at, "patient": data.patient_id,
            "visit": data.encounter_id, "order": order.id, "by": user_id})
        order_id: UUID = order.id
        return order_id

    async def nurse_comm(self, db: AsyncSession, comm_id: UUID) -> NurseCommRow | None:
        r = (await db.execute(_ONE, {"id": comm_id})).one_or_none()
        return _row(r) if r is not None else None

    async def for_patient(self, db: AsyncSession, patient_id: UUID, *, status: str | None,
                          limit: int, offset: int) -> list[NurseCommRow]:
        rows = (await db.execute(_FOR_PATIENT, {"patient": patient_id, "status": status,
                                                "limit": limit, "offset": offset})).all()
        return [_row(r) for r in rows]

    async def complete(self, db: AsyncSession, comm_id: UUID, note: str | None, *,
                       if_version: int, user_id: UUID, practitioner_id: UUID | None) -> None:
        order = await _locked(db, comm_id, if_version)
        if order.status != "active":
            raise WrongState(order.status)
        now = await _now(db)
        order.status, order.updated_by_user_id = "completed", user_id
        if note:
            db.add(Annotation(service_request_id=comm_id, text=note, time=now,
                              author_practitioner_id=practitioner_id))
        version = await _version(db, order)
        await _provenance(db, comm_id, version, UPDATE, user_id, practitioner_id)
        await db.execute(_CLOSE_ITEM, {"status": "completed", "user": user_id,
                                       "order": comm_id})

    async def cancel(self, db: AsyncSession, comm_id: UUID, reason: str, *, if_version: int,
                     user_id: UUID, practitioner_id: UUID | None) -> None:
        order = await _locked(db, comm_id, if_version)
        if order.status != "active":
            raise WrongState(order.status)
        order.status, order.ext_cancel_reason = "revoked", reason
        order.updated_by_user_id = user_id
        version = await _version(db, order)
        await _provenance(db, comm_id, version, ABORT, user_id, practitioner_id, reason=reason)
        await db.execute(_CLOSE_ITEM, {"status": "cancelled", "user": user_id,
                                       "order": comm_id})

    async def enter_in_error(self, db: AsyncSession, comm_id: UUID, reason: str, *,
                             if_version: int, user_id: UUID, practitioner_id: UUID | None
                             ) -> None:
        order = await _locked(db, comm_id, if_version)
        if order.status == "entered-in-error":
            raise WrongState(order.status)
        order.status, order.updated_by_user_id = "entered-in-error", user_id
        version = await _version(db, order)
        await _provenance(db, comm_id, version, NULLIFY, user_id, practitioner_id,
                          reason=reason)
        await db.execute(_CLOSE_ITEM, {"status": "cancelled", "user": user_id,
                                       "order": comm_id})
