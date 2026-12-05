"""searchPatientsByHistory through the real API on the demo seed (D125), with Anand's database
search (#512/#529) and the clinic's real switch: the demo doctor finds Robert Miller by type 2
diabetes (ICD-10-CM E11 with its descendants), the restricted chart is never in the page or the
count, and the search writes its ``phi-read`` row with the patients returned.

Skipped until #512/#529 put ``app.db.history_search`` on main and AIFeature has
``history-search`` (Anand's migration 0037, #514); core's permission row is stood in for until it
lands. Seeded at the demo's reset time, never at clock time. Synthetic data only."""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.core import permissions, role_features
from app.core.config import Settings
from app.core.deps import DEV_USER_HEADER, DEV_USERS
from app.core.routing import API_PREFIX
from app.db.models.enums import AIFeature
from app.db.seed import demo
from app.db.seed.starter import sid
from app.db.tests.conftest import TEST_DATABASE_URL, admin_engine  # noqa: F401
from app.db.tests.test_code_search import loaded  # noqa: F401
from app.db.tests.test_seed_demo import RESET_AT, migrator_engine  # noqa: F401
from app.db.tests.test_seed_history import _load
from app.main import create_app

from ..history_search_repository import helper_available

PERMISSION = "patients:history-search"
READY = helper_available() and "history-search" in {f.value for f in AIFeature}

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
    pytest.mark.skipif(not READY, reason=(
        "waits for Anand's database search (app.db.history_search, #512/#529) and AIFeature "
        "history-search (migration 0037, #514)")),
]


@pytest.fixture
def seeded(migrator_engine: Engine, monkeypatch: pytest.MonkeyPatch  # noqa: F811
           ) -> Iterator[None]:
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db, RESET_AT)
    _load()
    yield


@pytest.fixture
def client(seeded: None, loaded: None,  # noqa: F811
           monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    if not permissions.is_known_permission(PERMISSION):
        monkeypatch.setattr(permissions, "CATALOGUE", permissions.CATALOGUE | {PERMISSION})
        monkeypatch.setitem(permissions.ROLE_PERMISSIONS, "MD",
                            permissions.ROLE_PERMISSIONS["MD"] | {PERMISSION})
    monkeypatch.setenv("SHRI_AI_ON_BY_DEFAULT", "true")           # a demo server (D118)
    role_features.reset_limits()
    app = create_app(Settings(environment="test", auth_mode="dev_header",
                              database_url=TEST_DATABASE_URL))
    module = importlib.import_module("app.modules.patients.history_search_api")
    app.include_router(module.router, prefix=API_PREFIX)
    with TestClient(app) as test_client:
        test_client.headers[DEV_USER_HEADER] = "md"
        yield test_client
        assert test_client.portal is not None
        test_client.portal.call(app.state.db.dispose)


def test_the_demo_doctor_finds_robert_by_diabetes(client: TestClient,
                                                  admin_engine: Engine) -> None:  # noqa: F811
    robert, david = sid(demo.PATIENT, 2), sid(demo.PATIENT, 6)
    found = client.post("/api/v1/patients/history-search", json={
        "filter": {"conditions": [{"code": "E11", "includeDescendants": True}]}})
    assert found.status_code == 200, found.text
    page: dict[str, Any] = found.json()
    ids = [i["id"] for i in page["items"]]
    assert str(robert) in ids and str(david) not in ids
    assert page["count"] == len(ids) <= 50
    with admin_engine.connect() as c:
        row = c.execute(text(
            "SELECT category, reason FROM audit.audit_event WHERE actor_user_id = :u "
            "AND patient_id = :p ORDER BY id DESC LIMIT 1"),
            {"u": DEV_USERS["md"].id, "p": robert}).one()
    assert row.category == "phi-read" and '"code":"E11"' in row.reason
