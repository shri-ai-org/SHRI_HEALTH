"""The stroke CT analyses in the database (#635 W7; Anand's 0045: ``admin.imaging_analysis`` and
``admin.imaging_analysis_precomputed``). Reads and writes only, in the request's transaction and
under its row security; the rules are in imaging_analyses.

A result's model, volumes and overlay are kept only when it succeeded: a failure has its reason
and nothing that could be read as a finding, which the table enforces too."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..imaging.repository import StudyRow
from .imaging_analyses import Analysis
from .imaging_jobs import VOLUMES, JobResult, Kind

#: The volumes' columns, which are the job's own names for them.
_VOLUMES = sorted({name for names in VOLUMES.values() for name in names.values()})

_RESULT = ("model_name, model_version, model_license, runtime_seconds, bleed_volume_ml, "
           "core_volume_ml, at_risk_volume_ml, overlay_series_uid")
_SELECT = """
SELECT a.id, a.imaging_study_id, s.store_study_instance_uid, a.patient_id, s.facility_id, a.kind,
       a.status, a.precomputed, a.created_at, a.requested_by_user_id, r.display_name AS requester,
       a.operation_id, a.completed_at, a.failure_reason, a.acknowledged_at,
       a.acknowledged_by_user_id, k.display_name AS acknowledger, a.model_name, a.model_version,
       a.model_license, a.runtime_seconds, a.bleed_volume_ml, a.core_volume_ml,
       a.at_risk_volume_ml, a.overlay_series_uid
FROM admin.imaging_analysis a
JOIN clinical.imaging_study s ON s.id = a.imaging_study_id
JOIN admin.app_user r ON r.id = a.requested_by_user_id
LEFT JOIN admin.app_user k ON k.id = a.acknowledged_by_user_id
"""
_GET = text(f"{_SELECT} WHERE a.id = :id")
_GET_LOCKED = text(f"{_SELECT} WHERE a.id = :id FOR UPDATE OF a")
_OF_STUDY = text(f"{_SELECT} WHERE a.imaging_study_id = :study "
                 "ORDER BY a.created_at DESC, a.id DESC LIMIT :limit OFFSET :offset")
_PRECOMPUTED = text(f"SELECT {_RESULT} FROM admin.imaging_analysis_precomputed "  # noqa: S608
                    "WHERE imaging_study_id = :study AND kind = :kind")
_INSERT = text("""
INSERT INTO admin.imaging_analysis (id, tenant_id, imaging_study_id, patient_id, kind,
                                    requested_by_user_id, operation_id)
SELECT :id, s.tenant_id, s.id, s.subject_patient_id, :kind, :user, :operation
FROM clinical.imaging_study s WHERE s.id = :study
""")
_RUNNING = text("UPDATE admin.imaging_analysis SET status = 'running' "
                "WHERE id = :id AND status = 'queued'")
_FINISH = text("""
UPDATE admin.imaging_analysis
SET status = :status, precomputed = :precomputed, completed_at = now(), failure_reason = :reason,
    model_name = :model_name, model_version = :model_version, model_license = :model_license,
    runtime_seconds = :runtime_seconds, bleed_volume_ml = :bleed_volume_ml,
    core_volume_ml = :core_volume_ml, at_risk_volume_ml = :at_risk_volume_ml,
    overlay_series_uid = :overlay_series_uid
WHERE id = :id AND status IN ('queued', 'running')
""")
_ACKNOWLEDGE = text("""
UPDATE admin.imaging_analysis SET acknowledged_at = now(), acknowledged_by_user_id = :user
WHERE id = :id AND status = 'succeeded' AND acknowledged_at IS NULL
""")


def _found(r: Any) -> JobResult:
    """The result's columns as the job gave them."""
    return JobResult(
        succeeded=True, failure_reason=None, model_name=r.model_name,
        model_version=r.model_version, license=r.model_license,
        runtime_seconds=r.runtime_seconds, overlay_series_uid=r.overlay_series_uid,
        volumes={name: float(getattr(r, name)) for name in _VOLUMES
                 if getattr(r, name) is not None})


def _result(r: Any) -> JobResult | None:
    if r.status == "succeeded":
        return _found(r)
    if r.status == "failed":
        return JobResult(succeeded=False, failure_reason=r.failure_reason, model_name=None,
                         model_version=None, license=None, runtime_seconds=r.runtime_seconds,
                         volumes={}, overlay_series_uid=None)
    return None


def _analysis(r: Any) -> Analysis:
    return Analysis(
        id=r.id, study_id=r.imaging_study_id, study_uid=r.store_study_instance_uid,
        patient_id=r.patient_id, facility_id=r.facility_id, kind=r.kind, status=r.status,
        precomputed=r.precomputed, requested_at=r.created_at,
        requested_by_id=r.requested_by_user_id, requested_by_name=r.requester,
        operation_id=r.operation_id, result=_result(r), completed_at=r.completed_at,
        acknowledged_at=r.acknowledged_at, acknowledged_by_id=r.acknowledged_by_user_id,
        acknowledged_by_name=r.acknowledger,
        # The row only moves forward, so its step is its version (the ETag).
        version=4 if r.acknowledged_at else {"queued": 1, "running": 2}.get(r.status, 3))


class SqlAnalysisRepository:
    async def get(self, db: AsyncSession, analysis_id: UUID, *, lock: bool = False
                  ) -> Analysis | None:
        r = (await db.execute(_GET_LOCKED if lock else _GET, {"id": analysis_id})).one_or_none()
        return _analysis(r) if r else None

    async def for_study(self, db: AsyncSession, study_id: UUID, *, limit: int, offset: int
                        ) -> list[Analysis]:
        return [_analysis(r) for r in (await db.execute(_OF_STUDY, {
            "study": study_id, "limit": limit, "offset": offset})).all()]

    async def precomputed(self, db: AsyncSession, study_id: UUID, kind: Kind
                          ) -> JobResult | None:
        r = (await db.execute(_PRECOMPUTED, {"study": study_id, "kind": kind})).one_or_none()
        return _found(r) if r else None

    async def insert(self, db: AsyncSession, analysis_id: UUID, study: StudyRow, kind: Kind,
                     operation_id: UUID, user_id: UUID) -> Analysis:
        await db.execute(_INSERT, {"id": analysis_id, "study": study.id, "kind": kind,
                                   "user": user_id, "operation": operation_id})
        return await self._written(db, analysis_id)

    async def set_running(self, db: AsyncSession, analysis_id: UUID) -> None:
        await db.execute(_RUNNING, {"id": analysis_id})

    async def finish(self, db: AsyncSession, analysis_id: UUID, result: JobResult, *,
                     precomputed: bool = False) -> Analysis:
        done = result.succeeded
        await db.execute(_FINISH, {
            "id": analysis_id, "status": "succeeded" if done else "failed",
            "precomputed": precomputed, "reason": None if done else result.failure_reason,
            "runtime_seconds": result.runtime_seconds,
            "model_name": result.model_name if done else None,
            "model_version": result.model_version if done else None,
            "model_license": result.license if done else None,
            "overlay_series_uid": result.overlay_series_uid if done else None,
            **{name: result.volumes.get(name) if done else None for name in _VOLUMES}})
        return await self._written(db, analysis_id)

    async def acknowledge(self, db: AsyncSession, analysis_id: UUID, user_id: UUID) -> Analysis:
        await db.execute(_ACKNOWLEDGE, {"id": analysis_id, "user": user_id})
        return await self._written(db, analysis_id)

    async def _written(self, db: AsyncSession, analysis_id: UUID) -> Analysis:
        found = await self.get(db, analysis_id)
        if found is None:  # written in this transaction, under the same row security
            raise LookupError("the analysis just written can't be read back")
        return found
