"""The stroke CT analysis routes (#635 W7), with core's permissions and switch added for the tests
as #654 proposes them: each operation's success and refusal, the contract's shape, and the notice on
every answer. Synthetic data only."""

from __future__ import annotations

import importlib
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core import permissions, role_features
from app.core.config import Settings
from app.core.deps import FACILITY_A, CurrentUser, current_user, tenant_db
from app.core.routing import API_PREFIX
from app.main import create_app
from app.modules.imaging.tests.dicom_files import build

from .test_imaging_analyses import OUTLINE, READY, World

GRANTS = {"imaging-analyses:create": ("MD", "APP"), "imaging-analyses:read": ("MD", "APP", "RN")}
PATH = f"{API_PREFIX}/ai/imaging-analyses"
NOTICE = "Research use only, not for diagnosis."
Client = Callable[[str], TestClient]


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    w = World(tmp_path, monkeypatch)
    w.study = replace(w.study, facility_id=FACILITY_A)
    return w


@pytest.fixture
def audited() -> list[Any]:
    return []


@pytest.fixture
def as_user(world: World, audited: list[Any], monkeypatch: pytest.MonkeyPatch) -> Iterator[Client]:
    monkeypatch.setattr(permissions, "CATALOGUE", permissions.CATALOGUE | frozenset(GRANTS))
    for permission, roles in GRANTS.items():
        for role in roles:
            monkeypatch.setitem(permissions.ROLE_PERMISSIONS, role,
                                permissions.ROLE_PERMISSIONS[role] | {permission})
    monkeypatch.setitem(role_features.FEATURE_DEFAULTS, "imaging-analysis",
                        frozenset({"MD", "APP", "RN"}))
    from app.modules.ai import imaging_routes

    routes = importlib.reload(imaging_routes)
    app: FastAPI = create_app(Settings(environment="test", auth_mode="dev_header"))
    app.include_router(routes.router, prefix=API_PREFIX)

    async def fake_db(user: CurrentUser = Depends(current_user)) -> Any:
        return world.db

    app.dependency_overrides[tenant_db] = fake_db
    app.dependency_overrides[routes.parts] = world.parts
    app.dependency_overrides[routes.audit_patients] = lambda: (
        lambda request, ids: audited.extend(ids))

    def make(name: str) -> TestClient:
        client = TestClient(app, raise_server_exceptions=False)
        client.headers["X-Dev-User"] = name
        return client

    yield make
    app.dependency_overrides.clear()


def test_run_read_and_acknowledge(as_user: Client, world: World, audited: list[Any]) -> None:
    body = {"imagingStudyId": str(world.study.id), "kind": "bleed"}
    started = as_user("md").post(PATH, json=body)
    assert started.status_code == 202, started.text
    assert started.json()["kind"] == "ai.imaging-analysis"
    assert started.headers["Location"].endswith(f"/operations/{started.json()['id']}")
    row = world.only()
    queued = as_user("rn").get(f"{PATH}/{row.id}").json()
    assert queued["status"] == "queued" and queued["researchUseNotice"] == NOTICE
    assert not {"findings", "model", "failureReason", "overlaySeriesUid"} & set(queued)

    world.runner_finishes(row.id, {"status": "done", "volumeMl": 12.5,
                                   "segSeriesInstanceUid": "2.25.901"}, seg=build(OUTLINE))
    done = as_user("md").get(f"{PATH}/{row.id}")
    assert done.status_code == 200 and done.headers["ETag"] == '"1"'
    found = done.json()
    assert found["findings"] == {"bleedVolumeMl": 12.5} and found["precomputed"] is False
    assert found["model"] == {"name": "TotalSegmentator cerebral_bleed", "version": "2.18.0",
                              "license": "Apache-2.0"}
    assert found["overlaySeriesUid"] == "2.25.901" and found["runtimeSeconds"] == 188
    assert found["findingsCard"]["lines"] == [{"measure": "bleed-volume", "label": "Bleed volume",
                                               "valueMl": 12.5, "text": "Bleed volume: 12.5 mL"}]
    assert found["findingsCard"]["largeVesselOcclusion"] == "not-assessed"
    assert "findingsCard" not in queued
    listed = as_user("rn").get(PATH, params={"imagingStudyId": str(world.study.id)})
    assert [a["id"] for a in listed.json()["items"]] == [str(row.id)]
    assert "nextCursor" not in listed.json()

    read = as_user("md").post(f"{PATH}/{row.id}/acknowledge")
    assert read.status_code == 200 and read.json()["acknowledgedBy"]["displayName"] == "Dr. Test"
    assert set(audited) == {world.study.patient_id} and len(audited) == 5


def test_a_precomputed_and_a_failed_result(as_user: Client, world: World) -> None:
    world.table.ahead[world.study.id, "bleed"] = READY
    body = {"imagingStudyId": str(world.study.id), "kind": "bleed"}
    assert as_user("md").post(PATH, json=body).json()["status"] == "succeeded"
    found = as_user("md").get(f"{PATH}/{world.only().id}").json()
    assert found["precomputed"] is True and found["researchUseNotice"] == NOTICE
    world.table.ahead.clear()
    world.table.rows.clear()
    as_user("md").post(PATH, json=body)
    world.runner_finishes(world.only().id, {"status": "failed", "error": "model-failed"})
    failed = as_user("md").get(f"{PATH}/{world.only().id}").json()
    assert failed["status"] == "failed" and failed["failureReason"]
    assert "findings" not in failed and "findingsCard" not in failed
    mri = {**body, "kind": "ischemic"}  # accepted, and 503 until DeepISLES is wired (D137)
    assert as_user("md").post(PATH, json=mri).status_code == 503


def test_who_may_not(as_user: Client, world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    body = {"imagingStudyId": str(world.study.id), "kind": "bleed"}
    world.table.ahead[world.study.id, "bleed"] = READY
    as_user("md").post(PATH, json=body)
    one = f"{PATH}/{world.only().id}"
    for user in ("rn", "ma", "fd"):  # RN reads only
        assert as_user(user).post(PATH, json=body).status_code == 403
        assert as_user(user).post(f"{one}/acknowledge").status_code == 403
    for user in ("ma", "fd", "bil"):
        assert as_user(user).get(one).status_code == 403
        assert as_user(user).get(PATH, params={"imagingStudyId": str(world.study.id)}
                                 ).status_code == 403
    for wrong in ({"kind": "bleed"}, {**body, "kind": "tumor"}, {**body, "more": 1}):
        assert as_user("md").post(PATH, json=wrong).status_code == 422
    assert as_user("md").get(PATH).status_code == 422
    assert as_user("md").get(f"{PATH}/{uuid4()}").status_code == 404
    assert as_user("md").post(PATH, json={**body, "imagingStudyId": str(uuid4())}
                              ).status_code == 404
    world.restricted = True
    refused = as_user("md").get(one)
    assert refused.status_code == 403 and refused.json()["code"] == "break-glass-required"


def test_a_role_switched_off(as_user: Client, world: World, monkeypatch: pytest.MonkeyPatch
                             ) -> None:
    monkeypatch.setitem(role_features.FEATURE_DEFAULTS, "imaging-analysis", frozenset({"APP"}))
    refused = as_user("md").get(PATH, params={"imagingStudyId": str(world.study.id)})
    assert refused.status_code == 403 and refused.json()["code"] == "permission-denied"
