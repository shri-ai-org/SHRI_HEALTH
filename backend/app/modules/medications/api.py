"""Medication list and prescriptions API (contracts/openapi/modules/medications.yaml; D28, D97,
D99). Built by Vimal under D97, reviewed by Thulasi as the medications owner. Each route's
operation_id is the contract's operationId, and the permission (`require`) is the first
dependency, so a caller without it gets 401 or 403 before anything else runs.

- ``listPharmacies``: the platform pharmacy directory (D50; built by Thulasi), for the desk's
  preferred pharmacy and the prescriber's choice. Reference data: no chart check, not audited.
- ``listMedications``, ``recordMedication``: the list (reported at rooming, or prescribed here).
- ``createPrescription``, ``getPrescription``, ``updatePrescription`` (If-Match),
  ``markPrescriptionEnteredInError``: drafts.
- ``checkPrescriptionSafety``, ``overrideAlert``: the fixed rules (D99) and their overrides.
- ``signAndSendPrescription`` (If-Match and the required Idempotency-Key, which core's tenant_db
  claims): the signature and the NewRx in the outbox, in one transaction.
- ``listRefillRequests``, ``respondToRefillRequest`` (#400; built by Thulasi): the patients'
  refill requests from the portal, and the prescriber's answer (refill_service.py). An approval
  writes a draft, which the safety check and sign-and-send above then take.

Drafting, editing, the safety check, overrides, signing and sending, and marking a draft wrong
are for MD and APP only (D110; for the clinical advisors to confirm, Q21): the service refuses
any other role with 403 permission-denied before it reads or writes anything.

Every patient route runs the restricted-chart check (D37) before it shows or changes anything,
and names the patient for core's audit where x-audit takes it from the result or the body. The
repository, the chart check, the audit hook and the partner (outbox and events) are dependencies
the tests replace. Not built: discontinue, reconciliation, cancel, change and outside history
(after the demo; not in this contract yet, or Q13), and the pharmacy's own refill and change
requests (T35).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import access as core_access
from app.core import audit as core_audit
from app.core.deps import CurrentUser, require, tenant_db

from ..patients import service as patients
from ..patients.repository import SqlPatientRepository
from . import (
    medication_alerts,
    partner_bridge,  # noqa: F401  (registers with core's partner registries)
    refill_service,
    schemas,
    service,
)
from .partner import Partner, partner
from .refill_repository import RefillReads, RefillStore, SqlRefillReads, SqlRefillStore
from .repository import MedicationRepository, PrescriptionRow, SqlMedicationRepository

router = APIRouter(tags=["medications"])

AuditPatients = Callable[[Request, Iterable[UUID]], None]
API = "/api/v1"
PRESCRIPTION = "/prescriptions/{prescriptionId}"


def repository() -> MedicationRepository:
    return SqlMedicationRepository()


def chart_check() -> service.ChartCheck:
    """FastAPI dependency: core's restricted-chart check (404, or 403 break-glass-required)."""
    return core_access.ensure_chart_access


def audit_hook() -> AuditPatients:
    """FastAPI dependency: core's audit hook naming the patients (x-audit patient "result" or
    "body:/patientId")."""
    return core_audit.audit_patients


DB = Annotated[AsyncSession, Depends(tenant_db)]
Repo = Annotated[MedicationRepository, Depends(repository)]
Check = Annotated[service.ChartCheck, Depends(chart_check)]
Audit = Annotated[AuditPatients, Depends(audit_hook)]
Outbox = Annotated[Partner, Depends(partner)]
PatientId = Annotated[UUID, Path(alias="patientId")]
PrescriptionId = Annotated[UUID, Path(alias="prescriptionId")]
AlertId = Annotated[UUID, Path(alias="alertId")]
Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[str | None, Query(max_length=512, pattern=r"^[A-Za-z0-9_-]+$")]
IfMatch = Annotated[str | None, Header(alias="If-Match")]
NameQuery = Annotated[str | None, Query(alias="q", min_length=2, max_length=200)]
PostalCode = Annotated[str | None, Query(alias="postalCode", pattern=r"^\d{5}$", max_length=5)]
MailOrder = Annotated[bool | None, Query(alias="mailOrder")]


def _prescription(response: Response, row: PrescriptionRow) -> schemas.Prescription:
    response.headers["ETag"] = service.etag(row.version)
    return service.to_prescription(row)


# ------------------------------------------------------------------- the pharmacy directory
@router.get("/pharmacies", operation_id="listPharmacies", response_model=schemas.PharmacyList,
            response_model_exclude_none=True)
async def list_pharmacies(
    user: Annotated[CurrentUser, Depends(require("pharmacies:read"))], db: DB, repo: Repo,
    q: NameQuery = None, postal_code: PostalCode = None, mail_order: MailOrder = None,
    limit: Limit = 25, cursor: Cursor = None,
) -> schemas.PharmacyList:
    return await service.list_pharmacies(db, repo, name=q, postal_code=postal_code,
                                         mail_order=mail_order, limit=limit, cursor=cursor)


# ------------------------------------------------------------------------------ the list
@router.get("/patients/{patientId}/medications", operation_id="listMedications",
            response_model=schemas.MedicationList, response_model_exclude_none=True)
async def list_medications(
    user: Annotated[CurrentUser, Depends(require("medications:read"))],
    patient_id: PatientId, db: DB, repo: Repo, check: Check,
    status: Literal["active", "completed", "stopped"] | None = None,
    limit: Limit = 25, cursor: Cursor = None,
) -> schemas.MedicationList:
    return await service.list_medications(db, repo, check, user, patient_id, status=status,
                                          limit=limit, cursor=cursor)


def lab_reader() -> medication_alerts.LabReader:
    """FastAPI dependency: the results the medication rules read, as the caller (D127)."""
    return medication_alerts.read_labs


Labs = Annotated[medication_alerts.LabReader, Depends(lab_reader)]


@router.get("/patients/{patientId}/medication-alerts", operation_id="listMedicationAlerts",
            response_model=schemas.MedicationRuleAlertList, response_model_exclude_none=True)
async def list_medication_alerts(
    user: Annotated[CurrentUser, Depends(require("medications:read"))],
    patient_id: PatientId, db: DB, repo: Repo, check: Check, labs: Labs,
) -> schemas.MedicationRuleAlertList:
    return await medication_alerts.list_medication_alerts(db, repo, check, labs, user,
                                                          patient_id)


@router.get("/encounters/{encounterId}/prescriptions", operation_id="listEncounterPrescriptions",
            response_model=schemas.PrescriptionList, response_model_exclude_none=True)
async def list_encounter_prescriptions(
    user: Annotated[CurrentUser, Depends(require("prescriptions:read"))],
    encounter_id: Annotated[UUID, Path(alias="encounterId")], request: Request, db: DB,
    repo: Repo, check: Check, audit: Audit, limit: Limit = 25, cursor: Cursor = None,
) -> schemas.PrescriptionList:
    found, patient_id = await service.list_encounter_prescriptions(
        db, repo, check, user, encounter_id, limit=limit, cursor=cursor)
    audit(request, [patient_id])  # x-audit patient "result"
    return found


@router.post("/patients/{patientId}/medications", operation_id="recordMedication",
             status_code=status.HTTP_201_CREATED, response_model=schemas.Medication,
             response_model_exclude_none=True)
async def record_medication(
    user: Annotated[CurrentUser, Depends(require("medications:create"))],
    patient_id: PatientId, body: schemas.MedicationCreate, response: Response, db: DB,
    repo: Repo, check: Check,
) -> schemas.Medication:
    created = await service.record_medication(db, repo, check, user, patient_id, body)
    await db.commit()
    # The contract has no URL for one list entry; Location names the list it was added to.
    response.headers["Location"] = f"{API}/patients/{patient_id}/medications"
    return created


# --------------------------------------------------------------------------- drafts
@router.post("/prescriptions", operation_id="createPrescription",
             status_code=status.HTTP_201_CREATED, response_model=schemas.Prescription,
             response_model_exclude_none=True)
async def create_prescription(
    user: Annotated[CurrentUser, Depends(require("prescriptions:create"))],
    body: schemas.PrescriptionCreate, request: Request, response: Response, db: DB, repo: Repo,
    check: Check, audit: Audit,
) -> schemas.Prescription:
    row, patient_id = await service.create_prescription(db, repo, check, user, body)
    audit(request, [patient_id])  # x-audit patient "body:/patientId"
    await db.commit()
    response.headers["Location"] = f"{API}/prescriptions/{row.id}"
    return _prescription(response, row)


@router.get(PRESCRIPTION, operation_id="getPrescription", response_model=schemas.Prescription,
            response_model_exclude_none=True)
async def get_prescription(
    user: Annotated[CurrentUser, Depends(require("prescriptions:read"))],
    prescription_id: PrescriptionId, request: Request, response: Response, db: DB, repo: Repo,
    check: Check, audit: Audit,
) -> schemas.Prescription:
    row = await service.readable(db, repo, check, user, prescription_id)
    audit(request, [row.patient_id])  # x-audit patient "result"
    return _prescription(response, row)


@router.patch(PRESCRIPTION, operation_id="updatePrescription",
              response_model=schemas.Prescription, response_model_exclude_none=True)
async def update_prescription(
    user: Annotated[CurrentUser, Depends(require("prescriptions:update"))],
    prescription_id: PrescriptionId, body: schemas.PrescriptionPatch, request: Request,
    response: Response, db: DB, repo: Repo, check: Check, audit: Audit,
    if_match: IfMatch = None,
) -> schemas.Prescription:
    current = await service.prescribable(db, repo, check, user, prescription_id)
    if not body.model_fields_set:
        raise service.invalid("", "required")  # minProperties: 1
    row = await service.update_prescription(db, repo, current, body, if_match)
    audit(request, [row.patient_id])
    await db.commit()
    return _prescription(response, row)


@router.post(f"{PRESCRIPTION}/entered-in-error", operation_id="markPrescriptionEnteredInError",
             response_model=schemas.Prescription, response_model_exclude_none=True)
async def mark_prescription_entered_in_error(
    user: Annotated[CurrentUser, Depends(require("prescriptions:entered-in-error"))],
    prescription_id: PrescriptionId, body: schemas.PrescriptionEnteredInError,
    request: Request, response: Response, db: DB, repo: Repo, check: Check, audit: Audit,
) -> schemas.Prescription:
    current = await service.prescribable(db, repo, check, user, prescription_id)
    row = await service.enter_in_error(db, repo, current, body.reason)
    audit(request, [row.patient_id])
    await db.commit()
    return _prescription(response, row)


# ------------------------------------------------------------- safety check, override
@router.post(f"{PRESCRIPTION}/safety-check", operation_id="checkPrescriptionSafety",
             response_model=schemas.SafetyCheckResult, response_model_exclude_none=True)
async def check_prescription_safety(
    user: Annotated[CurrentUser, Depends(require("prescriptions:safety-check"))],
    prescription_id: PrescriptionId, request: Request, db: DB, repo: Repo, check: Check,
    audit: Audit,
) -> schemas.SafetyCheckResult:
    current = await service.prescribable(db, repo, check, user, prescription_id)
    result, row = await service.check_safety(db, repo, current)
    audit(request, [row.patient_id])
    await db.commit()
    return result


@router.post("/alerts/{alertId}/override", operation_id="overrideAlert",
             response_model=schemas.SafetyAlert, response_model_exclude_none=True)
async def override_alert(
    user: Annotated[CurrentUser, Depends(require("alerts:override"))],
    alert_id: AlertId, body: schemas.AlertOverride, request: Request, db: DB, repo: Repo,
    check: Check, audit: Audit,
) -> schemas.SafetyAlert:
    alert, patient_id = await service.override(db, repo, check, user, alert_id, body.reason)
    audit(request, [patient_id])
    await db.commit()
    return alert


# ------------------------------------------------------------------------ sign and send
@router.post(f"{PRESCRIPTION}/sign-and-send", operation_id="signAndSendPrescription",
             response_model=schemas.Prescription, response_model_exclude_none=True)
async def sign_and_send_prescription(
    user: Annotated[CurrentUser, Depends(require("prescriptions:sign-and-send"))],
    prescription_id: PrescriptionId, request: Request, response: Response, db: DB, repo: Repo,
    check: Check, audit: Audit, outbox: Outbox, if_match: IfMatch = None,
) -> schemas.Prescription:
    current = await service.prescribable(db, repo, check, user, prescription_id)
    row = await service.sign_and_send(db, repo, outbox, user, current, if_match)
    audit(request, [row.patient_id])
    await db.commit()  # signed, Provenance, on the list and NewRx queued: together or not at all
    return _prescription(response, row)


# ------------------------------------------------------------------------ refill requests
def refill_reads() -> RefillReads:
    return SqlRefillReads()


def refill_store() -> RefillStore:
    return SqlRefillStore()


def chart_view() -> refill_service.ChartView:
    """FastAPI dependency: core's chart access, read without refusing or auditing (D37)."""
    return core_access.chart_access


def patient_summaries() -> refill_service.Summaries:
    """FastAPI dependency: the patients' minimum-necessary summaries (D54), by ID."""
    async def find(db: AsyncSession, patient_ids: list[UUID]) -> dict[UUID, Any]:
        found = await patients.summaries(db, SqlPatientRepository(), patient_ids)
        return {s.id: s for s in found}
    return find


Reads = Annotated[RefillReads, Depends(refill_reads)]
Store = Annotated[RefillStore, Depends(refill_store)]
View = Annotated[refill_service.ChartView, Depends(chart_view)]
Summaries = Annotated[refill_service.Summaries, Depends(patient_summaries)]


@router.get("/refill-requests", operation_id="listRefillRequests",
            response_model=schemas.RefillRequestList, response_model_exclude_none=True)
async def list_refill_requests(
    user: Annotated[CurrentUser, Depends(require("refill-requests:read"))], request: Request,
    db: DB, reads: Reads, view: View, summaries: Summaries, audit: Audit,
    status: schemas.RefillStatus = "requested", limit: Limit = 25, cursor: Cursor = None,
) -> schemas.RefillRequestList:
    found, patient_ids = await refill_service.list_requests(
        db, reads, view, summaries, user, status=status, limit=limit, cursor=cursor)
    audit(request, patient_ids)  # x-audit patient "result": every patient returned
    return found


@router.post("/refill-requests/{refillRequestId}/respond", operation_id="respondToRefillRequest",
             response_model=schemas.RefillRequest, response_model_exclude_none=True)
async def respond_to_refill_request(
    user: Annotated[CurrentUser, Depends(require("refill-requests:respond"))],
    refill_request_id: Annotated[UUID, Path(alias="refillRequestId")],
    body: schemas.RefillRequestResponse, request: Request, db: DB, reads: Reads, store: Store,
    repo: Repo, check: Check, summaries: Summaries, audit: Audit,
) -> schemas.RefillRequest:
    answered = await refill_service.respond(db, reads, repo, store, check, summaries, user,
                                            refill_request_id, body)
    audit(request, [answered.patient_id])
    await db.commit()  # the answer and the approved draft: together or not at all
    return answered


# The patient portal's own medication list (portal_api.py), on this module's router.
from .portal_api import router as _portal_router  # noqa: E402 (after this module's routes)

router.include_router(_portal_router)

# Therapy plans (#635 W10, therapy_plan_api.py), on this module's router.
from .therapy_plan_api import router as _therapy_plan_router  # noqa: E402

router.include_router(_therapy_plan_router)
