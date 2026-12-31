"""The stroke CT analyses' queries against a live database, as shri_app (#635 W7; 0045): each
step a run takes, what is kept of a result and of a failure, results computed ahead of time, the
order of a study's list, and row security between clinics. Synthetic studies and results."""

from __future__ import annotations

import uuid
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import Database
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE, make_tenant
from app.db.tests.test_fhir_store import clinic, database, session
from app.db.tests.test_imaging_analyses import _study_of
from app.db.tests.test_imaging_studies import chart

from ...imaging.repository import SqlImagingRepository, StudyRow
from ..imaging_analyses import Analysis, failed_result
from ..imaging_analyses_repository import SqlAnalysisRepository
from ..imaging_jobs import JobResult, Kind, Nodule

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["chart", "clinic", "database"]  # fixtures, used by name

REPO = SqlAnalysisRepository()
BLEED = JobResult(succeeded=True, failure_reason=None, model_name="Synthetic bleed model",
                  model_version="1.0", license="Apache-2.0", runtime_seconds=41,
                  volumes={"bleed_volume_ml": 37.5}, overlay_series_uid="2.25.1")
PERFUSION = JobResult(succeeded=True, failure_reason=None, model_name="Synthetic perfusion model",
                      model_version="2.0", license="Apache-2.0", runtime_seconds=90,
                      volumes={"core_volume_ml": 12.0, "at_risk_volume_ml": 60.25},
                      overlay_series_uid=None)


async def _row(db: AsyncSession, study_id: UUID) -> StudyRow:
    study = await SqlImagingRepository().get(db, study_id)
    assert study is not None
    return study


async def _queued(db: AsyncSession, chart: dict[str, Any], study_id: UUID, kind: Kind = "bleed"
                  ) -> Analysis:
    return await REPO.insert(db, uuid.uuid4(), await _row(db, study_id), kind, uuid.uuid4(),
                             chart["user"])


async def test_a_run_goes_forward_and_keeps_its_result(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    async with session(database, chart) as db:
        new = await _queued(db, chart, study)
        assert (new.status, new.version, new.result) == ("queued", 1, None)
        assert (new.patient_id, new.study_id, new.requested_by_id) == (
            patient, study, chart["user"])
        assert new.study_uid == (await _row(db, study)).store_study_uid
        assert new.facility_id == (await _row(db, study)).facility_id
        await REPO.set_running(db, new.id)
        running = await REPO.get(db, new.id, lock=True)
        assert running is not None and (running.status, running.version) == ("running", 2)
        done = await REPO.finish(db, new.id, BLEED)
        assert (done.status, done.version, done.precomputed) == ("succeeded", 3, False)
        assert done.result == BLEED and done.completed_at is not None
        seen = await REPO.acknowledge(db, new.id, chart["user"])
        assert (seen.version, seen.acknowledged_by_id) == (4, chart["user"])
        assert seen.acknowledged_by_name and seen.result == BLEED
        # A late second finish or acknowledgement changes nothing.
        assert await REPO.finish(db, new.id, failed_result("Late.")) == seen
        assert await REPO.acknowledge(db, new.id, chart["user"]) == seen
        await db.commit()


async def test_a_failure_keeps_its_reason_and_never_looks_like_a_finding(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    _, study = await _study_of(database, chart, admin_engine)
    async with session(database, chart) as db:
        new = await _queued(db, chart, study)
        told = JobResult(succeeded=False, failure_reason="The scan could not be read.",
                         model_name="Synthetic bleed model", model_version="1.0",
                         license="Apache-2.0", runtime_seconds=3, volumes={"bleed_volume_ml": 0.0},
                         overlay_series_uid="2.25.1")
        failed = await REPO.finish(db, new.id, told)
        assert failed.status == "failed" and failed.result is not None
        assert failed.result.failure_reason == "The scan could not be read."
        assert (failed.result.volumes, failed.result.model_name,
                failed.result.overlay_series_uid) == ({}, None, None)
        assert (await REPO.acknowledge(db, new.id, chart["user"])).acknowledged_at is None
        await db.commit()


async def test_a_result_ahead_of_time_and_both_perfusion_volumes(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    with admin_engine.begin() as seed:  # the seed loads these; the API only reads them
        seed.execute(text(
            "INSERT INTO admin.imaging_analysis_precomputed (id, tenant_id, imaging_study_id, "
            "patient_id, kind, model_name, model_version, model_license, runtime_seconds, "
            "core_volume_ml, at_risk_volume_ml) VALUES (gen_random_uuid(), :t, :s, :p, "
            "'perfusion', 'Synthetic perfusion model', '2.0', 'Apache-2.0', 90, 12.0, 60.25)"),
            {"t": chart["tenant"], "s": study, "p": patient})
    async with session(database, chart) as db:
        assert await REPO.precomputed(db, study, "bleed") is None
        ready = await REPO.precomputed(db, study, "perfusion")
        assert ready == PERFUSION
        new = await _queued(db, chart, study, "perfusion")
        done = await REPO.finish(db, new.id, ready, precomputed=True)  # straight from the queue
        assert done.precomputed is True and done.result == PERFUSION
        await db.commit()


async def test_a_lung_result_keeps_its_nodules_and_needs_the_mark_from_the_start(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    nodules = JobResult(
        succeeded=True, failure_reason=None, model_name="Synthetic nodule model",
        model_version="2.0", license="Apache-2.0", runtime_seconds=300, volumes={},
        overlay_series_uid="2.25.2", nodule_count=2,
        nodules=(Nodule(1, 15.2, 1.24), Nodule(2, 8.0, 0.26)))
    with admin_engine.begin() as seed:
        seed.execute(text(
            "INSERT INTO admin.imaging_analysis_precomputed (id, tenant_id, imaging_study_id, "
            "patient_id, kind, model_name, model_version, model_license, runtime_seconds, "
            "nodule_count, nodules, overlay_series_uid) VALUES (gen_random_uuid(), :t, :s, :p, "
            "'lung', 'Synthetic nodule model', '2.0', 'Apache-2.0', 300, 2, CAST(:n AS jsonb), "
            "'2.25.2')"), {"t": chart["tenant"], "s": study, "p": patient, "n": (
                '[{"number": 1, "diameterMm": 15.2, "volumeMl": 1.24},'
                ' {"number": 2, "diameterMm": 8, "volumeMl": 0.26}]')})
    async with session(database, chart) as db:
        ready = await REPO.precomputed(db, study, "lung")
        assert ready == nodules
        new = await REPO.insert(db, uuid.uuid4(), await _row(db, study), "lung", uuid.uuid4(),
                                chart["user"], precomputed=True)
        assert (new.status, new.precomputed, new.result) == ("queued", True, None)
        done = await REPO.finish(db, new.id, ready, precomputed=True)
        assert done.precomputed is True and done.result == nodules
        await db.commit()
    async with session(database, chart) as db:
        with pytest.raises(DBAPIError):  # a lung row is never a live run's (0060)
            await _queued(db, chart, study, "lung")


async def test_a_studys_list_is_newest_first_and_stays_in_its_clinic(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    _, study = await _study_of(database, chart, admin_engine)
    made = []
    for _ in range(3):  # one transaction each, so each has its own time
        async with session(database, chart) as db:
            made.append((await _queued(db, chart, study)).id)
            await db.commit()
    async with session(database, chart) as db:
        listed = [a.id for a in await REPO.for_study(db, study, limit=2, offset=0)]
        assert listed == [made[2], made[1]]
        assert [a.id for a in await REPO.for_study(db, study, limit=2, offset=2)] == [made[0]]
    other = {**chart, "tenant": make_tenant(admin_engine)}
    async with session(database, other) as db:
        assert await REPO.get(db, made[0]) is None
        assert await REPO.for_study(db, study, limit=10, offset=0) == []
