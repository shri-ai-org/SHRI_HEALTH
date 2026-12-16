"""The imaging rules (D132; contracts/openapi/modules/imaging.yaml).

**Seeing a study.** A study is read through its `ImagingStudy` row only, never by a UID alone:
an unknown study, another clinic's (RLS) or one at a facility the user doesn't work at is `404`;
then core's chart check (`403 break-glass-required` for a restricted chart without a grant or
care-team membership, D37). Lists cover the user's facilities only.

**Viewings.** `getImagingStudy` is the audited open (`phi-read`, naming the patient). Its audit
row opens a four-hour viewing for that user and study. The DICOMweb routes are not audited one by
one; each answers only when (1) the study is visible as above, checked on every request, (2) it
is `available`, (3) the UID in the path is the row's store UID, and (4) the user has opened it in
the last four hours (the audit row, repository.viewing_open). Any failure of (2) to (4) is
the same `404` as an unknown study.

**Import** (`createImagingStudyImport`), checked in this order before anything is stored:
chart check; the facility (`facilityId`, one of the user's; optional for a user with one);
the report (one of the patient's imaging reports, at that facility); each file (clean, purpose
`dicom-import`, this user's upload: `422 file-not-ready` naming it); the first file's header
(DICOM with a study UID); the patient match (name, date of birth and patient ID against the
chart: `409 patient-mismatch` naming the fields unless `mismatchReason`); duplicates within the
clinic (`409 duplicate-study`). Then the operation (`imaging.import`) runs in the request, as
core has no job runner for a module (as the file scan does): every file is read and must be of
the same study and patient as the first; each study, series and instance UID gets a fresh one of
the same length (one mapping for the whole import, so references hold, dicom.reidentify); the
files go to the image store (STOW-RS); the row is written with its Provenance. A failure there
fails the operation (`business-rule-violation` or `service-unavailable`), and nothing reaches
the chart. If the row can't be written after the store took the files, the store keeps an
orphan copy under UIDs nothing points at; it is never served.

Nothing here logs a value: headers, names, UIDs and reasons are PHI.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.core.access import require_facility
from app.core.deps import CurrentUser
from app.core.errors import (
    Conflict,
    NotFound,
    ServiceUnavailable,
    ValidationFailed,
    field_error,
)
from app.core.long_running import Operation, create_operation, finish_operation, problem_body
from app.core.routing import API_PREFIX
from app.db.imaging_studies import DuplicateImagingStudy

from ..files.repository import FileRecord
from ..patients.service import business_rule, decode_cursor, page
from . import dicom, schemas
from .orthanc import ImageStore
from .repository import (
    ChartPatient,
    ChartReader,
    FileSource,
    ImagingRepository,
    NewStudy,
    StudyRow,
    ViewingCache,
)

log = logging.getLogger(__name__)

ChartCheck = Callable[[AsyncSession, CurrentUser, UUID], Awaitable[Any]]


@dataclass(frozen=True)
class Auditor:
    """Core's two audit additions (x-audit `patient: result`, and the reason of a confirmed
    mismatch); a dependency so the tests, whose fake sessions start no trail, can record them."""

    patients: Callable[[Request, list[UUID]], None] = audit.audit_patients
    detail: Callable[..., None] = audit.audit_detail

VIEWING = timedelta(hours=4)
IMPORT_KIND = "imaging.import"
RESULT_TYPE = "imaging-study"
DICOM_IMPORT = "dicom-import"
#: The most one import may hold, all files together (contract: 422 `/fileIds` `out-of-range`).
MAX_IMPORT_BYTES = 4 * 1024 ** 3
#: Re-identified files are sent to the store in batches of at most this many bytes, so an import
#: never holds more than one batch (and one file) in memory.
BATCH_BYTES = 64 * 1024 ** 2
BATCH_FILES = 100
MISMATCH_FIELDS = ("name", "birthDate", "identifier")


def dicomweb_root(study_id: UUID) -> str:
    return f"{API_PREFIX}/imaging-studies/{study_id}/dicomweb"


def etag(version: int) -> str:
    return f'"{version}"'


# ------------------------------------------------------------------------------ responses
def _summary_fields(row: StudyRow) -> dict[str, Any]:
    return {"id": row.id, "patient_id": row.patient_id, "facility_id": row.facility_id,
            "status": row.status, "modalities": list(row.modalities),
            "description": row.description, "started_at": row.started_at,
            "series_count": row.series_count, "instance_count": row.instance_count,
            "report_id": row.report_id}


def summary(row: StudyRow) -> schemas.ImagingStudySummary:
    return schemas.ImagingStudySummary(**_summary_fields(row))


def detail(row: StudyRow) -> schemas.ImagingStudy:
    available = row.status == "available"
    imported_by = (schemas.StaffRef(id=row.imported_by_id, display_name=row.imported_by_name)
                   if row.imported_by_id and row.imported_by_name else None)
    attribution = (schemas.Attribution.model_validate(row.attribution)
                   if row.attribution else None)
    return schemas.ImagingStudy(
        **_summary_fields(row), study_instance_uid=row.store_study_uid,
        dicomweb_root=dicomweb_root(row.id) if available else None,
        imported_at=row.imported_at, imported_by=imported_by,
        mismatch_reason=row.mismatch_reason, attribution=attribution)


# ------------------------------------------------------------------------------- reading
async def visible_study(db: AsyncSession, repo: ImagingRepository, check: ChartCheck,
                        user: CurrentUser, study_id: UUID) -> StudyRow:
    """404 unless the clinic has it at one of the user's facilities; then the chart check."""
    row = await repo.get(db, study_id)
    if row is None or row.facility_id not in user.facility_ids:
        raise NotFound()
    await check(db, user, row.patient_id)
    return row


async def list_studies(db: AsyncSession, repo: ImagingRepository, check: ChartCheck,
                       user: CurrentUser, patient_id: UUID, *, report_id: UUID | None,
                       include_entered_in_error: bool, limit: int, cursor: str | None
                       ) -> schemas.ImagingStudyList:
    await check(db, user, patient_id)
    offset = decode_cursor(cursor)
    rows = await repo.page(db, patient_id, user.facility_ids, report_id=report_id,
                           include_entered_in_error=include_entered_in_error,
                           limit=limit + 1, offset=offset)
    items, next_cursor = page(rows, limit, offset)
    return schemas.ImagingStudyList(items=[summary(r) for r in items], next_cursor=next_cursor)


async def proxied_study(db: AsyncSession, repo: ImagingRepository, check: ChartCheck,
                        viewings: ViewingCache, user: CurrentUser, study_id: UUID,
                        study_uid: str | None = None) -> StudyRow:
    """The study a DICOMweb request may read, or 404 (403 for a restricted chart)."""
    row = await visible_study(db, repo, check, user, study_id)
    if row.status != "available" or (study_uid is not None and study_uid != row.store_study_uid):
        raise NotFound()
    if viewings.known(user.id, row.id):
        return row
    whole = int(VIEWING.total_seconds())
    if await repo.viewing_open(db, user, row.id, whole - viewings.seconds):
        viewings.remember(user.id, row.id)  # it stays open for longer than the cache holds it
    elif not await repo.viewing_open(db, user, row.id, whole):
        raise NotFound()
    return row


# ------------------------------------------------------------------------- patient match
def _fold(value: str) -> str:
    """Case, accents, spaces and punctuation ignored."""
    plain = unicodedata.normalize("NFKD", value)
    return re.sub(r"[^0-9a-z]", "", "".join(c for c in plain if not unicodedata.combining(c))
                  .casefold())


def mismatched_fields(header: dicom.Header, patient: ChartPatient) -> list[str]:
    """Which of name, birthDate and identifier are missing from the header or differ from the
    chart (D132). Names: the family name, and the first given name, of the header's first
    component group (``Family^Given^Middle``)."""
    fields: list[str] = []
    components = (header.patient_name or "").split("=")[0].split("^")
    family = _fold(components[0]) if components else ""
    given = _fold(components[1]) if len(components) > 1 else ""
    if (not family or family != _fold(patient.family)
            or (patient.given and given != _fold(patient.given))):
        fields.append("name")
    if header.birth_date is None or header.birth_date != patient.birth_date:
        fields.append("birthDate")
    if not header.patient_id or _fold(header.patient_id) != _fold(patient.mrn):
        fields.append("identifier")
    return fields


# --------------------------------------------------------------------------------- import
@dataclass
class ImportContext:
    request: Request
    db: AsyncSession
    repo: ImagingRepository
    files: FileSource
    charts: ChartReader
    store: ImageStore
    check: ChartCheck
    user: CurrentUser
    auditor: Auditor


class ImportFailed(Exception):
    """Ends the import's operation as failed with this Problem code and detail (no values)."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code, self.detail = code, detail


def _facility(user: CurrentUser, facility_id: UUID | None) -> UUID:
    if facility_id is not None:
        return require_facility(user, facility_id)
    if len(user.facility_ids) == 1:
        return next(iter(user.facility_ids))
    raise business_rule("body", "/facilityId", "required")


def _not_ready(file_id: UUID) -> ValidationFailed:
    return ValidationFailed("A file is not ready for import", code="file-not-ready",
                            fileId=str(file_id))


def _started_at(header: dicom.Header, time_zone: str | None) -> datetime | None:
    if header.study_date is None:
        return None
    try:
        zone = ZoneInfo(time_zone) if time_zone else UTC
    except ZoneInfoNotFoundError:
        zone = UTC
    clock = header.study_time or datetime.min.time()
    return datetime.combine(header.study_date, clock, tzinfo=zone).astimezone(UTC)


async def start_import(ctx: ImportContext, patient_id: UUID,
                       body: schemas.ImagingStudyImportRequest) -> Operation:
    db, user = ctx.db, ctx.user
    await ctx.check(db, user, patient_id)
    patient = await ctx.charts.patient(db, patient_id)
    if patient.merged:
        raise Conflict("The patient was merged into another record", code="patient-merged")
    if len(set(body.file_ids)) != len(body.file_ids):
        raise ValidationFailed(errors=[field_error("body", "/fileIds", "not-allowed-value")])
    facility_id = _facility(user, body.facility_id)
    if body.report_id is not None:
        link = await ctx.repo.imaging_report(db, patient_id, body.report_id)
        if link is None:
            raise business_rule("body", "/reportId", "invalid-reference")
        if link.facility_id is not None and link.facility_id != facility_id:
            raise business_rule("body", "/reportId", "conflicting-fields")
    records = []
    for file_id in body.file_ids:
        record = await ctx.files.get(db, file_id)
        if (record is None or record.purpose != DICOM_IMPORT or record.state != "clean"
                or record.created_by_user_id != user.id):
            raise _not_ready(file_id)
        records.append(record)
    if sum(r.size_bytes for r in records) > MAX_IMPORT_BYTES:
        raise business_rule("body", "/fileIds", "out-of-range")
    try:
        first = dicom.read_header(await ctx.files.read(records[0]))
    except dicom.NotDicom:
        raise business_rule("body", "/fileIds/0", "invalid-format") from None
    mismatched = mismatched_fields(first, patient)
    if mismatched and not body.mismatch_reason:
        raise Conflict("The study's patient details don't match this chart",
                       code="patient-mismatch", mismatchedFields=mismatched)
    duplicate = await ctx.repo.live_duplicate(db, first.study_instance_uid)
    if duplicate is not None:
        same_chart = (duplicate.patient_id == patient_id
                      and duplicate.facility_id in user.facility_ids)
        if same_chart:
            raise Conflict("This study is already on file", code="duplicate-study",
                           imagingStudyId=str(duplicate.id))
        raise Conflict("This study is already on file", code="duplicate-study")
    if mismatched:
        ctx.auditor.detail(ctx.request, action="create",
                           reason=f"Patient mismatch confirmed: {body.mismatch_reason}"[:500])

    operation = await create_operation(db, IMPORT_KIND)
    try:
        row = await _import(ctx, patient_id, facility_id, body, records, first)
    except ImportFailed as failed:
        done = await finish_operation(db, operation.id, "failed",
                                      error=problem_body(failed.code, failed.detail))
    except ServiceUnavailable:
        done = await finish_operation(db, operation.id, "failed", error=problem_body(
            "service-unavailable", "The image store didn't take the study; try again."))
    else:
        done = await finish_operation(db, operation.id, "succeeded", result=(RESULT_TYPE, row.id))
    await db.commit()
    return done


async def _import(ctx: ImportContext, patient_id: UUID, facility_id: UUID,
                  body: schemas.ImagingStudyImportRequest, records: list[FileRecord],
                  first: dicom.Header) -> StudyRow:
    headers: list[dicom.Header] = []
    for n, record in enumerate(records):
        try:
            header = first if n == 0 else dicom.read_header(await ctx.files.read(record))
        except dicom.NotDicom:
            raise ImportFailed("business-rule-violation",
                               f"fileIds/{n} is not a DICOM file this import can read.") from None
        if (header.study_instance_uid != first.study_instance_uid
                or (header.patient_id, header.birth_date, header.patient_name)
                != (first.patient_id, first.birth_date, first.patient_name)):
            raise ImportFailed("business-rule-violation",
                               f"fileIds/{n} belongs to another study or patient than fileIds/0.")
        if not header.series_instance_uid or not header.sop_instance_uid:
            raise ImportFailed("business-rule-violation",
                               f"fileIds/{n} has no series or instance UID.")
        headers.append(header)
    old_uids = {first.study_instance_uid}
    old_uids.update(h.series_instance_uid for h in headers if h.series_instance_uid)
    old_uids.update(h.sop_instance_uid for h in headers if h.sop_instance_uid)
    try:
        mapping = {old: dicom.new_uid(old) for old in sorted(old_uids)}
    except ValueError:
        raise ImportFailed("business-rule-violation",
                           "A study, series or instance UID is too short to store under a new "
                           "one.") from None

    batch: list[bytes] = []
    size = 0
    for n, record in enumerate(records):
        try:
            data = dicom.reidentify(await ctx.files.read(record), mapping)
        except dicom.NotDicom:
            raise ImportFailed("business-rule-violation",
                               f"fileIds/{n} is not a DICOM file this import can read.") from None
        if batch and (len(batch) >= BATCH_FILES or size + len(data) > BATCH_BYTES):
            await ctx.store.store(batch)
            batch, size = [], 0
        batch.append(data)
        size += len(data)
    if batch:
        await ctx.store.store(batch)
    new_uid = mapping[first.study_instance_uid]
    if await _stored_instances(ctx.store, new_uid) != len(records):
        # The store filed something elsewhere, or not at all: nothing reaches the chart.
        log.warning("The image store didn't file every instance of an import under its study")
        raise ImportFailed("business-rule-violation",
                           "The image store didn't file every instance under the new study.")
    time_zone = await ctx.repo.facility_time_zone(ctx.db, facility_id)
    modalities = tuple(sorted({h.modality for h in headers if h.modality}))[:20]
    new = NewStudy(
        id=uuid4(), patient_id=patient_id, facility_id=facility_id,
        store_study_uid=new_uid,
        original_study_uid=first.study_instance_uid, modalities=modalities,
        description=first.description[:200] if first.description else None,
        started_at=_started_at(first, time_zone),
        series_count=len({h.series_instance_uid for h in headers}),
        instance_count=len(headers), report_id=body.report_id,
        mismatch_reason=body.mismatch_reason, source_file_ids=tuple(body.file_ids))
    try:
        return await ctx.repo.insert(ctx.db, new)
    except DuplicateImagingStudy:  # the same study, imported by someone else meanwhile
        raise ImportFailed("business-rule-violation",
                           "This study was added to a chart while it was being imported."
                           ) from None


async def _stored_instances(store: ImageStore, study_uid: str) -> int:
    """How many instances the store holds under this study (QIDO, Number of Study Related
    Instances, 0020,1208)."""
    try:
        found = await store.study(study_uid)
    except NotFound:
        return 0
    if len(found) != 1:
        return 0
    values = (found[0].get("00201208") or {}).get("Value") or [0]
    try:
        return int(values[0])
    except (TypeError, ValueError):
        return 0


# ------------------------------------------------------------------------ entered in error
async def mark_entered_in_error(request: Request, db: AsyncSession, repo: ImagingRepository,
                                check: ChartCheck, viewings: ViewingCache, auditor: Auditor,
                                user: CurrentUser, study_id: UUID, reason: str) -> StudyRow:
    row = await visible_study(db, repo, check, user, study_id)
    if row.status == "entered-in-error":
        raise Conflict(currentState=row.status)
    auditor.patients(request, [row.patient_id])
    updated = await repo.mark_entered_in_error(db, study_id, reason)
    await db.commit()
    viewings.forget_study(study_id)
    return updated

