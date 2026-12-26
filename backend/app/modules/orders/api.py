"""Orders and results API (contracts/openapi/modules/orders.yaml; x-owner Thulasi). Each route's
operation_id is the contract's operationId, and the permission (`require`) is the first
dependency, so a caller without it gets 401 or 403 before anything else runs.

- ``listLabResults``, ``listImagingReports``: the doctor's reads of a patient's lab results and
  imaging reports (the record's Test results and Imaging reports tabs), after core's
  restricted-chart check (D37). Their x-audit takes the patient from the path.
- ``listOrderableTests``: the compendium (reference data; not audited).
- ``listOrders``, ``getOrder``: a patient's orders with their tracking status.
- ``createOrder``: a draft (``409 duplicate-order`` for the same test within 7 days, unless
  overridden with a reason).
- ``signAndSendOrder`` (If-Match and the required Idempotency-Key, which core's tenant_db
  claims): the signature and the LabOrder in the outbox, in one transaction; the outbox worker
  sends it to the lab (the simulated lab for the demo) and its hooks move it to ``sent``
  (partner_bridge.py); the lab's acknowledgement and result come back through ``/hooks/lab``
  (core's receiveLabMessage), filed by lab_inbound.py, and the reads above show the result.
- ``cancelOrder``, ``markOrderEnteredInError`` (If-Match): a signed order cancelled with a
  reason (and a cancel to the lab once it has it); a draft written by mistake.

Every order route names the patient for core's audit (x-audit patient "result" or
"body:/patientId"). Not built here: the AOE questions, medical necessity, lab accounts and
providers.
- ``listReferrals``, ``createReferral``, ``updateReferralStatus`` (If-Match): outbound
  referrals, signed when created, then moved on to scheduled, completed or cancelled
  (referral_service.py; ServiceRequest rows, referral_repository.py).
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import access as core_access
from app.core import audit as core_audit
from app.core.deps import CurrentUser, require, tenant_db
from app.core.errors import ValidationFailed, field_error

from . import (
    ai_answer,
    comparison,
    nurse_comm_service,
    order_batch_service,
    order_service,
    order_set_service,
    orderable_search,
    partner_bridge,  # noqa: F401  (registers the lab builder and send hooks with core)
    referral_service,
    schemas,
    service,
)
from .nurse_comm_repository import NurseCommRepository, NurseCommRow, SqlNurseCommRepository
from .order_batch_repository import BatchRepository, BatchRow, SqlBatchRepository
from .order_repository import OrderRepository, OrderRow, SqlOrderRepository
from .order_set_repository import OrderSetRepository, SqlOrderSetRepository, SqlTemplateReads
from .partner import Partner, partner
from .referral_repository import ReferralRepository, ReferralRow, SqlReferralRepository
from .repository import ResultsRepository, SqlResultsRepository

router = APIRouter(tags=["orders"])

API = "/api/v1"
LAB_RESULTS = "/patients/{patientId}/lab-results"
IMAGING_REPORTS = "/patients/{patientId}/imaging-reports"
ORDER = "/orders/{orderId}"
AuditPatients = Callable[[Request, Iterable[UUID]], None]


def repository() -> ResultsRepository:
    return SqlResultsRepository()


def order_repository() -> OrderRepository:
    return SqlOrderRepository()


def order_set_repository() -> OrderSetRepository:
    return SqlOrderSetRepository()


def template_reads() -> orderable_search.TemplateReads:
    return SqlTemplateReads()


def chart_check() -> service.ChartCheck:
    """Core's restricted-chart check (D37; 404 unknown patient, 403 break-glass-required)."""
    return core_access.ensure_chart_access


def audit_hook() -> AuditPatients:
    """Core's audit hook naming the patients (x-audit patient "result" or "body:/patientId")."""
    return core_audit.audit_patients


DB = Annotated[AsyncSession, Depends(tenant_db)]
Repo = Annotated[ResultsRepository, Depends(repository)]
Orders = Annotated[OrderRepository, Depends(order_repository)]
OrderSets = Annotated[OrderSetRepository, Depends(order_set_repository)]
Templates = Annotated[orderable_search.TemplateReads, Depends(template_reads)]
Check = Annotated[service.ChartCheck, Depends(chart_check)]
Audit = Annotated[AuditPatients, Depends(audit_hook)]
Outbox = Annotated[Partner, Depends(partner)]
PatientId = Annotated[UUID, Path(alias="patientId")]
OrderId = Annotated[UUID, Path(alias="orderId")]
Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[str | None, Query(max_length=512, pattern=r"^[A-Za-z0-9_-]+$")]
IfMatch = Annotated[str | None, Header(alias="If-Match")]


def _order(response: Response, row: OrderRow) -> schemas.Order:
    response.headers["ETag"] = order_service.etag(row.version)
    return order_service.to_order(row)


# ---------------------------------------------------------------------- results and reports
@router.get(LAB_RESULTS, operation_id="listLabResults", response_model=schemas.LabResultList,
            response_model_exclude_none=True)
async def list_lab_results(
    user: Annotated[CurrentUser, Depends(require("results:read"))],
    patient_id: PatientId, db: DB, repo: Repo, check: Check,
    limit: Limit = 25, cursor: Cursor = None,
) -> schemas.LabResultList:
    items, next_cursor = await service.lab_results(db, repo, check, user, patient_id,
                                                   limit=limit, cursor=cursor)
    return schemas.LabResultList(items=items, next_cursor=next_cursor)


@router.get(IMAGING_REPORTS, operation_id="listImagingReports",
            response_model=schemas.ImagingReportList, response_model_exclude_none=True)
async def list_imaging_reports(
    user: Annotated[CurrentUser, Depends(require("results:read"))],
    patient_id: PatientId, db: DB, repo: Repo, check: Check,
    limit: Limit = 25, cursor: Cursor = None,
) -> schemas.ImagingReportList:
    items, next_cursor = await service.imaging_reports(db, repo, check, user, patient_id,
                                                       limit=limit, cursor=cursor)
    return schemas.ImagingReportList(items=items, next_cursor=next_cursor)


def comparison_repository() -> comparison.ComparisonRepository:
    return comparison.SqlComparisonRepository()


@router.get("/patients/{patientId}/results-comparison", operation_id="getResultsComparison",
            response_model=schemas.ResultsComparison, response_model_exclude_none=True)
async def get_results_comparison(
    user: Annotated[CurrentUser, Depends(require("results:read"))],
    patient_id: PatientId, db: DB, check: Check,
    grid: Annotated[comparison.ComparisonRepository, Depends(comparison_repository)],
    groups: Annotated[str | None, Query(max_length=60,
                                        pattern=r"^[a-z-]+(,[a-z-]+){0,3}$")] = None,
    columns: Annotated[int, Query(ge=1, le=12)] = 6, before: Cursor = None,
) -> schemas.ResultsComparison:
    chosen = None
    if groups is not None:
        names = groups.split(",")
        if len(set(names)) != len(names) or not set(names) <= set(comparison.GROUPS):
            raise ValidationFailed(errors=[field_error("query", "/groups", "not-allowed-value")])
        chosen = [g for g in comparison.GROUPS if g in names]
    return await service.results_comparison(db, grid, check, user, patient_id, groups=chosen,
                                            columns=columns, before=before)


# --------------------------------------------------------------------------- the compendium
@router.get("/lab-compendium", operation_id="listOrderableTests",
            response_model=schemas.OrderableTestList, response_model_exclude_none=True)
async def list_orderable_tests(
    user: Annotated[CurrentUser, Depends(require("lab-compendium:read"))], db: DB,
    orders: Orders, limit: Limit = 25, cursor: Cursor = None,
    q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    category: schemas.OrderCategory | None = None,
) -> schemas.OrderableTestList:
    return await order_service.list_tests(db, orders, query=q, category=category, limit=limit,
                                          cursor=cursor)


@router.get("/order-sets", operation_id="listOrderSets", response_model=schemas.OrderSetList,
            response_model_exclude_none=True)
async def list_order_sets(
    user: Annotated[CurrentUser, Depends(require("order-sets:read"))], db: DB, sets: OrderSets,
    limit: Limit = 25, cursor: Cursor = None,
    q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
) -> schemas.OrderSetList:
    return await order_set_service.list_sets(db, sets, user, query=q, limit=limit,
                                             cursor=cursor)


@router.get("/orderables", operation_id="searchOrderables",
            response_model=schemas.OrderableList, response_model_exclude_none=True)
async def search_orderables(
    user: Annotated[CurrentUser, Depends(require("lab-compendium:read"))], db: DB,
    orders: Orders, sets: OrderSets, templates: Templates,
    q: Annotated[str, Query(min_length=1, max_length=100)],
    limit: Limit = 25, cursor: Cursor = None, kind: schemas.OrderableKind | None = None,
) -> schemas.OrderableList:
    return await orderable_search.search(db, orders, sets, templates, user, query=q, kind=kind,
                                         limit=limit, cursor=cursor)


@router.get("/order-sets/{orderSetId}", operation_id="getOrderSet",
            response_model=schemas.OrderSet, response_model_exclude_none=True)
async def get_order_set(
    user: Annotated[CurrentUser, Depends(require("order-sets:read"))],
    order_set_id: Annotated[UUID, Path(alias="orderSetId")], db: DB, sets: OrderSets,
) -> schemas.OrderSet:
    return await order_set_service.get_set(db, sets, user, order_set_id)


def batch_repository() -> BatchRepository:
    return SqlBatchRepository()


Batches = Annotated[BatchRepository, Depends(batch_repository)]
OrderBatchId = Annotated[UUID, Path(alias="orderBatchId")]


async def _batch(response: Response, db: AsyncSession, orders: OrderRepository,
                 row: BatchRow) -> schemas.OrderBatch:
    response.headers["ETag"] = order_service.etag(row.version)
    return await order_batch_service.to_batch(db, orders, row)


@router.post("/order-sets/{orderSetId}/apply", operation_id="applyOrderSet",
             status_code=status.HTTP_201_CREATED, response_model=schemas.OrderBatch,
             response_model_exclude_none=True)
async def apply_order_set(
    user: Annotated[CurrentUser, Depends(require("orders:create"))],
    order_set_id: Annotated[UUID, Path(alias="orderSetId")], body: schemas.OrderSetApply,
    request: Request, response: Response, db: DB, orders: Orders, sets: OrderSets,
    batches: Batches, check: Check, audit: Audit,
) -> schemas.OrderBatch:
    row = await order_batch_service.apply(db, orders, sets, batches, check, user, order_set_id,
                                          body)
    audit(request, [body.patient_id])  # x-audit patient "body:/patientId"
    if any(i.duplicate_override_reason is not None for i in body.items):
        core_audit.audit_detail(request, action="create", reason="duplicate-order-override")
    shown = await _batch(response, db, orders, row)  # read inside the transaction (RLS)
    await db.commit()  # the batch and every draft together, or none
    response.headers["Location"] = f"{API}/order-batches/{row.id}"
    return shown


@router.get("/order-batches/{orderBatchId}", operation_id="getOrderBatch",
            response_model=schemas.OrderBatch, response_model_exclude_none=True)
async def get_order_batch(
    user: Annotated[CurrentUser, Depends(require("orders:read"))], batch_id: OrderBatchId,
    request: Request, response: Response, db: DB, orders: Orders, batches: Batches,
    check: Check, audit: Audit,
) -> schemas.OrderBatch:
    row = await order_batch_service.readable(db, batches, check, user, batch_id)
    audit(request, [row.patient_id])  # x-audit patient "result"
    return await _batch(response, db, orders, row)


@router.post("/order-batches/{orderBatchId}/sign-and-send",
             operation_id="signAndSendOrderBatch", response_model=schemas.OrderBatch,
             response_model_exclude_none=True)
async def sign_and_send_order_batch(
    user: Annotated[CurrentUser, Depends(require("orders:sign-and-send"))],
    batch_id: OrderBatchId, request: Request, response: Response, db: DB, orders: Orders,
    batches: Batches, check: Check, audit: Audit, outbox: Outbox, if_match: IfMatch = None,
) -> schemas.OrderBatch:
    row = await order_batch_service.sign(db, orders, batches, outbox, check, user, batch_id,
                                         if_match)
    audit(request, [row.patient_id])  # x-audit patient "result"
    shown = await _batch(response, db, orders, row)  # read inside the transaction (RLS)
    await db.commit()  # every order signed and queued, and the batch: together or not at all
    return shown


# --------------------------------------------------------------- nurse communications (W3)
def nurse_comm_repository() -> NurseCommRepository:
    return SqlNurseCommRepository()


Comms = Annotated[NurseCommRepository, Depends(nurse_comm_repository)]
CommId = Annotated[UUID, Path(alias="nurseCommunicationId")]
COMM = "/nurse-communications/{nurseCommunicationId}"


def _comm(response: Response, row: NurseCommRow) -> schemas.NurseCommunication:
    response.headers["ETag"] = order_service.etag(row.version)
    return nurse_comm_service.to_comm(row)


@router.post("/nurse-communications", operation_id="createNurseCommunication",
             status_code=status.HTTP_201_CREATED, response_model=schemas.NurseCommunication,
             response_model_exclude_none=True)
async def create_nurse_communication(
    user: Annotated[CurrentUser, Depends(require("nurse-communications:create"))],
    body: schemas.NurseCommunicationCreate, request: Request, response: Response, db: DB,
    orders: Orders, comms: Comms, check: Check, audit: Audit,
) -> schemas.NurseCommunication:
    row = await nurse_comm_service.create(db, orders, comms, check, user, body)
    audit(request, [body.patient_id])  # x-audit patient "body:/patientId"
    shown = _comm(response, row)
    await db.commit()  # the signed order, its Provenance and its inbox item together
    response.headers["Location"] = f"{API}/nurse-communications/{row.id}"
    return shown


@router.get(COMM, operation_id="getNurseCommunication",
            response_model=schemas.NurseCommunication, response_model_exclude_none=True)
async def get_nurse_communication(
    user: Annotated[CurrentUser, Depends(require("nurse-communications:read"))],
    comm_id: CommId, request: Request, response: Response, db: DB, comms: Comms,
    check: Check, audit: Audit,
) -> schemas.NurseCommunication:
    row = await nurse_comm_service.readable(db, comms, check, user, comm_id)
    audit(request, [row.patient_id])  # x-audit patient "result"
    return _comm(response, row)


@router.get("/patients/{patientId}/nurse-communications",
            operation_id="listPatientNurseCommunications",
            response_model=schemas.NurseCommunicationList, response_model_exclude_none=True)
async def list_patient_nurse_communications(
    user: Annotated[CurrentUser, Depends(require("nurse-communications:read"))],
    patient_id: PatientId, request: Request, db: DB, comms: Comms, check: Check,
    audit: Audit, limit: Limit = 25, cursor: Cursor = None,
    comm_status: Annotated[schemas.NurseCommunicationStatus | None,
                           Query(alias="status")] = None,
) -> schemas.NurseCommunicationList:
    found = await nurse_comm_service.for_patient(db, comms, check, user, patient_id,
                                                 status=comm_status, limit=limit,
                                                 cursor=cursor)
    audit(request, [patient_id])  # x-audit patient "patientId"
    return found


@router.post(f"{COMM}/complete", operation_id="completeNurseCommunication",
             response_model=schemas.NurseCommunication, response_model_exclude_none=True)
async def complete_nurse_communication(
    user: Annotated[CurrentUser, Depends(require("nurse-communications:complete"))],
    comm_id: CommId, body: schemas.NurseCommunicationComplete, request: Request,
    response: Response, db: DB, orders: Orders, comms: Comms, check: Check, audit: Audit,
    if_match: IfMatch = None,
) -> schemas.NurseCommunication:
    row = await nurse_comm_service.complete(db, orders, comms, check, user, comm_id,
                                            body.note, if_match)
    audit(request, [row.patient_id])
    shown = _comm(response, row)
    await db.commit()  # completed, its Provenance and its inbox item together
    return shown


@router.post(f"{COMM}/cancel", operation_id="cancelNurseCommunication",
             response_model=schemas.NurseCommunication, response_model_exclude_none=True)
async def cancel_nurse_communication(
    user: Annotated[CurrentUser, Depends(require("orders:cancel"))], comm_id: CommId,
    body: schemas.NurseCommunicationCancel, request: Request, response: Response, db: DB,
    orders: Orders, comms: Comms, check: Check, audit: Audit, if_match: IfMatch = None,
) -> schemas.NurseCommunication:
    row = await nurse_comm_service.cancel(db, orders, comms, check, user, comm_id,
                                          body.reason, if_match)
    audit(request, [row.patient_id])
    shown = _comm(response, row)
    await db.commit()
    return shown


@router.post(f"{COMM}/entered-in-error", operation_id="markNurseCommunicationEnteredInError",
             response_model=schemas.NurseCommunication, response_model_exclude_none=True)
async def mark_nurse_communication_entered_in_error(
    user: Annotated[CurrentUser, Depends(require("orders:entered-in-error"))],
    comm_id: CommId, body: schemas.NurseCommunicationEnteredInError, request: Request,
    response: Response, db: DB, orders: Orders, comms: Comms, check: Check, audit: Audit,
    if_match: IfMatch = None,
) -> schemas.NurseCommunication:
    row = await nurse_comm_service.enter_in_error(db, orders, comms, check, user, comm_id,
                                                  body.reason, if_match)
    audit(request, [row.patient_id])
    shown = _comm(response, row)
    await db.commit()
    return shown


# ----------------------------------------------------------------------------------- orders
@router.get("/orders", operation_id="listOrders", response_model=schemas.OrderList,
            response_model_exclude_none=True)
async def list_orders(
    user: Annotated[CurrentUser, Depends(require("orders:read"))], request: Request, db: DB,
    orders: Orders, check: Check, audit: Audit,
    patient_id: Annotated[UUID, Query(alias="patientId")],
    encounter_id: Annotated[UUID | None, Query(alias="encounterId")] = None,
    tracking: Annotated[schemas.OrderTrackingStatus | None, Query(alias="status")] = None,
    limit: Limit = 25, cursor: Cursor = None,
) -> schemas.OrderList:
    found = await order_service.list_orders(db, orders, check, user, patient_id,
                                            encounter_id=encounter_id, tracking=tracking,
                                            limit=limit, cursor=cursor)
    audit(request, [patient_id])  # x-audit patient "result"
    return found


@router.post("/orders", operation_id="createOrder", status_code=status.HTTP_201_CREATED,
             response_model=schemas.Order, response_model_exclude_none=True)
async def create_order(
    user: Annotated[CurrentUser, Depends(require("orders:create"))], body: schemas.OrderCreate,
    request: Request, response: Response, db: DB, orders: Orders, check: Check, audit: Audit,
) -> schemas.Order:
    if body.ai_chart_answer_id is not None:  # D127: before anything is written
        await ai_answer.confirm(db, user, body.ai_chart_answer_id, body.patient_id)
    row = await order_service.create_order(db, orders, check, user, body)
    audit(request, [body.patient_id])  # x-audit patient "body:/patientId"
    if body.ai_chart_answer_id is not None:
        await ai_answer.keep(db, row.id, body.ai_chart_answer_id)
        core_audit.audit_detail(request, action="create", reason=ai_answer.AUDIT_REASON)
    if body.duplicate_override_reason is not None:  # the override is audited (#400)
        core_audit.audit_detail(request, action="create", reason="duplicate-order-override")
    await db.commit()
    response.headers["Location"] = f"{API}/orders/{row.id}"
    return _order(response, row)


@router.get(ORDER, operation_id="getOrder", response_model=schemas.Order,
            response_model_exclude_none=True)
async def get_order(
    user: Annotated[CurrentUser, Depends(require("orders:read"))], order_id: OrderId,
    request: Request, response: Response, db: DB, orders: Orders, check: Check, audit: Audit,
) -> schemas.Order:
    row = await order_service.readable(db, orders, check, user, order_id)
    audit(request, [row.patient_id])  # x-audit patient "result"
    return _order(response, row)


@router.post(f"{ORDER}/sign-and-send", operation_id="signAndSendOrder",
             response_model=schemas.Order, response_model_exclude_none=True)
async def sign_and_send_order(
    user: Annotated[CurrentUser, Depends(require("orders:sign-and-send"))], order_id: OrderId,
    request: Request, response: Response, db: DB, orders: Orders, check: Check, audit: Audit,
    outbox: Outbox, if_match: IfMatch = None,
) -> schemas.Order:
    current = await order_service.writable(db, orders, check, user, order_id)
    row = await order_service.sign_and_send(db, orders, outbox, user, current, if_match)
    audit(request, [row.patient_id])
    await db.commit()  # signed, Provenance and the LabOrder queued: together or not at all
    return _order(response, row)


@router.post(f"{ORDER}/cancel", operation_id="cancelOrder", response_model=schemas.Order,
             response_model_exclude_none=True)
async def cancel_order(
    user: Annotated[CurrentUser, Depends(require("orders:cancel"))], order_id: OrderId,
    body: schemas.OrderCancel, request: Request, response: Response, db: DB, orders: Orders,
    check: Check, audit: Audit, outbox: Outbox, if_match: IfMatch = None,
) -> schemas.Order:
    current = await order_service.writable(db, orders, check, user, order_id)
    row = await order_service.cancel(db, orders, outbox, user, current, body.reason, if_match)
    audit(request, [row.patient_id])
    await db.commit()  # revoked, Provenance, status event and any cancel to the lab together
    return _order(response, row)


@router.post(f"{ORDER}/entered-in-error", operation_id="markOrderEnteredInError",
             response_model=schemas.Order, response_model_exclude_none=True)
async def mark_order_entered_in_error(
    user: Annotated[CurrentUser, Depends(require("orders:entered-in-error"))],
    order_id: OrderId, body: schemas.OrderEnteredInError, request: Request, response: Response,
    db: DB, orders: Orders, check: Check, audit: Audit, if_match: IfMatch = None,
) -> schemas.Order:
    current = await order_service.writable(db, orders, check, user, order_id)
    row = await order_service.enter_in_error(db, orders, user, current, body.reason, if_match)
    audit(request, [row.patient_id])
    await db.commit()
    return _order(response, row)


# -------------------------------------------------------------------------------- referrals
def referral_repository() -> ReferralRepository:
    return SqlReferralRepository()


Referrals = Annotated[ReferralRepository, Depends(referral_repository)]


def _referral(response: Response, row: ReferralRow) -> schemas.Referral:
    response.headers["ETag"] = order_service.etag(row.version)
    return referral_service.to_referral(row)


@router.get("/referrals", operation_id="listReferrals", response_model=schemas.ReferralList,
            response_model_exclude_none=True)
async def list_referrals(
    user: Annotated[CurrentUser, Depends(require("orders:read"))], request: Request, db: DB,
    referrals: Referrals, check: Check, audit: Audit,
    patient_id: Annotated[UUID | None, Query(alias="patientId")] = None,
    referral_status: Annotated[schemas.ReferralStatus | None, Query(alias="status")] = None,
    limit: Limit = 25, cursor: Cursor = None,
) -> schemas.ReferralList:
    found = await referral_service.list_referrals(db, referrals, check, user,
                                                  patient_id=patient_id, status=referral_status,
                                                  limit=limit, cursor=cursor)
    # x-audit patient "result": the patient asked for, else each patient listed
    audit(request, [patient_id] if patient_id is not None
          else [i.patient_id for i in found.items])
    return found


@router.post("/referrals", operation_id="createReferral", status_code=status.HTTP_201_CREATED,
             response_model=schemas.Referral, response_model_exclude_none=True)
async def create_referral(
    user: Annotated[CurrentUser, Depends(require("orders:sign-and-send"))],
    body: schemas.ReferralCreate, request: Request, response: Response, db: DB,
    referrals: Referrals, orders: Orders, check: Check, audit: Audit,
) -> schemas.Referral:
    if body.ai_chart_answer_id is not None:  # D127: before anything is written
        await ai_answer.confirm(db, user, body.ai_chart_answer_id, body.patient_id)
    row = await referral_service.create_referral(db, referrals, orders, check, user, body)
    audit(request, [body.patient_id])  # x-audit patient "body:/patientId"
    if body.ai_chart_answer_id is not None:
        await ai_answer.keep(db, row.id, body.ai_chart_answer_id)
        core_audit.audit_detail(request, action="create", reason=ai_answer.AUDIT_REASON)
    await db.commit()  # signed with its Provenance: together or not at all
    response.headers["Location"] = f"{API}/referrals/{row.id}"
    return _referral(response, row)


@router.post("/referrals/{referralId}/status", operation_id="updateReferralStatus",
             response_model=schemas.Referral, response_model_exclude_none=True)
async def update_referral_status(
    user: Annotated[CurrentUser, Depends(require("orders:sign-and-send"))],
    referral_id: Annotated[UUID, Path(alias="referralId")],
    body: schemas.ReferralStatusUpdate, request: Request, response: Response, db: DB,
    referrals: Referrals, orders: Orders, check: Check, audit: Audit,
    if_match: IfMatch = None,
) -> schemas.Referral:
    current = await referral_service.readable(db, referrals, check, user, referral_id)
    row = await referral_service.move(db, referrals, orders, user, current, body, if_match)
    audit(request, [row.patient_id])  # x-audit patient "result"
    await db.commit()  # the status, its event and Provenance together
    return _referral(response, row)
