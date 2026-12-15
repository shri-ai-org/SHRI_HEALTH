"""The stroke CT analysis routes (#635 W7; contracts/openapi/modules/ai.yaml). Each route's
operation_id is the contract's operationId; the permission (`require`) is the first dependency,
then the per-role switch `imaging-analysis` (D125).

**Not mounted yet.** This file is imported only once core knows `imaging-analyses:read|create` and
the `imaging-analysis` switch (Thulasi, #654), the analysis table exists (Anand) and the imaging
module is mounted (#630); `require()` refuses an unknown permission at import. The tests add them
for themselves. ``parts`` is the one dependency they replace."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit as core_audit
from app.core.deps import CurrentUser, require, tenant_db
from app.core.errors import ServiceUnavailable
from app.core.long_running import accepted
from app.core.role_features import require_feature

from . import imaging_analyses as service
from .imaging_schemas import (
    ImagingAnalysis,
    ImagingAnalysisCreate,
    ImagingAnalysisList,
    as_contract,
)

router = APIRouter(tags=["ai"])

ANALYSES = "/ai/imaging-analyses"
ANALYSIS = ANALYSES + "/{imagingAnalysisId}"
SWITCH = "imaging-analysis"


def parts() -> service.Parts:
    """Until the analysis table exists there is nothing to run on."""
    raise ServiceUnavailable("Stroke CT analysis is not available on this server")


def audit_patients() -> Callable[[Request, Iterable[UUID]], None]:
    return core_audit.audit_patients


DB = Annotated[AsyncSession, Depends(tenant_db)]
PartsDep = Annotated[service.Parts, Depends(parts)]
Audit = Annotated[Callable[[Request, Iterable[UUID]], None], Depends(audit_patients)]
Switch = Annotated[CurrentUser, Depends(require_feature(SWITCH))]
Reader = Annotated[CurrentUser, Depends(require("imaging-analyses:read"))]
Runner = Annotated[CurrentUser, Depends(require("imaging-analyses:create"))]
AnalysisId = Annotated[UUID, Path(alias="imagingAnalysisId")]


def _named(request: Request, audit: Callable[[Request, Iterable[UUID]], None]
           ) -> Callable[[UUID], None]:
    """x-audit patient "result": named before the commit, for writes and reads alike."""
    return lambda patient_id: audit(request, [patient_id])


def _answer(response: Response, analysis: service.Analysis) -> ImagingAnalysis:
    response.headers["ETag"] = f'"{analysis.version}"'
    return as_contract(analysis)


@router.post(ANALYSES, operation_id="createImagingAnalysis", status_code=202,
             responses={202: {"description": "The operation (core's Operation)."}})
async def create_imaging_analysis(
    user: Runner, _switch: Switch, body: ImagingAnalysisCreate, request: Request, db: DB,
    p: PartsDep, audit: Audit,
) -> JSONResponse:
    return accepted(await service.create(db, p, user, body.imaging_study_id, body.kind,
                                         _named(request, audit)))


@router.get(ANALYSES, operation_id="listImagingAnalyses", response_model=ImagingAnalysisList,
            response_model_exclude_none=True)
async def list_imaging_analyses(
    user: Reader, _switch: Switch, request: Request, db: DB, p: PartsDep, audit: Audit,
    study_id: Annotated[UUID, Query(alias="imagingStudyId")],
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    cursor: Annotated[str | None, Query(max_length=512, pattern=r"^[A-Za-z0-9_-]+$")] = None,
) -> ImagingAnalysisList:
    found, next_cursor = await service.list_for_study(
        db, p, user, study_id, limit=limit, cursor=cursor, name_patient=_named(request, audit))
    return ImagingAnalysisList(items=[as_contract(a) for a in found], next_cursor=next_cursor)


@router.get(ANALYSIS, operation_id="getImagingAnalysis", response_model=ImagingAnalysis,
            response_model_exclude_none=True)
async def get_imaging_analysis(
    user: Reader, _switch: Switch, analysis_id: AnalysisId, request: Request,
    response: Response, db: DB, p: PartsDep, audit: Audit,
) -> ImagingAnalysis:
    found = await service.get(db, p, user, analysis_id, _named(request, audit))
    return _answer(response, found)


@router.post(ANALYSIS + "/acknowledge", operation_id="acknowledgeImagingAnalysis",
             response_model=ImagingAnalysis, response_model_exclude_none=True)
async def acknowledge_imaging_analysis(
    user: Runner, _switch: Switch, analysis_id: AnalysisId, request: Request,
    response: Response, db: DB, p: PartsDep, audit: Audit,
) -> ImagingAnalysis:
    done = await service.acknowledge(db, p, user, analysis_id, _named(request, audit))
    return _answer(response, done)
