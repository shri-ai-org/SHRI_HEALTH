"""Imaging API (D132; contracts/openapi/modules/imaging.yaml, inventory #346-353). Each route's
operation_id is the contract's operationId; the permission (`require`) is the first dependency.

**Not mounted yet.** Core mounts `app/modules/<name>/api.py` by folder (core/routing.py); this file
is `routes.py` until its three dependencies are on main: core's `imaging-studies:read|import|
entered-in-error` permissions and the two problem codes (Thulasi), the `ImagingStudy` table and
its write helpers (Anand), and the Orthanc container with ORTHANC_URL (Thulasi). Then it becomes
`api.py` in one rename, and core's startup check (`route_problems`) holds every route to its
contract operation. `require()` refuses an unknown permission at import, which is why it can't be
imported in the app before core knows the permissions; the tests add them for themselves.

The DICOMweb routes answer DICOM JSON or `multipart/related` from the image store, rewritten so no
store address leaves the API (orthanc.py). **They log nothing about the request:** the path below
`/dicomweb/` holds UIDs (D13); uvicorn's and nginx's access logs must leave it out (asked of
Thulasi on #85). The pieces from other owners are FastAPI dependencies, so the tests replace them.
"""

from __future__ import annotations

from functools import cache
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import access as core_access
from app.core.deps import CurrentUser, require, tenant_db
from app.core.errors import NotFound, ServiceUnavailable
from app.core.long_running import accepted

from . import orthanc, schemas, service
from .config import orthanc_settings
from .repository import (
    ChartReader,
    FileServiceSource,
    FileSource,
    ImagingRepository,
    PatientsChartReader,
    SqlImagingRepository,
    ViewingCache,
)

router = APIRouter(tags=["imaging"])

STUDIES = "/patients/{patientId}/imaging-studies"
IMPORTS = "/patients/{patientId}/imaging-study-imports"
STUDY = "/imaging-studies/{imagingStudyId}"
DICOMWEB = STUDY + "/dicomweb/studies"
SERIES = DICOMWEB + "/{studyInstanceUid}/series"
METADATA = SERIES + "/{seriesInstanceUid}/metadata"
FRAMES = SERIES + "/{seriesInstanceUid}/instances/{sopInstanceUid}/frames/{frameList}"
UID = r"^[0-9.]{1,64}$"
FRAME_LIST = r"^[1-9][0-9]{0,5}(,[1-9][0-9]{0,5}){0,99}$"
DICOM_JSON = "application/dicom+json"


def repository() -> ImagingRepository:
    return SqlImagingRepository()


def chart_check() -> service.ChartCheck:
    """Core's restricted-chart check (D37; 404 unknown patient, 403 break-glass-required)."""
    return core_access.ensure_chart_access


@cache
def _store() -> orthanc.HttpImageStore | None:
    settings = orthanc_settings()
    return orthanc.HttpImageStore(settings) if settings else None


def image_store() -> orthanc.ImageStore:
    """The image store; 503 on a server where it isn't configured (fails closed)."""
    store = _store()
    if store is None:
        raise ServiceUnavailable("The image store isn't configured on this server")
    return store


_VIEWINGS = ViewingCache()


def viewings() -> ViewingCache:
    return _VIEWINGS


def file_source(request: Request) -> FileSource:
    return FileServiceSource(request)


def chart_reader() -> ChartReader:
    return PatientsChartReader()


def auditor() -> service.Auditor:
    """Core's audit additions (audit_patients, audit_detail)."""
    return service.Auditor()


DB = Annotated[AsyncSession, Depends(tenant_db)]
Repo = Annotated[ImagingRepository, Depends(repository)]
Check = Annotated[service.ChartCheck, Depends(chart_check)]
Store = Annotated[orthanc.ImageStore, Depends(image_store)]
Viewings = Annotated[ViewingCache, Depends(viewings)]
Audit = Annotated[service.Auditor, Depends(auditor)]
PatientId = Annotated[UUID, Path(alias="patientId")]
StudyId = Annotated[UUID, Path(alias="imagingStudyId")]
StudyUid = Annotated[str, Path(alias="studyInstanceUid", max_length=64, pattern=UID)]
SeriesUid = Annotated[str, Path(alias="seriesInstanceUid", max_length=64, pattern=UID)]
SopUid = Annotated[str, Path(alias="sopInstanceUid", max_length=64, pattern=UID)]
FrameList = Annotated[str, Path(alias="frameList", max_length=700, pattern=FRAME_LIST)]
Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[str | None, Query(max_length=512, pattern=r"^[A-Za-z0-9_-]+$")]

ReadUser = Annotated[CurrentUser, Depends(require("imaging-studies:read"))]


@router.get(STUDIES, operation_id="listPatientImagingStudies",
            response_model=schemas.ImagingStudyList, response_model_exclude_none=True)
async def list_patient_imaging_studies(
    user: ReadUser, patient_id: PatientId, db: DB, repo: Repo, check: Check,
    report_id: Annotated[UUID | None, Query(alias="reportId")] = None,
    include_entered_in_error: Annotated[bool, Query(alias="includeEnteredInError")] = False,
    limit: Limit = 25, cursor: Cursor = None,
) -> schemas.ImagingStudyList:
    return await service.list_studies(db, repo, check, user, patient_id, report_id=report_id,
                                      include_entered_in_error=include_entered_in_error,
                                      limit=limit, cursor=cursor)


@router.post(IMPORTS, operation_id="createImagingStudyImport", status_code=202,
             response_class=JSONResponse)
async def create_imaging_study_import(
    user: Annotated[CurrentUser, Depends(require("imaging-studies:import"))],
    patient_id: PatientId, body: schemas.ImagingStudyImportRequest, request: Request, db: DB,
    repo: Repo, check: Check, store: Store,
    files: Annotated[FileSource, Depends(file_source)],
    charts: Annotated[ChartReader, Depends(chart_reader)], audit_: Audit,
) -> JSONResponse:
    """Idempotency-Key is optional (x-idempotency: supported): core claims and replays it."""
    context = service.ImportContext(request=request, db=db, repo=repo, files=files,
                                    charts=charts, store=store, check=check, user=user,
                                    auditor=audit_)
    return accepted(await service.start_import(context, patient_id, body))


@router.get(STUDY, operation_id="getImagingStudy", response_model=schemas.ImagingStudy,
            response_model_exclude_none=True)
async def get_imaging_study(
    user: ReadUser, study_id: StudyId, request: Request, response: Response, db: DB,
    repo: Repo, check: Check, audit_: Audit,
) -> schemas.ImagingStudy:
    """The audited open: core writes the `phi-read` row naming the patient, and that row is the
    viewing the DICOMweb routes look for."""
    row = await service.visible_study(db, repo, check, user, study_id)
    audit_.patients(request, [row.patient_id])
    response.headers["ETag"] = service.etag(row.version)
    return service.detail(row)


@router.post(STUDY + "/entered-in-error", operation_id="markImagingStudyEnteredInError",
             response_model=schemas.ImagingStudy, response_model_exclude_none=True)
async def mark_imaging_study_entered_in_error(
    user: Annotated[CurrentUser, Depends(require("imaging-studies:entered-in-error"))],
    study_id: StudyId, body: schemas.ImagingStudyEnteredInErrorRequest, request: Request,
    response: Response, db: DB, repo: Repo, check: Check, cache_: Viewings, audit_: Audit,
) -> schemas.ImagingStudy:
    row = await service.mark_entered_in_error(request, db, repo, check, cache_, audit_, user,
                                              study_id, body.reason)
    response.headers["ETag"] = service.etag(row.version)
    return service.detail(row)


def _dicom_json(body: bytes) -> Response:
    return Response(content=body, media_type=DICOM_JSON)


@router.get(DICOMWEB, operation_id="searchDicomwebStudies", response_class=Response)
async def search_dicomweb_studies(
    user: ReadUser, study_id: StudyId, db: DB, repo: Repo, check: Check, store: Store,
    cache_: Viewings,
) -> Response:
    """QIDO-RS, study level: always this one study. Query parameters are ignored."""
    row = await service.proxied_study(db, repo, check, cache_, user, study_id)
    found = [d for d in await store.study(row.store_study_uid)
             if (d.get("0020000D") or {}).get("Value") == [row.store_study_uid]]
    if len(found) != 1:
        raise NotFound()
    rewritten = orthanc.rewrite_metadata(found, row.store_study_uid,
                                         service.dicomweb_root(row.id))
    return _dicom_json(orthanc.assert_no_store_address(rewritten, store.host))


@router.get(SERIES, operation_id="searchDicomwebSeries", response_class=Response)
async def search_dicomweb_series(
    user: ReadUser, study_id: StudyId, study_uid: StudyUid, db: DB, repo: Repo, check: Check,
    store: Store, cache_: Viewings,
) -> Response:
    """QIDO-RS, series level. Query parameters are ignored."""
    row = await service.proxied_study(db, repo, check, cache_, user, study_id, study_uid)
    rewritten = orthanc.rewrite_metadata(await store.series(row.store_study_uid),
                                         row.store_study_uid, service.dicomweb_root(row.id))
    return _dicom_json(orthanc.assert_no_store_address(rewritten, store.host))


@router.get(METADATA, operation_id="retrieveDicomwebSeriesMetadata", response_class=Response)
async def retrieve_dicomweb_series_metadata(
    user: ReadUser, study_id: StudyId, study_uid: StudyUid, series_uid: SeriesUid, db: DB,
    repo: Repo, check: Check, store: Store, cache_: Viewings,
) -> Response:
    """WADO-RS metadata, with frame BulkDataURIs pointing at this proxy and no other."""
    row = await service.proxied_study(db, repo, check, cache_, user, study_id, study_uid)
    rewritten = orthanc.rewrite_metadata(
        await store.series_metadata(row.store_study_uid, series_uid), row.store_study_uid,
        service.dicomweb_root(row.id))
    return _dicom_json(orthanc.assert_no_store_address(rewritten, store.host))


@router.get(FRAMES, operation_id="retrieveDicomwebFrames", response_class=StreamingResponse)
async def retrieve_dicomweb_frames(
    user: ReadUser, study_id: StudyId, study_uid: StudyUid, series_uid: SeriesUid,
    sop_uid: SopUid, frame_list: FrameList, db: DB, repo: Repo, check: Check, store: Store,
    cache_: Viewings, accept: Annotated[str | None, Header(max_length=500)] = None,
) -> StreamingResponse:
    """WADO-RS frames, streamed from the store with its own multipart Content-Type."""
    row = await service.proxied_study(db, repo, check, cache_, user, study_id, study_uid)
    wanted = orthanc.frames_accept(accept)
    frames = await store.frames(row.store_study_uid, series_uid, sop_uid, frame_list, wanted)
    return StreamingResponse(frames.body, media_type=frames.content_type,
                             headers={"Cache-Control": "no-store"})
