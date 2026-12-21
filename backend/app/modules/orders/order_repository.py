"""Lab and imaging orders (#132-139, #228): the compendium, the ServiceRequest rows and their
status history, under the caller's session (forced row-level security keeps each clinic to its
own rows). Built by Thulasi on the contract of #400.

**How the contract maps to the tables** (for Anand's data dictionary):
- **An orderable test** is an active ``admin.compendium_test`` of an active ``lab_provider``,
  inside its effective dates, with at least one LOINC ``compendium_test_code`` (its ``code``).
  Its ``category`` is ``imaging`` when the test also has the SNOMED CT code 363679005 (Imaging,
  US Core's ServiceRequest category) among its codes, otherwise ``laboratory``: the compendium
  table has no category column of its own.
- **An order** is a ``clinical.service_request``, intent ``order``, with one
  ``service_request_category`` (SNOMED CT 108252007 laboratory or 363679005 imaging, as
  ``record_order`` writes it), the test's LOINC code in ``code`` (``code_text`` the test's
  name, the screens' ``display``), the test in ``ext_compendium_test_id``, the reason as
  ``service_request_reason`` rank 1 text, the note to the performer as its ``annotation`` and
  the lab's organization, when it has one, as ``service_request_performer``.
- **trackingStatus** comes from the FHIR status first (draft and entered-in-error: ``draft``;
  ``revoked``: ``cancelled``; ``completed``: ``resulted``), then, for an active order, from the
  latest ``service_request_status_event`` (else ``ext_fulfillment_status``): ``not-sent``
  ``ordered``, ``transmitted`` ``sent``, ``acknowledged`` to ``partial-result`` ``received``,
  ``completed`` ``resulted``, ``cancelled`` and ``error`` as they are. The worker records
  ``transmitted`` and ``error`` as status events: it may insert those (D23) but not update the
  order itself. ``trackingUpdatedAt`` is that event's time, else the signature's.
- **resultId** is the latest final, amended, corrected or appended DiagnosticReport based on it.
- **The lab's answers** (/hooks/lab, lab_inbound.py) change the order with no user: an
  acknowledgement keeps the filler order number (``ext_filler_order_number``) with an
  ``acknowledged`` event; a filed result sets FHIR ``completed`` with a ``completed`` event.
  Each status event links the inbound ``integration_message``.

**Writes** happen here, with the ORM, because ``app.db.fhir_store`` has no order helpers yet
(only ``record_order`` for the results seed): every write records who made it, the version the
transaction gives the order is read back for the ETag, and signing, cancelling and
entered-in-error each write their Provenance in the same transaction, as the helpers do.
Nothing is deleted (D14).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import systems
from app.db.models.fhir.datatypes import Annotation
from app.db.models.fhir.orders import (
    ServiceRequest,
    ServiceRequestCategory,
    ServiceRequestPerformer,
    ServiceRequestReason,
)
from app.db.models.fhir.records import Provenance, ProvenanceAgent, ProvenanceSignature

LAB_CATEGORY = ("108252007", "Laboratory procedure")
IMAGING_CATEGORY = ("363679005", "Imaging")
CATEGORY_CODES = {"laboratory": LAB_CATEGORY, "imaging": IMAGING_CATEGORY}
#: A signature's Provenance (as fhir_store's): legal authenticator, author, Author's Signature.
SIGNED = (systems.V3_PARTICIPATION_TYPE, "LA", "legal authenticator")
AUTHOR_SIGNATURE = "1.2.840.10065.1.12.1.1"
NULLIFY = (systems.V3_DATA_OPERATION, "NULLIFY", None)
ABORT = (systems.V3_DATA_OPERATION, "ABORT", None)
DUPLICATE_DAYS = 7


class StaleVersion(Exception):
    def __init__(self, current_version: int) -> None:
        super().__init__("stale version")
        self.current_version = current_version


class WrongState(Exception):
    def __init__(self, current_state: str) -> None:
        super().__init__("invalid state transition")
        self.current_state = current_state


# ---------------------------------------------------------------------------------- rows
@dataclass(frozen=True)
class Code:
    system: str
    code: str
    display: str | None


@dataclass(frozen=True)
class TestRow:
    id: UUID
    name: str
    test_code: str
    category: str  # laboratory | imaging
    provider_name: str
    provider_organization_id: UUID | None
    specimen_type: str | None
    requires_fasting: bool
    loinc: tuple[Code, ...]  # the LOINC codes, the first is the order's code


@dataclass(frozen=True)
class PatientRef:
    id: UUID
    merged: bool  # merged into another chart (a replaced-by link, D103)


@dataclass(frozen=True)
class EncounterRef:
    id: UUID
    patient_id: UUID
    status: str
    facility_id: UUID | None


@dataclass(frozen=True)
class OrderRow:
    id: UUID
    patient_id: UUID
    encounter_id: UUID | None
    facility_id: UUID | None  # the encounter's
    status: str
    category: str
    code: Code | None
    code_text: str | None
    priority: str | None
    tracking: str
    tracking_at: datetime | None
    signed_at: datetime | None
    signer_practitioner_id: UUID | None
    signer_name: str | None
    performer_name: str | None
    reason: str | None
    cancel_reason: str | None
    result_id: UUID | None
    version: int
    request_message_status: str | None  # the NW outbox message's status, once queued


@dataclass(frozen=True)
class DraftIn:
    patient_id: UUID
    encounter_id: UUID
    test: TestRow
    priority: str
    requester_practitioner_id: UUID
    reason: str | None
    note_to_performer: str | None
    duplicate_override_reason: str | None


@dataclass(frozen=True)
class LabOrderData:
    """What a LabOrder (NW) needs, in one read at send time (the worker's clinic session)."""
    id: UUID
    status: str
    intent: str
    priority: str | None
    category: str
    signed_at: datetime | None
    code: Code | None
    code_text: str | None
    patient_birth_date: date | None
    patient_gender: str | None
    patient_family: str | None
    patient_given: tuple[str, ...]
    orderer_npi: str | None
    orderer_family: str | None
    orderer_given: tuple[str, ...]
    performer_code: str | None
    performer_name: str | None
    performer_test_code: str | None
    note_to_performer: str | None


@dataclass(frozen=True)
class OrderState:
    """An order's state for the cancel message and the send hooks (service_request only)."""
    id: UUID
    patient_id: UUID
    facility_id: UUID | None
    status: str
    tracking: str
    cancel_reason: str | None
    filler_order_number: str | None


# --------------------------------------------------------------------------------- SQL
_CATEGORY = """CASE WHEN EXISTS (
    SELECT 1 FROM admin.compendium_test_code k WHERE k.compendium_test_id = t.id
       AND k.code_system = :snomed AND k.code = :imaging) THEN 'imaging' ELSE 'laboratory' END"""
_TESTS = text("""
SELECT * FROM (
  SELECT t.id, t.test_name, t.test_code, t.specimen_type, t.requires_fasting,
         p.name AS provider_name, p.organization_id, """ + _CATEGORY + """ AS category
  FROM admin.compendium_test t JOIN admin.lab_provider p ON p.id = t.lab_provider_id
  WHERE t.is_active AND p.is_active
    AND (t.effective_from IS NULL OR t.effective_from <= current_date)
    AND (t.effective_to IS NULL OR t.effective_to >= current_date)
    AND EXISTS (SELECT 1 FROM admin.compendium_test_code l
                WHERE l.compendium_test_id = t.id AND l.code_system = :loinc)
    AND (CAST(:id AS uuid) IS NULL OR t.id = CAST(:id AS uuid))
    AND (CAST(:word AS text) IS NULL
         OR t.test_name ~* ('(^|[^[:alnum:]])' || CAST(:word AS text))
         OR t.test_code ILIKE CAST(:prefix AS text) ESCAPE '\\'
         OR EXISTS (SELECT 1 FROM admin.compendium_test_code l
                    WHERE l.compendium_test_id = t.id AND l.code_system = :loinc
                      AND l.code ILIKE CAST(:prefix AS text) ESCAPE '\\'))
) x
WHERE CAST(:category AS text) IS NULL OR x.category = CAST(:category AS text)
ORDER BY x.test_name, x.id
LIMIT :limit OFFSET :offset
""")  # noqa: S608 (joins this module's constant _CATEGORY; the values are bound)
_TEST_CODES = text("""
SELECT compendium_test_id, code, display FROM admin.compendium_test_code
WHERE compendium_test_id = ANY(:ids) AND code_system = :loinc
ORDER BY compendium_test_id, created_at, id
""")
_PATIENT = text("""
SELECT p.id, EXISTS (SELECT 1 FROM clinical.patient_link l
                     WHERE l.patient_id = p.id AND l.type = 'replaced-by') AS merged
FROM clinical.patient p WHERE p.id = :id
""")
_ENCOUNTER = text("""
SELECT id, subject_patient_id, status, ext_facility_id FROM clinical.encounter WHERE id = :id
""")
_PRACTITIONER = text("SELECT practitioner_id FROM admin.app_user WHERE id = :id")
_DUPLICATE = text("""
SELECT EXISTS (
  SELECT 1 FROM clinical.service_request s
  WHERE s.subject_patient_id = :patient AND s.intent = 'order' AND s.status = 'active'
    AND s.code_system = :system AND s.code_code = :code
    AND coalesce(s.ext_signed_at, s.authored_on) >= now() - make_interval(days => :days))
""")
# The order's category, its tracking status and when that last changed (module docstring).
_ORDER_CATEGORY = """CASE WHEN EXISTS (
    SELECT 1 FROM clinical.service_request_category c WHERE c.service_request_id = sr.id
       AND c.category_system = :snomed AND c.category_code = :imaging)
  THEN 'imaging' ELSE 'laboratory' END"""
_TRACKING = """CASE WHEN sr.status IN ('draft', 'entered-in-error') THEN 'draft'
     WHEN sr.status = 'revoked' THEN 'cancelled'
     WHEN sr.status = 'completed' THEN 'resulted'
     ELSE CASE coalesce(ev.fulfillment_status, sr.ext_fulfillment_status)
          WHEN 'not-sent' THEN 'ordered' WHEN 'transmitted' THEN 'sent'
          WHEN 'completed' THEN 'resulted' WHEN 'cancelled' THEN 'cancelled'
          WHEN 'error' THEN 'error' ELSE 'received' END END"""
_LATEST_EVENT = """LEFT JOIN LATERAL (
    SELECT x.fulfillment_status, x.occurred_at FROM admin.service_request_status_event x
    WHERE x.service_request_id = sr.id
    ORDER BY x.occurred_at DESC, x.created_at DESC, x.id DESC LIMIT 1) ev ON true"""
_IS_ORDER = """sr.intent = 'order' AND EXISTS (
    SELECT 1 FROM clinical.service_request_category c WHERE c.service_request_id = sr.id
       AND c.category_system = :snomed AND c.category_code IN (:lab, :imaging))"""
# The signer's name as prescriptions show theirs: the practitioner's official name, else the
# signing user's display name (staff, not patient data).
_SIGNER_NAME = """CASE WHEN sr.ext_signed_by_user_id IS NOT NULL THEN coalesce(
         (SELECT nullif(concat_ws(' ', nullif(array_to_string(n.prefix, ' '), ''),
                                  nullif(array_to_string(n.given, ' '), ''), n.family,
                                  nullif(array_to_string(n.suffix, ' '), '')), '')
            FROM clinical.human_name n WHERE n.practitioner_id = sr.ext_signed_by_practitioner_id
           ORDER BY (n.use = 'official') DESC, n.created_at, n.id LIMIT 1),
         (SELECT u.display_name FROM admin.app_user u WHERE u.id = sr.ext_signed_by_user_id))
       END"""
_ORDER_COLUMNS = """
SELECT sr.id, sr.subject_patient_id, sr.encounter_id, e.ext_facility_id, sr.status,
       sr.priority, sr.code_system, sr.code_code, sr.code_display, sr.code_text,
       sr.meta_version_id, sr.ext_signed_at, sr.ext_signed_by_practitioner_id,
       sr.ext_cancel_reason, sr.created_at,
       """ + _ORDER_CATEGORY + """ AS category,
       """ + _TRACKING + """ AS tracking,
       CASE WHEN sr.status IN ('draft', 'entered-in-error') THEN NULL
            ELSE coalesce(ev.occurred_at, sr.ext_signed_at) END AS tracking_at,
       """ + _SIGNER_NAME + """ AS signer_name,
       (SELECT r.reason_code_text FROM clinical.service_request_reason r
         WHERE r.service_request_id = sr.id ORDER BY r.rank LIMIT 1) AS reason,
       (SELECT p.name FROM admin.compendium_test t
          JOIN admin.lab_provider p ON p.id = t.lab_provider_id
         WHERE t.id = sr.ext_compendium_test_id) AS performer_name,
       (SELECT d.id FROM clinical.diagnostic_report_based_on b
          JOIN clinical.diagnostic_report d ON d.id = b.diagnostic_report_id
         WHERE b.service_request_id = sr.id
           AND d.status IN ('final', 'amended', 'corrected', 'appended')
         ORDER BY d.issued DESC NULLS LAST, d.id LIMIT 1) AS result_id,
       (SELECT m.status FROM admin.integration_message m
         WHERE m.idempotency_key = CAST(:nw_prefix AS text) || sr.id::text
         ORDER BY m.created_at DESC LIMIT 1) AS request_message_status
FROM clinical.service_request sr
LEFT JOIN clinical.encounter e ON e.id = sr.encounter_id
""" + _LATEST_EVENT  # noqa: S608 (joins this module's constant fragments; values are bound)
_ORDER = text(_ORDER_COLUMNS + "\nWHERE sr.id = :id AND " + _IS_ORDER)
_ORDERS = text(_ORDER_COLUMNS + """
WHERE sr.subject_patient_id = :patient AND sr.status <> 'entered-in-error' AND """ + _IS_ORDER
               + """
  AND (CAST(:encounter AS uuid) IS NULL OR sr.encounter_id = CAST(:encounter AS uuid))
  AND (CAST(:tracking AS text) IS NULL OR (""" + _TRACKING + """) = CAST(:tracking AS text))
ORDER BY coalesce(sr.ext_signed_at, sr.created_at) DESC, sr.id DESC
LIMIT :limit OFFSET :offset
""")  # noqa: S608 (joins this module's constant fragments; the values are bound)
_ORDER_STATE = text("""
SELECT sr.id, sr.subject_patient_id, e.ext_facility_id, sr.status, sr.ext_cancel_reason,
       sr.ext_filler_order_number, """ + _TRACKING + """ AS tracking
FROM clinical.service_request sr
LEFT JOIN clinical.encounter e ON e.id = sr.encounter_id
""" + _LATEST_EVENT + """
WHERE sr.id = :id AND sr.intent = 'order'
""")  # noqa: S608 (joins this module's constant fragments; the values are bound)
_NAME = """LEFT JOIN LATERAL (SELECT x.family, x.given FROM clinical.human_name x
                    WHERE x.{owner} = {key}
                      AND coalesce(x.use, 'official') NOT IN
                          ('nickname', 'old', 'maiden', 'anonymous')
                    ORDER BY (x.use = 'official') DESC NULLS LAST, x.created_at, x.id
                    LIMIT 1) {alias} ON true"""
_PATIENT_NAME = _NAME.format(owner="patient_id", key="p.id", alias="pn")
_ORDERER_NAME = _NAME.format(owner="practitioner_id", key="sr.ext_signed_by_practitioner_id",
                             alias="rn")
_LAB_ORDER = text("".join(("""
SELECT sr.id, sr.status, sr.intent, sr.priority, sr.ext_signed_at, sr.code_system,
       sr.code_code, sr.code_display, sr.code_text,
       """, _ORDER_CATEGORY, """ AS category,
       p.birth_date, p.gender, pn.family AS patient_family, pn.given AS patient_given,
       (SELECT i.value FROM clinical.identifier i
         WHERE i.practitioner_id = sr.ext_signed_by_practitioner_id AND i.system = :npi
         ORDER BY i.created_at, i.id LIMIT 1) AS orderer_npi,
       rn.family AS orderer_family, rn.given AS orderer_given,
       lp.code AS performer_code, lp.name AS performer_name, t.test_code,
       (SELECT a.text FROM clinical.annotation a WHERE a.service_request_id = sr.id
         ORDER BY a.created_at, a.id LIMIT 1) AS note
FROM clinical.service_request sr
JOIN clinical.patient p ON p.id = sr.subject_patient_id
""", _PATIENT_NAME, "\n", _ORDERER_NAME, """
LEFT JOIN admin.compendium_test t ON t.id = sr.ext_compendium_test_id
LEFT JOIN admin.lab_provider lp ON lp.id = t.lab_provider_id
WHERE sr.id = :id
""")))
_STATUS_EVENT = text("""
INSERT INTO admin.service_request_status_event (id, tenant_id, service_request_id,
       fulfillment_status, occurred_at, integration_message_id, user_id, note,
       created_by_user_id, updated_by_user_id)
VALUES (gen_random_uuid(), NULLIF(current_setting('app.current_tenant_id', true), '')::uuid,
        :order, :status, clock_timestamp(), :message, :user, :note, :user, :user)
""")
_NOW = text("SELECT now()")

#: The NW message's idempotency key is this prefix and the order's ID (order_service).
NW_PREFIX = "orm:nw:"


def _params() -> dict[str, Any]:
    return {"snomed": systems.SNOMED, "imaging": IMAGING_CATEGORY[0], "lab": LAB_CATEGORY[0],
            "nw_prefix": NW_PREFIX}


def escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def escape_regex(value: str) -> str:
    """Literal text in a PostgreSQL regular expression: a backslash before anything that isn't
    a letter or digit (an escaped non-alphanumeric character is always itself)."""
    return "".join(c if c.isalnum() else "\\" + c for c in value)


def _code(system: str | None, code: str | None, display: str | None) -> Code | None:
    return Code(system, code, display) if system and code else None


def _order(r: Any) -> OrderRow:
    return OrderRow(
        id=r.id, patient_id=r.subject_patient_id, encounter_id=r.encounter_id,
        facility_id=r.ext_facility_id, status=r.status, category=r.category,
        code=_code(r.code_system, r.code_code, r.code_display), code_text=r.code_text,
        priority=r.priority, tracking=r.tracking, tracking_at=r.tracking_at,
        signed_at=r.ext_signed_at, signer_practitioner_id=r.ext_signed_by_practitioner_id,
        signer_name=r.signer_name, performer_name=r.performer_name, reason=r.reason,
        cancel_reason=r.ext_cancel_reason, result_id=r.result_id, version=r.meta_version_id,
        request_message_status=r.request_message_status)


# ---------------------------------------------------------------------------- the store
_LOCK_ORDERS = text(
    "SELECT id FROM clinical.service_request WHERE id = ANY(CAST(:ids AS uuid[])) "
    "ORDER BY id FOR UPDATE")


class OrderRepository(Protocol):
    async def tests(self, db: AsyncSession, *, query: str | None, category: str | None,
                    limit: int, offset: int, test_id: UUID | None = None
                    ) -> list[TestRow]: ...
    async def patient(self, db: AsyncSession, patient_id: UUID) -> PatientRef | None: ...
    async def encounter(self, db: AsyncSession, encounter_id: UUID) -> EncounterRef | None: ...
    async def practitioner_of_user(self, db: AsyncSession, user_id: UUID) -> UUID | None: ...
    async def has_recent_active(self, db: AsyncSession, patient_id: UUID, code: Code
                                ) -> bool: ...
    async def order(self, db: AsyncSession, order_id: UUID) -> OrderRow | None: ...
    async def lock_orders(self, db: AsyncSession, ids: Sequence[UUID]) -> None:
        """Row locks on these orders, in ID order (Sign & finish, #635 Stage 2)."""
    async def orders(self, db: AsyncSession, patient_id: UUID, *, encounter_id: UUID | None,
                     tracking: str | None, limit: int, offset: int) -> list[OrderRow]: ...
    async def create_draft(self, db: AsyncSession, data: DraftIn, user_id: UUID) -> UUID: ...
    async def sign(self, db: AsyncSession, order_id: UUID, *, if_version: int, user_id: UUID,
                   practitioner_id: UUID) -> None: ...
    async def cancel(self, db: AsyncSession, order_id: UUID, reason: str, *, if_version: int,
                     user_id: UUID, message_id: UUID | None) -> None: ...
    async def enter_in_error(self, db: AsyncSession, order_id: UUID, reason: str, *,
                             if_version: int, user_id: UUID) -> None: ...


class SqlOrderRepository:
    async def tests(self, db: AsyncSession, *, query: str | None, category: str | None,
                    limit: int, offset: int, test_id: UUID | None = None
                    ) -> list[TestRow]:
        rows = (await db.execute(_TESTS, _params() | {
            "loinc": systems.LOINC, "id": test_id, "category": category,
            "word": escape_regex(query) if query else None,
            "prefix": escape_like(query) + "%" if query else None,
            "limit": limit, "offset": offset})).all()
        codes: dict[UUID, list[Code]] = {}
        if rows:
            for c in (await db.execute(_TEST_CODES, {"ids": [r.id for r in rows],
                                                     "loinc": systems.LOINC})).all():
                codes.setdefault(c.compendium_test_id, []).append(
                    Code(systems.LOINC, c.code, c.display))
        return [TestRow(id=r.id, name=r.test_name, test_code=r.test_code, category=r.category,
                        provider_name=r.provider_name, provider_organization_id=r.organization_id,
                        specimen_type=r.specimen_type, requires_fasting=r.requires_fasting,
                        loinc=tuple(codes.get(r.id, ()))) for r in rows]

    async def patient(self, db: AsyncSession, patient_id: UUID) -> PatientRef | None:
        r = (await db.execute(_PATIENT, {"id": patient_id})).one_or_none()
        return PatientRef(r.id, bool(r.merged)) if r is not None else None

    async def encounter(self, db: AsyncSession, encounter_id: UUID) -> EncounterRef | None:
        r = (await db.execute(_ENCOUNTER, {"id": encounter_id})).one_or_none()
        return (EncounterRef(r.id, r.subject_patient_id, r.status, r.ext_facility_id)
                if r is not None else None)

    async def practitioner_of_user(self, db: AsyncSession, user_id: UUID) -> UUID | None:
        found: UUID | None = (await db.execute(_PRACTITIONER, {"id": user_id})
                              ).scalar_one_or_none()
        return found

    async def has_recent_active(self, db: AsyncSession, patient_id: UUID, code: Code) -> bool:
        return bool((await db.execute(_DUPLICATE, {
            "patient": patient_id, "system": code.system, "code": code.code,
            "days": DUPLICATE_DAYS})).scalar_one())

    async def lock_orders(self, db: AsyncSession, ids: Sequence[UUID]) -> None:
        await db.execute(_LOCK_ORDERS, {"ids": sorted(ids)})

    async def order(self, db: AsyncSession, order_id: UUID) -> OrderRow | None:
        r = (await db.execute(_ORDER, _params() | {"id": order_id})).one_or_none()
        return _order(r) if r is not None else None

    async def orders(self, db: AsyncSession, patient_id: UUID, *, encounter_id: UUID | None,
                     tracking: str | None, limit: int, offset: int) -> list[OrderRow]:
        rows = (await db.execute(_ORDERS, _params() | {
            "patient": patient_id, "encounter": encounter_id, "tracking": tracking,
            "limit": limit, "offset": offset})).all()
        return [_order(r) for r in rows]

    async def create_draft(self, db: AsyncSession, data: DraftIn, user_id: UUID) -> UUID:
        test = data.test
        loinc = test.loinc[0]
        code, display = CATEGORY_CODES[test.category]
        order = ServiceRequest(
            status="draft", intent="order", priority=data.priority,
            code_system=loinc.system, code_code=loinc.code, code_display=loinc.display,
            code_text=test.name[:200], subject_patient_id=data.patient_id,
            encounter_id=data.encounter_id,
            requester_practitioner_id=data.requester_practitioner_id,
            ext_compendium_test_id=test.id,
            ext_duplicate_override_reason=data.duplicate_override_reason,
            created_by_user_id=user_id, updated_by_user_id=user_id)
        order.category = [ServiceRequestCategory(category_system=systems.SNOMED,
                                                 category_code=code, category_display=display)]
        if data.reason:
            order.reason = [ServiceRequestReason(rank=1, reason_code_text=data.reason)]
        if test.provider_organization_id is not None:
            order.performer = [ServiceRequestPerformer(
                organization_id=test.provider_organization_id)]
        db.add(order)
        await db.flush()
        if data.note_to_performer:
            db.add(Annotation(service_request_id=order.id, text=data.note_to_performer,
                              time=await _now(db),
                              author_practitioner_id=data.requester_practitioner_id))
            await db.flush()
        order_id: UUID = order.id
        return order_id

    async def sign(self, db: AsyncSession, order_id: UUID, *, if_version: int, user_id: UUID,
                   practitioner_id: UUID) -> None:
        order = await _locked(db, order_id, if_version)
        if order.status != "draft":
            raise WrongState(order.status)
        now = await _now(db)
        order.status, order.authored_on = "active", now
        order.requester_practitioner_id = practitioner_id
        order.ext_signed_at, order.ext_signed_by_user_id = now, user_id
        order.ext_signed_by_practitioner_id = practitioner_id
        order.updated_by_user_id = user_id
        version = await _version(db, order)
        await _provenance(db, order_id, version, SIGNED, user_id, practitioner_id,
                          agent_type="author",
                          signature=_digest(_signed_content(order)))

    async def cancel(self, db: AsyncSession, order_id: UUID, reason: str, *, if_version: int,
                     user_id: UUID, message_id: UUID | None) -> None:
        order = await _locked(db, order_id, if_version)
        if order.status != "active":
            raise WrongState(order.status)
        order.status, order.ext_cancel_reason = "revoked", reason
        order.ext_fulfillment_status = "cancelled"
        order.updated_by_user_id = user_id
        version = await _version(db, order)
        await _provenance(db, order_id, version, ABORT, user_id,
                          await self.practitioner_of_user(db, user_id), reason=reason)
        await add_status_event(db, order_id, "cancelled", message_id=message_id, user_id=user_id)

    async def enter_in_error(self, db: AsyncSession, order_id: UUID, reason: str, *,
                             if_version: int, user_id: UUID) -> None:
        order = await _locked(db, order_id, if_version)
        if order.status != "draft":
            raise WrongState(order.status)
        order.status = "entered-in-error"
        order.updated_by_user_id = user_id
        version = await _version(db, order)
        await _provenance(db, order_id, version, NULLIFY, user_id,
                          await self.practitioner_of_user(db, user_id), reason=reason)


async def _now(db: AsyncSession) -> datetime:
    now: datetime = (await db.execute(_NOW)).scalar_one()
    return now


async def _locked(db: AsyncSession, order_id: UUID, if_version: int) -> ServiceRequest:
    order = (await db.execute(select(ServiceRequest).where(ServiceRequest.id == order_id)
                              .with_for_update().execution_options(populate_existing=True))
             ).scalar_one_or_none()
    if order is None:
        raise LookupError(order_id)
    if order.meta_version_id != if_version:
        raise StaleVersion(order.meta_version_id)
    return order


async def _version(db: AsyncSession, order: ServiceRequest) -> int:
    """Flushes and reads back the version this transaction gives the order (the ETag)."""
    await db.flush()
    await db.refresh(order, attribute_names=["meta_version_id", "meta_last_updated"])
    version: int = order.meta_version_id
    return version


def _signed_content(order: ServiceRequest) -> dict[str, Any]:
    return {"id": str(order.id), "status": order.status, "intent": order.intent,
            "priority": order.priority, "code": [order.code_system, order.code_code],
            "subject": str(order.subject_patient_id), "encounter": str(order.encounter_id),
            "requester": str(order.requester_practitioner_id),
            "test": str(order.ext_compendium_test_id), "signedAt": order.ext_signed_at}


def _digest(content: dict[str, Any]) -> str:
    """SHA-256 (hex) of the signed content as canonical JSON, as fhir_store signs notes."""
    body = json.dumps(content, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(body.encode()).hexdigest()


async def _provenance(db: AsyncSession, order_id: UUID, version: int,
                      activity: tuple[str, str, str | None], user_id: UUID,
                      practitioner_id: UUID | None, *, agent_type: str = "author",
                      reason: str | None = None, signature: str | None = None) -> None:
    """One Provenance for this version of the order, by the current user (their practitioner,
    or their name), recorded at the database's now(); a signature carries the content's
    SHA-256 and needs a practitioner."""
    now = await _now(db)
    prov = Provenance(target_resource_type="ServiceRequest", target_id=order_id,
                      target_version_id=version, recorded=now, created_by_user_id=user_id,
                      updated_by_user_id=user_id, activity_system=activity[0],
                      activity_code=activity[1], activity_display=activity[2],
                      reason_text=reason)
    db.add(prov)
    await db.flush()
    who_display = None
    if practitioner_id is None:
        who_display = (await db.execute(text(
            "SELECT display_name FROM admin.app_user WHERE id = :id"), {"id": user_id})
        ).scalar_one_or_none()
    db.add(ProvenanceAgent(provenance_id=prov.id, type_system=systems.PROVENANCE_AGENT_TYPE,
                           type_code=agent_type, who_practitioner_id=practitioner_id,
                           who_display=who_display))
    if signature is not None and practitioner_id is not None:
        db.add(ProvenanceSignature(provenance_id=prov.id, type_code=AUTHOR_SIGNATURE, when=now,
                                   who_practitioner_id=practitioner_id, data_sha256=signature))
    await db.flush()


# ------------------------------------------------- for the lab adapter and its send hooks
async def add_status_event(db: AsyncSession, order_id: UUID, status: str, *,
                           message_id: UUID | None = None, user_id: UUID | None = None,
                           note: str | None = None) -> None:
    """One ``service_request_status_event`` (insert-only), in the caller's clinic session; the
    worker's role may insert these (D23)."""
    await db.execute(_STATUS_EVENT, {"order": order_id, "status": status,
                                     "message": message_id, "user": user_id, "note": note})


async def order_state(db: AsyncSession, order_id: UUID) -> OrderState | None:
    r = (await db.execute(_ORDER_STATE, {"id": order_id})).one_or_none()
    if r is None:
        return None
    return OrderState(r.id, r.subject_patient_id, r.ext_facility_id, r.status, r.tracking,
                      r.ext_cancel_reason, r.ext_filler_order_number)


async def lab_order_data(db: AsyncSession, order_id: UUID) -> LabOrderData | None:
    r = (await db.execute(_LAB_ORDER, _params() | {"id": order_id, "npi": systems.NPI})
         ).one_or_none()
    if r is None:
        return None
    return LabOrderData(
        id=r.id, status=r.status, intent=r.intent, priority=r.priority, category=r.category,
        signed_at=r.ext_signed_at, code=_code(r.code_system, r.code_code, r.code_display),
        code_text=r.code_text, patient_birth_date=r.birth_date, patient_gender=r.gender,
        patient_family=r.patient_family, patient_given=_given(r.patient_given),
        orderer_npi=r.orderer_npi, orderer_family=r.orderer_family,
        orderer_given=_given(r.orderer_given), performer_code=r.performer_code,
        performer_name=r.performer_name, performer_test_code=r.test_code,
        note_to_performer=r.note)


def _given(value: Sequence[str] | None) -> tuple[str, ...]:
    return tuple(value or ())


# --------------------------------------------------- for the lab's answers (/hooks/lab)
@dataclass(frozen=True)
class ResultTarget:
    """What filing a lab answer needs about its order, read with the order locked."""
    id: UUID
    patient_id: UUID
    encounter_id: UUID | None
    facility_id: UUID | None  # the encounter's
    status: str
    tracking: str
    latest_event: str | None  # the latest status event's fulfillment status
    category: str
    filler_order_number: str | None
    performer_organization_id: UUID | None  # the test's lab, as an Organization
    lab_cancelled: bool  # the lab has answered our cancel already


_RESULT_TARGET = text("""
SELECT sr.id, sr.subject_patient_id, sr.encounter_id, e.ext_facility_id, sr.status,
       sr.ext_filler_order_number, ev.fulfillment_status AS latest_event,
       """ + _ORDER_CATEGORY + """ AS category, """ + _TRACKING + """ AS tracking,
       lp.organization_id,
       EXISTS (SELECT 1 FROM admin.service_request_status_event x
                 JOIN admin.integration_message m ON m.id = x.integration_message_id
                WHERE x.service_request_id = sr.id AND x.fulfillment_status = 'cancelled'
                  AND m.direction = 'inbound') AS lab_cancelled
FROM clinical.service_request sr
LEFT JOIN clinical.encounter e ON e.id = sr.encounter_id
""" + _LATEST_EVENT + """
LEFT JOIN admin.compendium_test t ON t.id = sr.ext_compendium_test_id
LEFT JOIN admin.lab_provider lp ON lp.id = t.lab_provider_id
WHERE sr.id = :id AND """ + _IS_ORDER + """
FOR UPDATE OF sr
""")  # noqa: S608 (joins this module's constant fragments; the values are bound)
# (a lab or imaging order only: a lab's answer naming a referral is an unknown correlation)


async def result_target(db: AsyncSession, order_id: UUID) -> ResultTarget | None:
    """The order a lab answer names, locked for this transaction (in the caller's clinic)."""
    r = (await db.execute(_RESULT_TARGET, _params() | {"id": order_id})).one_or_none()
    if r is None:
        return None
    return ResultTarget(r.id, r.subject_patient_id, r.encounter_id, r.ext_facility_id, r.status,
                        r.tracking, r.latest_event, r.category, r.ext_filler_order_number,
                        r.organization_id, r.lab_cancelled)


async def _system_update(db: AsyncSession, order_id: UUID, **values: Any) -> None:
    """Changes the order on the lab's word: no user made it (``updated_by_user_id`` empty)."""
    order = (await db.execute(select(ServiceRequest).where(ServiceRequest.id == order_id)
                              .execution_options(populate_existing=True))).scalar_one()
    for name, value in values.items():
        setattr(order, name, value)
    order.updated_by_user_id = None
    await db.flush()


async def acknowledge(db: AsyncSession, order_id: UUID, filler_order_number: str, *,
                      message_id: UUID | None) -> None:
    """The lab received the order: its filler order number on the order (the cancel carries
    it) and an ``acknowledged`` status event."""
    await _system_update(db, order_id, ext_filler_order_number=filler_order_number,
                         ext_fulfillment_status="acknowledged")
    await add_status_event(db, order_id, "acknowledged", message_id=message_id)


async def complete(db: AsyncSession, order_id: UUID, filler_order_number: str, *,
                   message_id: UUID | None) -> None:
    """The order's result is filed: FHIR ``completed`` (tracking ``resulted``) and a
    ``completed`` status event; the filler order number is kept when the lab sent none
    before."""
    await _system_update(db, order_id, status="completed", ext_fulfillment_status="completed",
                         ext_filler_order_number=filler_order_number)
    await add_status_event(db, order_id, "completed", message_id=message_id)
