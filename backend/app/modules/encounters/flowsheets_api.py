"""The stroke flowsheet's routes (#635 W8; contracts/openapi/modules/encounters.yaml). Each
route's operation_id is the contract's operationId and the permission (`require`) its first
dependency.

**Waiting for core:** ``flowsheets:verify`` and ``flowsheet-warnings:acknowledge`` aren't in core's
permission catalogue yet, and ``require()`` refuses an unknown name. Those two routes are built
here and mounted as soon as core has the names (``mount_pending_routes``), with no change here.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request, Response, status
from pydantic import AwareDatetime

from app.core.deps import CurrentUser, require
from app.core.permissions import is_known_permission

from . import flowsheets_schemas as fs
from . import flowsheets_service as fservice
from .api import (
    DB,
    ENCOUNTER,
    Audit,
    Check,
    Cursor,
    EncounterId,
    IfMatch,
    Limit,
    Openable,
    PatientId,
    Repo,
    _now,
)
from .flowsheets_repository import FlowsheetRepository, SqlFlowsheetRepository
from .flowsheets_rules import Limits, limits_from_env
from .flowsheets_service import FlowsheetStore
from .flowsheets_store import SqlFlowsheetStore
from .notes_api import _named

router: APIRouter = APIRouter(tags=["encounters"])
ENTRY = "/flowsheet-entries/{entryId}"
VERIFY = "flowsheets:verify"
ACKNOWLEDGE = "flowsheet-warnings:acknowledge"
#: Read once at startup: a wrong setting stops the API rather than silence the warnings.
LIMITS = limits_from_env()


def flowsheet_repository() -> FlowsheetRepository:
    return SqlFlowsheetRepository()


def flowsheet_store() -> FlowsheetStore:
    return SqlFlowsheetStore()


def flowsheet_limits() -> Limits:
    return LIMITS


FRepo = Annotated[FlowsheetRepository, Depends(flowsheet_repository)]
FStore = Annotated[FlowsheetStore, Depends(flowsheet_store)]
Points = Annotated[Limits, Depends(flowsheet_limits)]
EntryId = Annotated[UUID, Path(alias="entryId")]


# ------------------------------------------------------------------------------------- entries
@router.get("/patients/{patientId}/flowsheet-entries", operation_id="listFlowsheetEntries",
            response_model=fs.FlowsheetEntryList, response_model_exclude_none=True)
async def list_flowsheet_entries(
    user: Annotated[CurrentUser, Depends(require("vitals:read"))],
    patient_id: PatientId, db: DB, frepo: FRepo, check: Check, flowsheet: fs.FlowsheetKind,
    encounter_id: Annotated[UUID | None, Query(alias="encounterId")] = None,
    since: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    include_entered_in_error: Annotated[bool, Query(alias="includeEnteredInError")] = False,
    limit: Limit = 25, cursor: Cursor = None,
) -> fs.FlowsheetEntryList:
    """Core audits the read against the path's patientId (x-audit)."""
    items, next_cursor = await fservice.list_entries(
        db, frepo, check, user, patient_id, kind=flowsheet, encounter_id=encounter_id,
        since=since, include_entered_in_error=include_entered_in_error, limit=limit,
        cursor=cursor)
    return fs.FlowsheetEntryList(items=items, next_cursor=next_cursor)


@router.post(ENCOUNTER + "/flowsheet-entries", operation_id="recordFlowsheetEntry",
             status_code=status.HTTP_201_CREATED, response_model=fs.FlowsheetEntry,
             response_model_exclude_none=True)
async def record_flowsheet_entry(
    user: Annotated[CurrentUser, Depends(require("vitals:create"))],
    encounter_id: EncounterId, body: fs.FlowsheetEntryCreate, request: Request,
    response: Response, db: DB, repo: Repo, frepo: FRepo, store: FStore, check: Check,
    limits: Points, audit: Audit,
) -> fs.FlowsheetEntry:
    """Idempotency-Key is required (x-idempotency): core claims and replays it."""
    return _new(response, await fservice.record(db, repo, frepo, store, check, user, encounter_id,
                                                body, _now(), limits, _named(request, audit)))


@router.post(ENTRY + "/correct", operation_id="correctFlowsheetEntry",
             status_code=status.HTTP_201_CREATED, response_model=fs.FlowsheetEntry,
             response_model_exclude_none=True)
async def correct_flowsheet_entry(
    user: Annotated[CurrentUser, Depends(require("vitals:create"))],
    entry_id: EntryId, body: fs.FlowsheetEntryCorrection, request: Request, response: Response,
    db: DB, repo: Repo, frepo: FRepo, store: FStore, check: Check, limits: Points, audit: Audit,
    if_match: IfMatch = None,
) -> fs.FlowsheetEntry:
    return _new(response, await fservice.correct(db, repo, frepo, store, check, user, entry_id,
                                                 if_match, body, _now(), limits,
                                                 _named(request, audit)))


def _new(response: Response, entry: fs.FlowsheetEntry) -> fs.FlowsheetEntry:
    response.headers["ETag"] = entry.version
    response.headers["Location"] = f"/api/v1/flowsheet-entries/{entry.id}"
    return entry


@router.post(ENTRY + "/entered-in-error", operation_id="markFlowsheetEntryEnteredInError",
             response_model=fs.FlowsheetEntry, response_model_exclude_none=True)
async def mark_flowsheet_entry_entered_in_error(
    user: Annotated[CurrentUser, Depends(require("vitals:entered-in-error"))],
    entry_id: EntryId, body: fs.FlowsheetEntryEnteredInError, request: Request,
    response: Response, db: DB, repo: Repo, frepo: FRepo, store: FStore, check: Check,
    limits: Points, audit: Audit, if_match: IfMatch = None,
) -> fs.FlowsheetEntry:
    entry = await fservice.mark_entered_in_error(db, repo, frepo, store, check, user, entry_id,
                                                 if_match, body.reason, limits,
                                                 _named(request, audit))
    response.headers["ETag"] = entry.version
    return entry


# -------------------------------------------------------------------------------- neuro checks
@router.get(ENCOUNTER + "/neuro-checks", operation_id="getNeuroChecks",
            response_model=fs.NeuroChecks, response_model_exclude_none=True)
async def get_neuro_checks(
    user: Annotated[CurrentUser, Depends(require("vitals:read"))],
    encounter_id: EncounterId, request: Request, db: DB, repo: Repo, frepo: FRepo, check: Check,
    limits: Points, audit: Audit,
) -> fs.NeuroChecks:
    return await fservice.neuro_checks(db, repo, frepo, check, user, encounter_id, limits,
                                       _named(request, audit))


@router.get("/neuro-checks", operation_id="listNeuroCheckWorklist",
            response_model=fs.NeuroCheckWorklist, response_model_exclude_none=True)
async def list_neuro_check_worklist(
    user: Annotated[CurrentUser, Depends(require("vitals:read"))],
    request: Request, db: DB, frepo: FRepo, openable: Openable, limits: Points, audit: Audit,
    facility_id: Annotated[UUID | None, Query(alias="facilityId")] = None,
    limit: Limit = 100, cursor: Cursor = None,
) -> fs.NeuroCheckWorklist:
    """Every patient listed is audited (x-audit patient: result)."""
    return await fservice.worklist(db, frepo, openable, user, facility_id, limit, cursor, limits,
                                   _now(), lambda ids: audit(request, ids))


@router.post(ENCOUNTER + "/neuro-checks", operation_id="setNeuroChecks",
             response_model=fs.NeuroChecks, response_model_exclude_none=True)
async def set_neuro_checks(
    user: Annotated[CurrentUser, Depends(require("orders:sign-and-send"))],
    encounter_id: EncounterId, body: fs.NeuroChecksSet, request: Request, db: DB, repo: Repo,
    frepo: FRepo, store: FStore, check: Check, limits: Points, audit: Audit,
) -> fs.NeuroChecks:
    return await fservice.set_checks(db, repo, frepo, store, check, user, encounter_id,
                                     body.interval_minutes, limits, _named(request, audit))


@router.post(ENCOUNTER + "/neuro-checks/stop", operation_id="stopNeuroChecks",
             response_model=fs.NeuroChecks, response_model_exclude_none=True)
async def stop_neuro_checks(
    user: Annotated[CurrentUser, Depends(require("orders:sign-and-send"))],
    encounter_id: EncounterId, body: fs.NeuroChecksStop, request: Request, db: DB, repo: Repo,
    frepo: FRepo, store: FStore, check: Check, limits: Points, audit: Audit,
) -> fs.NeuroChecks:
    return await fservice.stop_checks(db, repo, frepo, store, check, user, encounter_id,
                                      body.reason, limits, _named(request, audit))


# ------------------------------------------------------------- routes waiting for core's names
PENDING_PERMISSIONS = {"verifyFlowsheetEntry": VERIFY,
                       "acknowledgeFlowsheetWarning": ACKNOWLEDGE}


def mount_pending_routes(target: APIRouter, exclude: frozenset[str] = frozenset()
                         ) -> frozenset[str]:
    """Adds each route whose permission core knows by now; returns what was mounted."""
    mounted = frozenset(operation for operation, permission in PENDING_PERMISSIONS.items()
                        if operation not in exclude and is_known_permission(permission))
    if "verifyFlowsheetEntry" in mounted:
        @target.post(ENTRY + "/verify", operation_id="verifyFlowsheetEntry",
                     response_model=fs.FlowsheetEntry, response_model_exclude_none=True)
        async def verify_flowsheet_entry(
            user: Annotated[CurrentUser, Depends(require(VERIFY))],
            entry_id: EntryId, request: Request, response: Response, db: DB, repo: Repo,
            frepo: FRepo, store: FStore, check: Check, limits: Points, audit: Audit,
            if_match: IfMatch = None,
        ) -> fs.FlowsheetEntry:
            entry = await fservice.verify(db, repo, frepo, store, check, user, entry_id, if_match,
                                          limits, _named(request, audit))
            response.headers["ETag"] = entry.version
            return entry

    if "acknowledgeFlowsheetWarning" in mounted:
        @target.post("/flowsheet-warnings/{warningId}/acknowledge",
                     operation_id="acknowledgeFlowsheetWarning",
                     response_model=fs.FlowsheetWarning, response_model_exclude_none=True)
        async def acknowledge_flowsheet_warning(
            user: Annotated[CurrentUser, Depends(require(ACKNOWLEDGE))],
            warning_id: Annotated[UUID, Path(alias="warningId")], request: Request, db: DB,
            repo: Repo, frepo: FRepo, store: FStore, check: Check, limits: Points, audit: Audit,
        ) -> fs.FlowsheetWarning:
            return await fservice.acknowledge(db, repo, frepo, store, check, user, warning_id,
                                              limits, _named(request, audit))

    return mounted


#: Mounted at import once core has the names.
MOUNTED_PENDING = mount_pending_routes(router)
