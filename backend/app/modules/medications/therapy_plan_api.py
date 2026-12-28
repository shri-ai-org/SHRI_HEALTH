"""Therapy plans (#635 W10, D142): the nine routes of contract #827, thin. The rules are in
therapy_plan_service.py and therapy_plan_rules.py; permissions are core's (`therapy-plans:*`,
#828). Idempotency-Key is core's middleware; If-Match is checked by the service."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser, require

from . import service
from . import therapy_plan_rules as rules
from . import therapy_plan_schemas as ts
from . import therapy_plan_service as plans
from .api import DB, API, Audit, Check, Cursor, IfMatch, Limit, PatientId
from .therapy_plan_repository import PlanRow, SqlTherapyPlanStore, TherapyPlanStore

router = APIRouter(tags=["medications"])
PLAN = "/therapy-plans/{therapyPlanId}"


def therapy_plan_store() -> TherapyPlanStore:
    return SqlTherapyPlanStore()


async def _labelled_closed(db: AsyncSession, user: CurrentUser, patient_id: UUID,
                           label: str) -> bool:
    """Fails closed until core's ``sees_labelled_records`` (#793) is on main: every labelled
    plan stays hidden."""
    return False


def label_check() -> plans.LabelCheck:
    """FastAPI dependency: who sees a labelled plan (D141, D142)."""
    return _labelled_closed


Store = Annotated[TherapyPlanStore, Depends(therapy_plan_store)]
Labels = Annotated[plans.LabelCheck, Depends(label_check)]
PlanId = Annotated[UUID, Path(alias="therapyPlanId")]
StatusQuery = Annotated[ts.TherapyPlanStatus | None, Query(alias="status")]


def _plan(response: Response, row: PlanRow) -> ts.TherapyPlan:
    response.headers["ETag"] = service.etag(row.version)
    return plans.to_plan(row)


@router.get("/patients/{patientId}/therapy-plans", operation_id="listTherapyPlans",
            response_model=ts.TherapyPlanList, response_model_exclude_none=True)
async def list_therapy_plans(
    user: Annotated[CurrentUser, Depends(require("therapy-plans:read"))],
    patient_id: PatientId, db: DB, store: Store, check: Check, labels: Labels,
    limit: Limit = 50, cursor: Cursor = None, plan_status: StatusQuery = None,
) -> ts.TherapyPlanList:
    return await plans.list_plans(db, store, check, labels, user, patient_id,
                                  status=plan_status, limit=limit, cursor=cursor)


@router.post("/patients/{patientId}/therapy-plans", operation_id="createTherapyPlan",
             status_code=status.HTTP_201_CREATED, response_model=ts.TherapyPlan,
             response_model_exclude_none=True)
async def create_therapy_plan(
    user: Annotated[CurrentUser, Depends(require("therapy-plans:create"))],
    patient_id: PatientId, body: ts.TherapyPlanCreate, response: Response, db: DB,
    store: Store, check: Check,
) -> ts.TherapyPlan:
    row = await plans.create(db, store, check, user, patient_id, body)
    await db.commit()
    response.headers["Location"] = f"{API}/therapy-plans/{row.id}"
    return _plan(response, row)


@router.get(PLAN, operation_id="getTherapyPlan", response_model=ts.TherapyPlan,
            response_model_exclude_none=True)
async def get_therapy_plan(
    user: Annotated[CurrentUser, Depends(require("therapy-plans:read"))],
    plan_id: PlanId, request: Request, response: Response, db: DB, store: Store,
    check: Check, labels: Labels, audit: Audit,
) -> ts.TherapyPlan:
    row = await plans.readable(db, store, check, labels, user, plan_id)
    audit(request, [row.patient_id])  # x-audit patient "result"
    return _plan(response, row)


@router.patch(PLAN, operation_id="updateTherapyPlan", response_model=ts.TherapyPlan,
              response_model_exclude_none=True)
async def update_therapy_plan(
    user: Annotated[CurrentUser, Depends(require("therapy-plans:update"))],
    plan_id: PlanId, body: ts.TherapyPlanPatch, request: Request, response: Response,
    db: DB, store: Store, check: Check, labels: Labels, audit: Audit,
    if_match: IfMatch = None,
) -> ts.TherapyPlan:
    if not body.model_fields_set:
        raise service.invalid("", "required")  # minProperties: 1
    current = await plans.writable(db, store, check, labels, user, plan_id)
    row = await plans.update(db, store, current, body, if_match)
    audit(request, [row.patient_id])
    await db.commit()
    return _plan(response, row)


async def _move(action: str, user: CurrentUser, plan_id: UUID, reason: str | None,
                request: Request, response: Response, db: AsyncSession,
                store: TherapyPlanStore, check: service.ChartCheck, labels: plans.LabelCheck,
                audit: Audit, if_match: str | None) -> ts.TherapyPlan:
    current = await plans.writable(db, store, check, labels, user, plan_id)
    row = await plans.change_status(db, store, current, action, reason, if_match)
    audit(request, [row.patient_id])
    await db.commit()
    return _plan(response, row)


@router.post(f"{PLAN}/activate", operation_id="activateTherapyPlan",
             response_model=ts.TherapyPlan, response_model_exclude_none=True)
async def activate_therapy_plan(
    user: Annotated[CurrentUser, Depends(require("therapy-plans:change-status"))],
    plan_id: PlanId, request: Request, response: Response, db: DB, store: Store,
    check: Check, labels: Labels, audit: Audit, body: ts.TherapyPlanStatusChange | None = None,
    if_match: IfMatch = None,
) -> ts.TherapyPlan:
    return await _move(rules.ACTIVATE, user, plan_id, body.reason if body else None, request,
                       response, db, store, check, labels, audit, if_match)


@router.post(f"{PLAN}/hold", operation_id="holdTherapyPlan", response_model=ts.TherapyPlan,
             response_model_exclude_none=True)
async def hold_therapy_plan(
    user: Annotated[CurrentUser, Depends(require("therapy-plans:change-status"))],
    plan_id: PlanId, request: Request, response: Response, db: DB, store: Store,
    check: Check, labels: Labels, audit: Audit, body: ts.TherapyPlanStatusChange | None = None,
    if_match: IfMatch = None,
) -> ts.TherapyPlan:
    return await _move(rules.HOLD, user, plan_id, body.reason if body else None, request,
                       response, db, store, check, labels, audit, if_match)


@router.post(f"{PLAN}/complete", operation_id="completeTherapyPlan",
             response_model=ts.TherapyPlan, response_model_exclude_none=True)
async def complete_therapy_plan(
    user: Annotated[CurrentUser, Depends(require("therapy-plans:change-status"))],
    plan_id: PlanId, request: Request, response: Response, db: DB, store: Store,
    check: Check, labels: Labels, audit: Audit, body: ts.TherapyPlanStatusChange | None = None,
    if_match: IfMatch = None,
) -> ts.TherapyPlan:
    return await _move(rules.COMPLETE, user, plan_id, body.reason if body else None, request,
                       response, db, store, check, labels, audit, if_match)


@router.post(f"{PLAN}/revoke", operation_id="revokeTherapyPlan", response_model=ts.TherapyPlan,
             response_model_exclude_none=True)
async def revoke_therapy_plan(
    user: Annotated[CurrentUser, Depends(require("therapy-plans:change-status"))],
    plan_id: PlanId, request: Request, response: Response, db: DB, store: Store,
    check: Check, labels: Labels, audit: Audit, body: ts.TherapyPlanStatusChange | None = None,
    if_match: IfMatch = None,
) -> ts.TherapyPlan:
    return await _move(rules.REVOKE, user, plan_id, body.reason if body else None, request,
                       response, db, store, check, labels, audit, if_match)


@router.post(f"{PLAN}/entered-in-error", operation_id="markTherapyPlanEnteredInError",
             response_model=ts.TherapyPlan, response_model_exclude_none=True)
async def mark_therapy_plan_entered_in_error(
    user: Annotated[CurrentUser, Depends(require("therapy-plans:entered-in-error"))],
    plan_id: PlanId, body: ts.TherapyPlanEnteredInError, request: Request,
    response: Response, db: DB, store: Store, check: Check, labels: Labels, audit: Audit,
    if_match: IfMatch = None,
) -> ts.TherapyPlan:
    return await _move(rules.ENTER_IN_ERROR, user, plan_id, body.reason, request, response,
                       db, store, check, labels, audit, if_match)
