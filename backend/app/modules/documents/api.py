"""The Media tab and scan cover sheets (contracts/openapi/modules/documents.yaml, x-owner anand;
#635 W11). Each route's operation_id is the contract's operationId and the permission
(`require`) its first dependency; the rules are in service.py, the data in
``app.db.cover_sheets``. core's tenant_db claims the optional Idempotency-Key of the two
writes. ``/cover-sheets/lookup`` is declared before ``/cover-sheets/{coverSheetId}/file``.
"""
from __future__ import annotations

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import access as core_access
from app.core.deps import CurrentUser, require, tenant_db

from ..files.crypto import FileCrypto, file_crypto
from ..files.storage import FileStore, file_store
from . import schemas, service

router = APIRouter(tags=["documents"])


def chart_check() -> service.ChartCheck:
    """Core's chart check (404 unknown patient, 403 break-glass-required, audited)."""
    return core_access.ensure_chart_access


def chart_view() -> service.ChartCheck:
    """Core's chart access, read without refusing or auditing (the lookup's 404)."""
    return core_access.chart_access


DB = Annotated[AsyncSession, Depends(tenant_db)]
Check = Annotated[service.ChartCheck, Depends(chart_check)]
PatientId = Annotated[UUID, Path(alias="patientId")]
Creator = Annotated[CurrentUser, Depends(require("documents:create"))]


@router.get("/patients/{patientId}/documents", operation_id="listPatientDocuments",
            response_model=schemas.DocumentList, response_model_exclude_none=True)
async def list_patient_documents(
    user: Annotated[CurrentUser, Depends(require("documents:read"))], patient_id: PatientId,
    db: DB, check: Check,
    category: Annotated[list[schemas.DocumentCategory] | None,
                        Query(max_length=12)] = None,
    encounter_id: Annotated[UUID | None, Query(alias="encounterId")] = None,
    date_from: Annotated[date | None, Query(alias="dateFrom")] = None,
    date_to: Annotated[date | None, Query(alias="dateTo")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=512, pattern=r"^[A-Za-z0-9_-]+$")] = None,
) -> schemas.DocumentList:
    return await service.list_documents(
        db, check, user, patient_id, categories=list(category) if category else None,
        encounter_id=encounter_id, date_from=date_from, date_to=date_to, limit=limit,
        cursor=cursor)


@router.post("/patients/{patientId}/cover-sheets", operation_id="createCoverSheet",
             status_code=201, response_model=schemas.CoverSheet,
             response_model_exclude_none=True)
async def create_cover_sheet(
    user: Creator, patient_id: PatientId, body: schemas.CoverSheetCreate, response: Response,
    db: DB, check: Check, store: Annotated[FileStore, Depends(file_store)],
    crypto: Annotated[FileCrypto, Depends(file_crypto)],
) -> schemas.CoverSheet:
    row = await service.create_cover_sheet(db, store, crypto, check, user, patient_id, body)
    response.headers["ETag"] = service.etag(row.version)
    return await service.sheet_out(db, row)


@router.post("/cover-sheets/lookup", operation_id="lookUpCoverSheet",
             response_model=schemas.CoverSheet, response_model_exclude_none=True)
async def look_up_cover_sheet(
    user: Creator, body: schemas.CoverSheetLookup, request: Request, response: Response,
    db: DB, chart: Annotated[service.ChartCheck, Depends(chart_view)],
) -> schemas.CoverSheet:
    row = await service.look_up_cover_sheet(request, db, chart, user, body.code)
    response.headers["ETag"] = service.etag(row.version)
    return await service.sheet_out(db, row)


@router.post("/cover-sheets/{coverSheetId}/file", operation_id="fileCoverSheetScan",
             status_code=201, response_model=schemas.Document, response_model_exclude_none=True)
async def file_cover_sheet_scan(
    user: Creator, sheet_id: Annotated[UUID, Path(alias="coverSheetId")],
    body: schemas.CoverSheetFiling, request: Request, response: Response, db: DB,
    check: Check,
) -> schemas.Document:
    filed = await service.file_cover_sheet_scan(request, db, check, user, sheet_id, body)
    response.headers["ETag"] = service.etag(filed.version)
    return service.document(filed)
