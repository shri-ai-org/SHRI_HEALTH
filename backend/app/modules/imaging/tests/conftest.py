"""Fixtures for the imaging API tests: the app with the imaging routes and in-memory fakes
(fakes.py) in place of the repository, the chart check, the file service, the chart reader and
Orthanc (the real httpx client against a fake Orthanc).

**What core doesn't have yet** is added here, for these tests only, exactly as asked of Thulasi on
#85: the permissions `imaging-studies:read` (MD, APP, RN, MA), `imaging-studies:import` (FD, MA,
RN, MD, APP) and `imaging-studies:entered-in-error` (MD, APP), and the problem codes
`patient-mismatch` and `duplicate-study` (409). Remove this once core has them.
Synthetic data only."""

from __future__ import annotations

import importlib
import uuid
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import UTC, datetime
from types import ModuleType
from typing import Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core import errors, permissions
from app.core.config import Settings
from app.core.deps import CurrentUser, current_user, tenant_db
from app.core.long_running import Operation
from app.core.routing import API_PREFIX
from app.main import create_app

from .. import service
from . import fakes

PENDING_PERMISSIONS = {
    "imaging-studies:read": ("MD", "APP", "RN", "MA"),
    "imaging-studies:import": ("FD", "MA", "RN", "MD", "APP"),
    "imaging-studies:entered-in-error": ("MD", "APP"),
}
PENDING_CODES = {"patient-mismatch": errors.ProblemType(409, "Images name a different patient"),
                 "duplicate-study": errors.ProblemType(409, "Study already on file")}


@pytest.fixture
def pending_core(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(permissions, "CATALOGUE",
                        permissions.CATALOGUE | frozenset(PENDING_PERMISSIONS))
    for permission, roles in PENDING_PERMISSIONS.items():
        for role in roles:
            monkeypatch.setitem(permissions.ROLE_PERMISSIONS, role,
                                permissions.ROLE_PERMISSIONS[role] | {permission})
    for code, kind in PENDING_CODES.items():
        monkeypatch.setitem(errors.CATALOGUE, code, kind)


@pytest.fixture
def routes(pending_core: None) -> ModuleType:
    """routes.py, imported once core knows the permissions (require() checks at import)."""
    from .. import routes as module

    return importlib.reload(module)


@pytest.fixture
def world() -> fakes.World:
    return fakes.World()


@pytest.fixture
def fake_repo(world: fakes.World) -> fakes.FakeRepository:
    return fakes.FakeRepository(world)


@pytest.fixture
def fake_app(routes: ModuleType, world: fakes.World, fake_repo: fakes.FakeRepository
             ) -> Iterator[FastAPI]:
    application = create_app(Settings(environment="test", auth_mode="dev_header"))
    application.include_router(routes.router, prefix=API_PREFIX)

    async def fake_db(user: CurrentUser = Depends(current_user)) -> fakes.FakeSession:
        return fakes.FakeSession(user.organization_id)

    store = fakes.image_store(world)
    application.dependency_overrides[tenant_db] = fake_db
    application.dependency_overrides[routes.repository] = lambda: fake_repo
    application.dependency_overrides[routes.chart_check] = lambda: world.chart_check
    application.dependency_overrides[routes.image_store] = lambda: store
    application.dependency_overrides[routes.file_source] = lambda: fakes.FakeFiles(world)
    application.dependency_overrides[routes.chart_reader] = lambda: fakes.FakeCharts(world)
    application.dependency_overrides[routes.auditor] = lambda: world.auditor()
    yield application
    application.dependency_overrides.clear()


@pytest.fixture
def as_user(fake_app: FastAPI) -> Callable[[str], TestClient]:
    def make(name: str) -> TestClient:
        c = TestClient(fake_app, raise_server_exceptions=False)
        c.headers["X-Dev-User"] = name
        return c
    return make


@pytest.fixture
def operations(monkeypatch: pytest.MonkeyPatch) -> list[Operation]:
    """Core's operations table, replaced: the import's operation as it would be written."""
    made: list[Operation] = []

    async def create(db: Any, kind: str, **_: Any) -> Operation:
        now = datetime.now(UTC)
        operation = Operation(id=uuid.uuid4(), kind=kind, status="queued",
                              created_by_user_id=uuid.uuid4(), created_at=now, updated_at=now)
        made.append(operation)
        return operation

    async def finish(db: Any, operation_id: Any, status: str, **values: Any) -> Operation:
        found = next(o for o in made if o.id == operation_id)
        result = values.get("result")
        done = replace(found, status=status, completed_at=datetime.now(UTC),
                       result_type=result[0] if result else None,
                       result_id=result[1] if result else None, error=values.get("error"))
        made.append(done)
        return done

    monkeypatch.setattr(service, "create_operation", create)
    monkeypatch.setattr(service, "finish_operation", finish)
    return made
