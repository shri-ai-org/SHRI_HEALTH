"""Imaging analyses (#635 W7; D133, D144, contracts/openapi/modules/ai.yaml). **Research use only,
not for diagnosis:** every result says so, the clinician acknowledges it, and nothing is written to
the chart, a note or an order.

**Running one** (``create``), checked in this order: the clinic's switch (409 feature-disabled; the
per-role gate runs before it, in the route); the study, its facility and the chart (404, 403
break-glass-required); the study's state (409); a result computed ahead of time for this study and
kind, which answers at once and says so (``precomputed``, D133); the container and its model (503);
a head CT series of the right sort (409). A lung analysis is only ever a result computed ahead of
time (D144): without one it is refused (409) and nothing runs. Then the job's images are copied
from the image store to the container's folder and the operation stays open.

**Finishing one** (``collect``) happens outside that request: the runner publishes its result and
whoever looks first stores it, so a restart of the API loses nothing. ``watch`` looks without a
reader, through core's ``run_after`` (Thulasi's answer to 7733017509): soon, then once a minute
until ``COLLECT_FOR``; a reader of the analysis also collects it. A failed, interrupted or
malformed job is a failed analysis with a plain reason, never "no bleed".
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.errors import Conflict, NotFound, ServiceUnavailable
from app.core.long_running import Operation, create_operation, finish_operation, problem_body
from app.core.run_after import Audited, run_after

from ..imaging import dicom
from ..imaging.orthanc import ImageStore
from ..imaging.repository import StudyRow
from ..patients.service import decode_cursor, page
from . import imaging_series
from .imaging_jobs import (
    FAILED,
    BadResult,
    ImagingJobs,
    JobResult,
    JobsUnavailable,
    Kind,
    LiveKind,
)

log = logging.getLogger(__name__)

OPERATION_KIND = "ai.imaging-analysis"
RESULT_TYPE = "imaging-analysis"
NOTICE: Literal["Research use only, not for diagnosis."] = "Research use only, not for diagnosis."
INTERRUPTED = "The analysis was interrupted. Please run it again."
#: A row is committed a moment before its job is shown to the runner; only after this long does a
#: missing job mean that it was lost.
LOST_AFTER = timedelta(minutes=2)
#: When ``watch`` looks for the result: soon, then once a minute. The runner does one job at a
#: time and stops each after 10 minutes (infra/imaging-ai/README.md), so a job may wait behind
#: another; after ``COLLECT_FOR`` only a reader collects it.
COLLECT_AFTER = (timedelta(seconds=20), timedelta(seconds=40))
COLLECT_EVERY = timedelta(seconds=60)
COLLECT_FOR = timedelta(minutes=30)
COLLECT_NAME = "imaging-analysis.collect"

Status = Literal["queued", "running", "succeeded", "failed"]


@dataclass(frozen=True)
class Analysis:
    """One row of Anand's table, as the contract's ImagingAnalysis needs it."""
    id: UUID
    study_id: UUID
    study_uid: str  # the study's UID in the image store, never shown
    patient_id: UUID
    facility_id: UUID
    kind: Kind
    status: Status
    precomputed: bool
    requested_at: datetime
    requested_by_id: UUID
    requested_by_name: str
    operation_id: UUID
    result: JobResult | None = None
    completed_at: datetime | None = None
    acknowledged_at: datetime | None = None
    acknowledged_by_id: UUID | None = None
    acknowledged_by_name: str | None = None
    version: int = 1


class AnalysisRepository(Protocol):
    async def get(self, db: AsyncSession, analysis_id: UUID, *, lock: bool = False
                  ) -> Analysis | None: ...

    async def for_study(self, db: AsyncSession, study_id: UUID, *, limit: int, offset: int
                        ) -> list[Analysis]:
        """Newest first."""
        ...

    async def precomputed(self, db: AsyncSession, study_id: UUID, kind: Kind
                          ) -> JobResult | None:
        """A result computed ahead of time for this study and kind (the demo host, D133)."""
        ...

    async def insert(self, db: AsyncSession, analysis_id: UUID, study: StudyRow, kind: Kind,
                     operation_id: UUID, user_id: UUID, *, precomputed: bool = False
                     ) -> Analysis: ...

    async def set_running(self, db: AsyncSession, analysis_id: UUID) -> None: ...

    async def finish(self, db: AsyncSession, analysis_id: UUID, result: JobResult, *,
                     precomputed: bool = False) -> Analysis: ...

    async def acknowledge(self, db: AsyncSession, analysis_id: UUID, user_id: UUID
                          ) -> Analysis: ...


StudyOf = Callable[[AsyncSession, CurrentUser, UUID], Awaitable[StudyRow]]
ChartCheck = Callable[[AsyncSession, CurrentUser, UUID], Awaitable[Any]]


@dataclass(frozen=True)
class Parts:
    """What an analysis needs from around it; each is a dependency, so the tests replace it."""
    analyses: AnalysisRepository
    study_of: StudyOf          # the imaging module's visible_study: 404, then the chart (403)
    check: ChartCheck
    store: ImageStore
    jobs: ImagingJobs | None   # None: this server has no imaging container
    enabled: Callable[[AsyncSession], Awaitable[None]]  # the clinic's imaging-analysis switch


def _unavailable() -> ServiceUnavailable:
    return ServiceUnavailable("Stroke CT analysis is not available on this server")


def failed_result(reason: str) -> JobResult:
    return JobResult(succeeded=False, failure_reason=reason, model_name=None, model_version=None,
                     license=None, runtime_seconds=None, volumes={}, overlay_series_uid=None)


# ------------------------------------------------------------------------------------ running
async def create(db: AsyncSession, parts: Parts, user: CurrentUser, study_id: UUID,
                 asked: Literal["bleed", "perfusion", "ischemic", "lung"],
                 name_patient: Callable[[UUID], None]) -> Operation:
    await parts.enabled(db)
    study = await parts.study_of(db, user, study_id)
    name_patient(study.patient_id)  # x-audit patient "result", before any commit
    if study.status != "available":
        raise Conflict(code="invalid-state-transition", currentState=study.status)
    if asked == "ischemic":  # DeepISLES (D137) isn't wired to this API yet
        raise _unavailable()
    ready = await parts.analyses.precomputed(db, study.id, asked)
    if ready is not None:
        operation = await create_operation(db, OPERATION_KIND)
        # Marked from its first moment: the table refuses a lung row that isn't (D144).
        row = await parts.analyses.insert(db, uuid4(), study, asked, operation.id, user.id,
                                          precomputed=True)
        await parts.analyses.finish(db, row.id, ready, precomputed=True)
        done = await finish_operation(db, operation.id, "succeeded", result=(RESULT_TYPE, row.id))
        await db.commit()
        return done
    if asked == "lung":  # never a live run, whatever this server has
        raise Conflict("This study has no lung nodule result",
                       code="invalid-state-transition", currentState=study.status)
    kind: LiveKind = asked
    if parts.jobs is None:
        raise _unavailable()
    try:
        parts.jobs.require(kind)
    except JobsUnavailable:
        raise _unavailable() from None
    series = await imaging_series.choose(parts.store, study.store_study_uid, kind)
    if series is None:
        raise Conflict("This study has no head CT series for this analysis",
                       code="invalid-state-transition", currentState=study.status)
    operation = await create_operation(db, OPERATION_KIND)
    row = await parts.analyses.insert(db, uuid4(), study, kind, operation.id, user.id)
    try:
        with parts.jobs.job(row.id, kind, crop=not series.skull_removed) as add:
            for sop_uid in series.instance_uids:
                data = await parts.store.instance(study.store_study_uid, series.uid, sop_uid)
                await asyncio.to_thread(add, data)
            # Committed before the runner can see the job, so its result always has a row; the
            # watch starts only if this commit does.
            watch(db, parts, row.id, study.patient_id)
            await db.commit()
    except (ServiceUnavailable, NotFound, JobsUnavailable, OSError):
        log.warning("A stroke CT job could not be prepared")
        await parts.analyses.finish(db, row.id, failed_result("The scan could not be read."))
        operation = await finish_operation(db, operation.id, "failed", error=problem_body(
            "service-unavailable", "The scan could not be sent for analysis; try again."))
        await db.commit()
    return operation


# ---------------------------------------------------------------------------------- finishing
async def collect(db: AsyncSession, parts: Parts, analysis: Analysis, *, commit: bool = True
                  ) -> Analysis:
    """Brings a queued or running analysis up to date with its job, storing a finished result
    once (under the row's lock). A result computed ahead of time never gets here. With
    ``commit=False`` (``watch``: core commits the work) the job folder is left for the next look,
    which clears it once the result is committed."""
    if analysis.status not in ("queued", "running") or parts.jobs is None:
        return analysis
    state = await asyncio.to_thread(parts.jobs.status, analysis.id)
    if state == "queued" or (state == "running" and analysis.status == "running"):
        return analysis
    if state == "missing" and datetime.now(UTC) - analysis.requested_at < LOST_AFTER:
        return analysis
    locked = await parts.analyses.get(db, analysis.id, lock=True)
    if locked is None or locked.status not in ("queued", "running"):
        return locked or analysis  # someone else stored it first
    if state == "running":
        await parts.analyses.set_running(db, analysis.id)
        if commit:
            await db.commit()
        return await parts.analyses.get(db, analysis.id) or analysis
    result = await _result(parts.jobs, parts.store, locked) if state == "finished" else \
        failed_result(INTERRUPTED)
    stored = await parts.analyses.finish(db, analysis.id, result)
    try:
        if result.succeeded:
            await finish_operation(db, locked.operation_id, "succeeded",
                                   result=(RESULT_TYPE, analysis.id))
        else:
            await finish_operation(db, locked.operation_id, "failed", error=problem_body(
                "service-unavailable", result.failure_reason or FAILED))
    except Conflict:
        log.info("A stroke CT operation had already ended")  # timed out or cancelled meanwhile
    if not commit:
        return stored
    await db.commit()
    await asyncio.to_thread(parts.jobs.clear, analysis.id)  # only once the result is kept
    return stored


def watch(db: AsyncSession, parts: Parts, analysis_id: UUID, patient_id: UUID, looks: int = 0
          ) -> None:
    """Looks for the job's result after the caller's transaction commits (core's run_after,
    audited as ``ai``). Each look arms the next, in its own transaction."""
    delay = COLLECT_AFTER[looks] if looks < len(COLLECT_AFTER) else COLLECT_EVERY

    async def look(session: AsyncSession) -> None:
        await _look(session, parts, analysis_id, patient_id, looks)

    run_after(db, delay, look, name=COLLECT_NAME,
              audit=Audited("update", "ai", "ImagingAnalysis", analysis_id, patient_id))


async def _look(db: AsyncSession, parts: Parts, analysis_id: UUID, patient_id: UUID,
                looks: int) -> None:
    found = await parts.analyses.get(db, analysis_id)
    if found is None or parts.jobs is None:
        return
    if found.status not in ("queued", "running"):
        # Stored by an earlier look or a reader, and committed: its job folder can go.
        await asyncio.to_thread(parts.jobs.clear, analysis_id)
        return
    now = await collect(db, parts, found, commit=False)
    if now.status not in ("queued", "running") or (
            datetime.now(UTC) - found.requested_at < COLLECT_FOR):
        watch(db, parts, analysis_id, patient_id, looks + 1)  # stored: one more look clears it


async def _result(jobs: ImagingJobs, store: ImageStore, analysis: Analysis) -> JobResult:
    """The job's result, with its overlay in the image store for the viewer. An overlay that
    isn't this study's, or can't be stored, is left out: the volume stands, and the viewer shows
    no outline."""
    try:
        if analysis.kind == "lung":  # no container job is ever a lung one (D144)
            raise BadResult("a lung analysis has no job")
        found = await asyncio.to_thread(jobs.result, analysis.id, analysis.kind)
    except BadResult:
        log.warning("A stroke CT job ended with a result that can't be used")
        return failed_result(FAILED)
    if found.overlay_series_uid is None:
        return found
    try:
        overlay = await asyncio.to_thread(jobs.overlay, analysis.id)
        if overlay is not None and await _is_ours(store, analysis, found.overlay_series_uid,
                                                  overlay):
            await store.store([overlay])
            return found
    except (BadResult, OSError, NotFound, ServiceUnavailable, dicom.NotDicom):
        log.warning("A stroke CT overlay could not be stored")
    return replace(found, overlay_series_uid=None)


async def _is_ours(store: ImageStore, analysis: Analysis, series_uid: str, overlay: bytes) -> bool:
    """The container's file is checked before it reaches the store every clinic's images share: a
    segmentation, in a series the study doesn't have yet (so it replaces nothing), of this study
    and with the same patient details as the study's own images."""
    said = dicom.read_header(overlay)
    if (said.modality, said.study_instance_uid, said.series_instance_uid) != (
            "SEG", analysis.study_uid, series_uid) or not said.sop_instance_uid:
        return False
    for uid in imaging_series.uids(await store.series(analysis.study_uid)):
        if uid == series_uid:
            return False
    source = await imaging_series.any_instance(store, analysis.study_uid)
    own = dicom.read_header(source) if source is not None else None
    return own is not None and (own.patient_id, own.patient_name, own.birth_date) == (
        said.patient_id, said.patient_name, said.birth_date)


# ------------------------------------------------------------------------- reading, acknowledging
async def get(db: AsyncSession, parts: Parts, user: CurrentUser, analysis_id: UUID,
              name_patient: Callable[[UUID], None]) -> Analysis:
    found = await parts.analyses.get(db, analysis_id)
    if found is None or found.facility_id not in user.facility_ids:
        raise NotFound()
    await parts.check(db, user, found.patient_id)  # D37, as for any read of the chart
    name_patient(found.patient_id)
    return await collect(db, parts, found)


async def list_for_study(db: AsyncSession, parts: Parts, user: CurrentUser, study_id: UUID, *,
                         limit: int, cursor: str | None, name_patient: Callable[[UUID], None]
                         ) -> tuple[list[Analysis], str | None]:
    """A study's analyses, newest first, each brought up to date first."""
    offset = decode_cursor(cursor)
    study = await parts.study_of(db, user, study_id)
    name_patient(study.patient_id)
    found, next_cursor = page(await parts.analyses.for_study(db, study.id, limit=limit + 1,
                                                             offset=offset), limit, offset)
    return [await collect(db, parts, a) for a in found], next_cursor


async def acknowledge(db: AsyncSession, parts: Parts, user: CurrentUser, analysis_id: UUID,
                      name_patient: Callable[[UUID], None]) -> Analysis:
    """The clinician has read the research-use notice. A second time changes nothing."""
    found = await get(db, parts, user, analysis_id, name_patient)
    if found.acknowledged_at is not None:
        return found
    done = await parts.analyses.acknowledge(db, analysis_id, user.id)
    await db.commit()
    return done
