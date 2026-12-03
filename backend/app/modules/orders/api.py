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
providers, and referrals.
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

from . import (
    order_service,
    partner_bridge,  # noqa: F401  (registers the lab builder and send hooks with core)
    schemas,
    service,
)
from .order_repository import OrderRepository, OrderRow, SqlOrderRepository
from .partner import Partner, partner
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


def chart_check() -> service.ChartCheck:
    """Core's restricted-chart check (D37; 404 unknown patient, 403 break-glass-required)."""
    return core_access.ensure_chart_access


def audit_hook() -> AuditPatients:
    """Core's audit hook naming the patients (x-audit patient "result" or "body:/patientId")."""
    return core_audit.audit_patients


DB = Annotated[AsyncSession, Depends(tenant_db)]
Repo = Annotated[ResultsRepository, Depends(repository)]
Orders = Annotated[OrderRepository, Depends(order_repository)]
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
    row = await order_service.create_order(db, orders, check, user, body)
    audit(request, [body.patient_id])  # x-audit patient "body:/patientId"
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
    current = await order_service.readable(db, orders, check, user, order_id)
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
    current = await order_service.readable(db, orders, check, user, order_id)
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
    current = await order_service.readable(db, orders, check, user, order_id)
    row = await order_service.enter_in_error(db, orders, user, current, body.reason, if_match)
    audit(request, [row.patient_id])
    await db.commit()
    return _order(response, row)
