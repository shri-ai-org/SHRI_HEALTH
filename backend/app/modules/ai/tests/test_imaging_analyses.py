"""Stroke CT analyses (#635 W7; research use only), with a real job folder, a stand-in runner and
image store, and an in-memory analysis table: the checks in their order, a run from the request to
its stored result, a result computed ahead of time, every way a run can fail, and the notice's
acknowledgement. Synthetic data only."""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.core.deps import CurrentUser
from app.core.errors import Conflict, Forbidden, NotFound, ServiceUnavailable
from app.core.long_running import Operation
from app.modules.ai import imaging_analyses as ia
from app.modules.ai import imaging_series
from app.modules.ai.imaging_jobs import ImagingJobs, JobResult, Kind, Nodule
from app.modules.ai.imaging_schemas import as_contract
from app.modules.imaging.repository import StudyRow
from app.modules.imaging.tests.dicom_files import Spec, build

CLINIC, FACILITY, STUDY_UID = uuid4(), uuid4(), "2.25.100"
OUTLINE = Spec(study=STUDY_UID, series="2.25.901", sop="2.25.902", modality="SEG")
USER = CurrentUser(id=uuid4(), organization_id=CLINIC, roles=frozenset({"MD"}),
                   facility_ids=frozenset({FACILITY}))
READY = JobResult(succeeded=True, failure_reason=None, model_name="TotalSegmentator cerebral_bleed",
                  model_version="2.18.0", license="Apache-2.0", runtime_seconds=776,
                  volumes={"bleed_volume_ml": 37.55}, overlay_series_uid="2.25.900")
NODULES = JobResult(succeeded=True, failure_reason=None, model_name="TotalSegmentator lung_nodules",
                    model_version="2.18.0", license="Apache-2.0", runtime_seconds=300, volumes={},
                    overlay_series_uid="2.25.901", nodule_count=1, nodules=(Nodule(1, 15.2, 1.24),))


def ct(sop: int, z: float, **more: str) -> dict[str, Any]:
    tags = {"00080060": "CT", "00080018": f"2.25.1{sop:04d}", "00180015": "HEAD",
            "00200032": f"0 0 {z}", **more}
    return {tag: {"Value": value.split(" ") if tag == "00200032" else [value]}
            for tag, value in tags.items()}


SCAN = [ct(n, n * 2.5) for n in range(30)]
PERFUSION = [ct(n, (n % 4) * 5.0) for n in range(48)]  # 4 positions, 12 times each


@dataclass
class Store:
    series_of: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: {"2.25.1": SCAN})
    stored: list[bytes] = field(default_factory=list)
    down: bool = False

    async def series(self, study_uid: str) -> list[dict[str, Any]]:
        return [{"0020000E": {"Value": [uid]}, "00080060": {"Value": ["CT"]}}
                for uid in self.series_of]

    async def series_metadata(self, study_uid: str, series_uid: str) -> list[dict[str, Any]]:
        return self.series_of[series_uid]

    async def instance(self, study_uid: str, series_uid: str, sop_uid: str) -> bytes:
        if self.down:
            raise ServiceUnavailable()
        return build(Spec(study=study_uid, series=series_uid, sop=sop_uid))

    async def store(self, instances: Sequence[bytes]) -> None:
        if self.down:
            raise ServiceUnavailable()
        self.stored.extend(instances)


class Table:
    """Anand's analysis table, in memory."""

    def __init__(self) -> None:
        self.rows: dict[UUID, ia.Analysis] = {}
        self.ahead: dict[tuple[UUID, str], JobResult] = {}

    async def get(self, db: Any, analysis_id: UUID, *, lock: bool = False) -> ia.Analysis | None:
        return self.rows.get(analysis_id)

    async def for_study(self, db: Any, study_id: UUID, *, limit: int, offset: int
                        ) -> list[ia.Analysis]:
        found = sorted((r for r in self.rows.values() if r.study_id == study_id),
                       key=lambda r: r.requested_at, reverse=True)
        return found[offset:offset + limit]

    async def precomputed(self, db: Any, study_id: UUID, kind: Kind) -> JobResult | None:
        return self.ahead.get((study_id, kind))

    async def insert(self, db: Any, analysis_id: UUID, study: StudyRow, kind: Kind,
                     operation_id: UUID, user_id: UUID, *, precomputed: bool = False
                     ) -> ia.Analysis:
        assert kind != "lung" or precomputed  # the table's own check (0060)
        self.rows[analysis_id] = ia.Analysis(
            id=analysis_id, study_id=study.id, study_uid=study.store_study_uid,
            patient_id=study.patient_id,
            facility_id=study.facility_id, kind=kind, status="queued", precomputed=precomputed,
            requested_at=datetime.now(UTC), requested_by_id=user_id,
            requested_by_name="Dr. Test", operation_id=operation_id)
        return self.rows[analysis_id]

    async def set_running(self, db: Any, analysis_id: UUID) -> None:
        self.rows[analysis_id] = replace(self.rows[analysis_id], status="running")

    async def finish(self, db: Any, analysis_id: UUID, result: JobResult, *,
                     precomputed: bool = False) -> ia.Analysis:
        self.rows[analysis_id] = replace(
            self.rows[analysis_id], status="succeeded" if result.succeeded else "failed",
            result=result, precomputed=precomputed, completed_at=datetime.now(UTC))
        return self.rows[analysis_id]

    async def acknowledge(self, db: Any, analysis_id: UUID, user_id: UUID) -> ia.Analysis:
        self.rows[analysis_id] = replace(self.rows[analysis_id], acknowledged_by_id=user_id,
                                         acknowledged_by_name="Dr. Test",
                                         acknowledged_at=datetime.now(UTC))
        return self.rows[analysis_id]


class Session:
    commits = 0

    async def commit(self) -> None:
        self.commits += 1


class World:
    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        for name in ("in", "work", "out"):
            (root / name).mkdir()
        (root / "ready.json").write_text(json.dumps({"models": ["cerebral_bleed"]}))
        self.root, self.db, self.table, self.store = root, Session(), Table(), Store()
        self.study = StudyRow(
            id=uuid4(), patient_id=uuid4(), facility_id=FACILITY, status="available",
            store_study_uid=STUDY_UID, original_study_uid="2.25.99", modalities=("CT",),
            description="Head CT", started_at=None, series_count=1, instance_count=30,
            report_id=None, imported_at=None, imported_by_id=None, imported_by_name=None,
            mismatch_reason=None, attribution=None, version=1)
        self.named: list[UUID] = []
        self.operations: dict[UUID, Operation] = {}
        self.restricted = self.switched_off = False
        self.armed: list[tuple[timedelta, Any, str, Any]] = []  # core's run_after, in order
        monkeypatch.setattr(ia, "create_operation", self._create)
        monkeypatch.setattr(ia, "finish_operation", self._finish)
        monkeypatch.setattr(ia, "run_after", self._arm)

    def _arm(self, db: Any, when: timedelta, work: Any, *, name: str, audit: Any) -> None:
        self.armed.append((when, work, name, audit))

    def look(self) -> timedelta:
        """Runs the next armed look, as core would after the commit, in a new session."""
        when, work, _, _ = self.armed.pop(0)
        asyncio.run(work(Session()))
        return when

    async def _create(self, db: Any, kind: str) -> Operation:
        at = datetime.now(UTC)
        made = Operation(id=uuid4(), kind=kind, status="queued", created_by_user_id=USER.id,
                         created_at=at, updated_at=at)
        self.operations[made.id] = made
        return made

    async def _finish(self, db: Any, operation_id: UUID, status: str, *, result: Any = None,
                      error: Any = None) -> Operation:
        if self.operations[operation_id].status != "queued":
            raise Conflict(currentState=self.operations[operation_id].status)
        self.operations[operation_id] = replace(
            self.operations[operation_id], status=status, error=error,
            result_type=result[0] if result else None, result_id=result[1] if result else None)
        return self.operations[operation_id]

    async def _check(self, db: Any, user: CurrentUser, patient_id: UUID) -> None:
        if self.restricted:
            raise Forbidden(code="break-glass-required")

    async def _study(self, db: Any, user: CurrentUser, study_id: UUID) -> StudyRow:
        if study_id != self.study.id:
            raise NotFound()
        await self._check(db, user, self.study.patient_id)
        return self.study

    async def _enabled(self, db: Any) -> None:
        if self.switched_off:
            raise Conflict(code="feature-disabled")

    def parts(self, *, container: bool = True) -> ia.Parts:
        return ia.Parts(analyses=self.table, study_of=self._study, check=self._check,
                        store=self.store,  # type: ignore[arg-type]
                        jobs=ImagingJobs(self.root) if container else None, enabled=self._enabled)

    def run(self, kind: Kind = "bleed", **kw: Any) -> Operation:
        return asyncio.run(ia.create(self.db, self.parts(**kw), USER,  # type: ignore[arg-type]
                                     self.study.id, kind, self.named.append))

    def get(self, analysis_id: UUID, user: CurrentUser = USER) -> ia.Analysis:
        return asyncio.run(ia.get(self.db, self.parts(), user,  # type: ignore[arg-type]
                                  analysis_id, self.named.append))

    def only(self) -> ia.Analysis:
        (row,) = self.table.rows.values()
        return row

    def runner_finishes(self, job: UUID, result: dict[str, Any], seg: bytes | None = None) -> None:
        work, out = self.root / "work" / str(job), self.root / "out" / str(job)
        if not work.exists():
            os.rename(self.root / "in" / str(job), work)
        out.mkdir()
        if seg is not None:
            (out / "seg.dcm").write_bytes(seg)
        (out / "result.json").write_text(json.dumps({
            "jobId": str(job), "model": "cerebral_bleed", "modelVersion": "2.18.0",
            "licence": "Apache-2.0", "runtimeSeconds": 188, **result}))


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    return World(tmp_path, monkeypatch)


def test_a_run_from_the_request_to_its_result(world: World) -> None:
    operation = world.run()
    row = world.only()
    assert operation.status == "queued" and operation.kind == "ai.imaging-analysis"
    assert world.named == [world.study.patient_id] and world.db.commits == 1
    job = world.root / "in" / str(row.id)
    assert len(list((job / "series").iterdir())) == 30
    assert world.get(row.id).status == "queued"

    os.rename(job, world.root / "work" / str(row.id))
    assert world.get(row.id).status == "running"
    world.runner_finishes(row.id, {"status": "done", "volumeMl": 12.5,
                                   "segSeriesInstanceUid": "2.25.901"}, seg=build(OUTLINE))
    done = world.get(row.id)
    assert done.status == "succeeded" and not done.precomputed and done.result is not None
    assert done.result.volumes == {"bleed_volume_ml": 12.5}
    assert done.result.overlay_series_uid == "2.25.901" and world.store.stored == [build(OUTLINE)]
    ended = world.operations[operation.id]
    assert (ended.status, ended.result_type, ended.result_id) == (
        "succeeded", "imaging-analysis", row.id)
    assert not (world.root / "out" / str(row.id)).exists()
    assert world.get(row.id) == done  # stored once


@pytest.mark.parametrize(("said", "cropped"), [
    ("Public data set, CC BY 4.0; skull removed; new header", False), ("Basic profile", True)])
def test_the_crop_is_skipped_only_without_a_skull(world: World, said: str, cropped: bool) -> None:
    world.store.series_of = {"2.25.1": [{**d, "00120063": {"Value": [said]}} for d in SCAN]}
    world.run()
    job = json.loads((world.root / "in" / str(world.only().id) / "job.json").read_text())
    assert ("crop" not in job) is cropped


def test_a_result_computed_ahead_of_time_says_so(world: World) -> None:
    world.table.ahead[world.study.id, "bleed"] = READY
    operation = world.run(container=False)  # needs no container
    row = world.only()
    assert operation.status == "succeeded" and operation.result_id == row.id
    assert row.precomputed and row.result == READY and row.status == "succeeded"
    assert list((world.root / "in").iterdir()) == []
    with pytest.raises(ServiceUnavailable):  # only for its own kind
        world.run("perfusion", container=False)


def test_a_lung_result_is_only_ever_computed_ahead_of_time(world: World) -> None:
    for container in (True, False):  # never a live run, whatever this server has (D144)
        with pytest.raises(Conflict) as none:
            world.run("lung", container=container)
        assert none.value.code == "invalid-state-transition"
    assert world.table.rows == {} and world.operations == {}
    world.table.ahead[world.study.id, "lung"] = NODULES
    operation = world.run("lung", container=False)
    row = world.only()
    assert operation.status == "succeeded" and operation.result_id == row.id
    assert row.precomputed and row.status == "succeeded" and row.result == NODULES
    said = as_contract(row).model_dump(by_alias=True, exclude_none=True)
    assert said["findings"] == {"noduleCount": 1, "nodules": [
        {"number": 1, "diameterMm": 15.2, "volumeMl": 1.24}]}
    assert said["findingsCard"]["lines"][0]["text"] == "Nodule 1: 15 mm, 1.2 mL"
    assert said["precomputed"] is True


def test_the_checks_before_anything_runs(world: World) -> None:
    world.switched_off = True
    with pytest.raises(Conflict) as off:
        world.run()
    assert off.value.code == "feature-disabled"
    world.switched_off, world.restricted = False, True
    with pytest.raises(Forbidden):
        world.run()
    world.restricted = False
    with pytest.raises(ServiceUnavailable):
        world.run(container=False)
    with pytest.raises(ServiceUnavailable):
        world.run("perfusion")  # the runner didn't say it has it
    with pytest.raises(ServiceUnavailable):
        world.run("ischemic")  # type: ignore[arg-type]  # MRI: not on this container (D137)
    world.store.series_of = {"2.25.1": PERFUSION}
    with pytest.raises(Conflict) as wrong:
        world.run()
    assert wrong.value.code == "invalid-state-transition"
    world.study = replace(world.study, status="entered-in-error")
    with pytest.raises(Conflict):
        world.run()
    assert world.table.rows == {} and world.operations == {} and world.db.commits == 0


@pytest.mark.parametrize("result", [
    {"status": "failed", "error": "model-failed", "volumeMl": 0},
    {"status": "timeout", "error": "over-time-limit"}, {"status": "done"},
    {"status": "done", "volumeMl": "0"}])
def test_a_run_that_fails_is_never_no_bleed(world: World, result: dict[str, Any]) -> None:
    operation = world.run()
    world.runner_finishes(world.only().id, result)
    row = world.get(world.only().id)
    assert row.status == "failed" and row.result is not None
    assert row.result.volumes == {} and row.result.failure_reason
    ended = world.operations[operation.id]
    assert ended.status == "failed" and ended.error is not None


def test_a_finished_job_is_collected_without_a_reader(world: World) -> None:
    world.run()
    row = world.only()
    ((when, _, name, audit),) = world.armed
    assert when == ia.COLLECT_AFTER[0] and name == "imaging-analysis.collect"
    assert (audit.action, audit.category, audit.entity_type, audit.entity_id,
            audit.patient_id) == ("update", "ai", "ImagingAnalysis", row.id,
                                  world.study.patient_id)
    assert world.look() == ia.COLLECT_AFTER[0] and world.only().status == "queued"
    os.rename(world.root / "in" / str(row.id), world.root / "work" / str(row.id))
    assert world.look() == ia.COLLECT_AFTER[1] and world.only().status == "running"
    world.runner_finishes(row.id, {"status": "done", "volumeMl": 4.0})
    assert world.look() == ia.COLLECT_EVERY and world.only().status == "succeeded"
    # Stored in the look's own transaction (core commits it); the folder goes on the next look.
    assert (world.root / "out" / str(row.id)).exists()
    world.look()
    assert not (world.root / "out" / str(row.id)).exists() and world.armed == []
    assert world.get(row.id).status == "succeeded"


def test_the_looks_stop_after_a_while_and_a_reader_still_collects(world: World) -> None:
    world.run()
    row = world.only()
    world.look()
    world.table.rows[row.id] = replace(
        world.only(), requested_at=datetime.now(UTC) - ia.COLLECT_FOR - timedelta(seconds=1))
    world.look()
    assert world.armed == [] and world.only().status == "queued"
    world.runner_finishes(row.id, {"status": "done", "volumeMl": 4.0})
    assert world.get(row.id).status == "succeeded"
    assert not (world.root / "out" / str(row.id)).exists()


def test_a_look_after_a_reader_stored_it_only_clears(world: World) -> None:
    world.run()
    row = world.only()
    world.runner_finishes(row.id, {"status": "done", "volumeMl": 4.0})
    done = world.get(row.id)
    world.look()
    assert world.only() == done and world.armed == []


def test_no_look_for_a_result_computed_ahead_of_time(world: World) -> None:
    world.table.ahead[world.study.id, "bleed"] = READY
    world.run(container=False)
    assert world.armed == []


def test_a_lost_job_is_interrupted_but_not_at_once(world: World) -> None:
    world.run()
    row = world.only()
    (world.root / "in" / str(row.id)).rename(world.root / "gone")
    assert world.get(row.id).status == "queued"  # it may be a moment from being shown
    world.table.rows[row.id] = replace(row, requested_at=row.requested_at - timedelta(minutes=3))
    found = world.get(row.id)
    assert found.status == "failed" and found.result is not None
    assert found.result.failure_reason == ia.INTERRUPTED


def test_the_image_store_going_down(world: World) -> None:
    world.store.down = True
    operation = world.run()
    assert operation.status == "failed" and world.only().status == "failed"
    assert list((world.root / "in").iterdir()) == [] and world.armed == []  # nothing to look for

    world.store.down = False
    world.table.rows.clear()
    world.run()
    world.runner_finishes(world.only().id, {"status": "done", "volumeMl": 3,
                                            "segSeriesInstanceUid": "2.25.901"}, seg=build(OUTLINE))
    world.store.down = True  # the outline can't be stored: the volume stands, without it
    row = world.get(world.only().id)
    assert row.status == "succeeded" and row.result is not None
    assert row.result.volumes == {"bleed_volume_ml": 3.0}
    assert row.result.overlay_series_uid is None


@pytest.mark.parametrize("wrong", [
    replace(OUTLINE, study="2.25.555"), replace(OUTLINE, series="2.25.556"),
    replace(OUTLINE, modality="CT"), replace(OUTLINE, patient_id="ANOTHER-1"), None])
def test_an_outline_that_is_not_this_studys_never_reaches_the_store(
        world: World, wrong: Spec | None) -> None:
    world.run()
    world.runner_finishes(world.only().id, {"status": "done", "volumeMl": 3,
                                            "segSeriesInstanceUid": "2.25.901"},
                          seg=build(wrong) if wrong else b"not DICOM")
    row = world.get(world.only().id)
    assert row.status == "succeeded" and row.result is not None
    assert row.result.volumes == {"bleed_volume_ml": 3.0}
    assert row.result.overlay_series_uid is None and world.store.stored == []


def test_an_outline_never_replaces_a_series(world: World) -> None:
    world.run()
    world.store.series_of["2.25.901"] = SCAN
    world.runner_finishes(world.only().id, {"status": "done", "volumeMl": 3,
                                            "segSeriesInstanceUid": "2.25.901"},
                          seg=build(OUTLINE))
    assert world.get(world.only().id).status == "succeeded" and world.store.stored == []


def test_an_operation_that_ended_first_keeps_the_result(world: World) -> None:
    operation = world.run()
    world.operations[operation.id] = replace(operation, status="failed")  # it timed out
    world.runner_finishes(world.only().id, {"status": "done", "volumeMl": 3})
    assert world.get(world.only().id).status == "succeeded"
    assert world.operations[operation.id].status == "failed"


def test_who_may_read_and_acknowledge(world: World) -> None:
    world.table.ahead[world.study.id, "bleed"] = READY
    world.run()
    row = world.only()
    with pytest.raises(NotFound):
        world.get(row.id, replace(USER, facility_ids=frozenset({uuid4()})))
    with pytest.raises(NotFound):
        world.get(uuid4())
    world.restricted = True
    with pytest.raises(Forbidden):
        world.get(row.id)
    world.restricted = False

    def acknowledge() -> ia.Analysis:
        return asyncio.run(ia.acknowledge(world.db, world.parts(), USER,  # type: ignore[arg-type]
                                          row.id, world.named.append))

    first = acknowledge()
    assert first.acknowledged_by_id == USER.id and first.acknowledged_at is not None
    assert acknowledge() == first  # a second time changes nothing


@pytest.mark.parametrize(("series", "kind", "chosen"), [
    ({"2.25.1": SCAN}, "bleed", "2.25.1"), ({"2.25.1": SCAN}, "perfusion", None),
    ({"2.25.1": PERFUSION, "2.25.2": SCAN}, "bleed", "2.25.2"),
    ({"2.25.1": PERFUSION, "2.25.2": SCAN}, "perfusion", "2.25.1"),
    ({"2.25.1": SCAN[:12], "2.25.2": SCAN}, "bleed", "2.25.2"),
    ({"2.25.1": SCAN[:9]}, "bleed", None),
    ({"2.25.1": [{**d, "00180015": {"Value": ["CHEST"]}} for d in SCAN]}, "bleed", None),
    ({"2.25.1": [{**d, "00080060": {"Value": ["MR"]}} for d in SCAN]}, "bleed", None),
    ({"2.25.1": [{**d, "00080008": {"Value": ["ORIGINAL", "LOCALIZER"]}} for d in SCAN]},
     "bleed", None), ({}, "bleed", None)])
def test_which_series_is_read(series: dict[str, list[dict[str, Any]]], kind: Kind,
                              chosen: str | None) -> None:
    found = asyncio.run(imaging_series.choose(Store(series), STUDY_UID, kind))  # type: ignore[arg-type]
    assert (found.uid if found else None) == chosen
