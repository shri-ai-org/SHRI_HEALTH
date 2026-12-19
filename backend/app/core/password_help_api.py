"""The routes of demo-only password help (D123; x-owner thulasi). The rules are in
password_help.py. Registered only when PASSWORD_HELP is on, which Settings allows only with
SHRI_DEMO=true outside production; otherwise every path is a plain 404.

The two request forms audit themselves (operations.SELF_AUDITED: an `anonymous` security row
with no login, written with the request) and handle their own Idempotency-Key
(operations.IDEMPOTENT_IN_ROUTE), since the caller has no session. The administrator's three
operations use require() and tenant_db like any staff route: core audits them and keeps their
Idempotency-Key.
"""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import password_help as help_
from app.core.admin_api import _decode, _page
from app.core.config import Settings
from app.core.deps import CurrentUser, require, tenant_db
from app.core.idempotency import REPLAYED_HEADER
from app.core.password_help_store import DeclineReason, Realm, Status
from app.core.routing import API_PREFIX

router = APIRouter()

DB = Annotated[AsyncSession, Depends(tenant_db)]
Reader = Annotated[CurrentUser, Depends(require("password-resets:read"))]
Approver = Annotated[CurrentUser, Depends(require("password-resets:approve"))]
RequestId = Annotated[UUID, Path(alias="resetRequestId")]


class PasswordHelpRequest(BaseModel):
    """Both forms' body: the login, an identifier only. Never logged."""

    model_config = ConfigDict(extra="forbid")

    login: str = Field(min_length=1, max_length=254)


class PasswordHelpStatusQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status_token: str = Field(alias="statusToken", min_length=1, max_length=128)


class PasswordResetDecline(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason_code: DeclineReason = Field(alias="reasonCode")


async def _request(request: Request, realm: Realm, body: PasswordHelpRequest) -> JSONResponse:
    answer = await help_.request_help(request, realm, body.login)
    headers = ({REPLAYED_HEADER: "true"}
               if getattr(request.state, "password_help_replayed", False) else None)
    return JSONResponse(answer, headers=headers)


@router.post("/auth/password-help", operation_id="requestPasswordHelp", tags=["platform"])
async def request_password_help(request: Request, body: PasswordHelpRequest) -> JSONResponse:
    return await _request(request, "staff", body)


@router.post("/auth/password-help/status", operation_id="getPasswordHelpStatus",
             tags=["platform"])
async def get_password_help_status(request: Request,
                                   body: PasswordHelpStatusQuery) -> dict[str, Any]:
    return await help_.read_status(request, "staff", body.status_token)


@router.post("/portal/password-help", operation_id="requestPortalPasswordHelp", tags=["portal"])
async def request_portal_password_help(request: Request,
                                       body: PasswordHelpRequest) -> JSONResponse:
    return await _request(request, "patient", body)


@router.post("/portal/password-help/status", operation_id="getPortalPasswordHelpStatus",
             tags=["portal"])
async def get_portal_password_help_status(request: Request,
                                          body: PasswordHelpStatusQuery) -> dict[str, Any]:
    return await help_.read_status(request, "patient", body.status_token)


@router.get("/password-reset-requests", operation_id="listPasswordResetRequests",
            tags=["platform"])
async def list_password_reset_requests(
        request: Request, user: Reader, db: DB, status: Status | None = None,
        limit: Annotated[int, Query(ge=1, le=100)] = 25,
        cursor: Annotated[str | None, Query(max_length=512,
                                            pattern=r"^[A-Za-z0-9_-]+$")] = None,
) -> dict[str, Any]:
    offset = _decode(cursor)
    items = await help_.list_requests(request, db, user.organization_id, status, offset, limit)
    return _page(items, offset, limit)


@router.post("/password-reset-requests/{resetRequestId}/approve",
             operation_id="approvePasswordResetRequest", tags=["platform"])
async def approve_password_reset_request(request: Request, user: Approver, db: DB,
                                         request_id: RequestId) -> dict[str, Any]:
    return await help_.decide(request, db, user.organization_id, user.id, request_id,
                              "approved")


@router.post("/password-reset-requests/{resetRequestId}/decline",
             operation_id="declinePasswordResetRequest", tags=["platform"])
async def decline_password_reset_request(request: Request, user: Approver, db: DB,
                                         request_id: RequestId,
                                         body: PasswordResetDecline) -> dict[str, Any]:
    return await help_.decide(request, db, user.organization_id, user.id, request_id,
                              "declined", body.reason_code)


def register(app: FastAPI, settings: Settings) -> None:
    """Only on a demo server with PASSWORD_HELP on (Settings refuses it anywhere else)."""
    if settings.password_help:
        help_.register_state(app, settings)
        app.include_router(router, prefix=API_PREFIX)


