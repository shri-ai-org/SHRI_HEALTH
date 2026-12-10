"""The to-do note routes (listTodoNotes, createTodoNote, updateTodoNote; D128) against a live
database, as shri_app, with nothing replaced but the sign-in: core's tenant_db (row-level
security, the user the owner_only policy reads, audit) and the real storage of
migration 0037. Two users of one clinic and a user of another clinic. Runs where
``TEST_DATABASE_URL`` is set. Every note is synthetic.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.deps import DEV_USER_HEADER, CurrentUser, current_user
from app.db.tests import builders as b
from app.db.tests.audit_coverage import audit_problems, audit_rows
from app.db.tests.conftest import (
    TEST_DATABASE_URL,
    make_tenant,
    open_session,
    switch_to_role,
    sync_url,
)
from app.main import create_app

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]
URL = "/api/v1/me/todo-notes"
PATCH = {"Content-Type": "application/merge-patch+json"}


@pytest.fixture
def engines() -> Iterator[tuple[Engine, Engine]]:
    admin = create_engine(sync_url(), poolclass=NullPool)
    app_engine = create_engine(sync_url(), poolclass=NullPool)
    switch_to_role(app_engine, "shri_app")
    yield admin, app_engine
    admin.dispose()
    app_engine.dispose()


def _second_user(admin: Engine, tenant: UUID) -> UUID:
    """Another staff user of the clinic (synthetic)."""
    user = uuid.uuid4()
    with admin.begin() as c:
        c.execute(text("INSERT INTO admin.app_user (id, tenant_id, keycloak_subject, username, "
                       "display_name) VALUES (:i, :t, :k, :u, 'Test User402')"),
                  {"i": user, "t": tenant, "k": str(uuid.uuid4()), "u": f"user-{user.hex[:10]}"})
    return user


def _clinic(admin: Engine, app_engine: Engine) -> dict[str, Any]:
    tenant = make_tenant(admin)
    db = open_session(app_engine, tenant)
    ctx = b.practice(db)
    db.commit()
    out = {"tenant": tenant, "user": ctx["user"].id, "facility": ctx["facility"].id}
    conn = db.bind
    db.close()
    conn.close()  # type: ignore[union-attr]
    out["other"] = _second_user(admin, tenant)
    return out


@pytest.fixture
def clinics(engines: tuple[Engine, Engine]) -> dict[str, dict[str, Any]]:
    admin, app_engine = engines
    return {"a": _clinic(admin, app_engine), "b": _clinic(admin, app_engine)}


def _as(clinic: dict[str, Any], user: UUID, roles: set[str]) -> CurrentUser:
    return CurrentUser(id=user, organization_id=clinic["tenant"], roles=frozenset(roles),
                       facility_ids=frozenset({clinic["facility"]}),
                       display_name="Live test user")


@pytest.fixture
def client(clinics: dict[str, dict[str, Any]]) -> Iterator[Any]:
    a, other = clinics["a"], clinics["b"]
    users = {"md": _as(a, a["user"], {"MD"}), "rn": _as(a, a["other"], {"RN"}),
             "adm": _as(a, a["other"], {"ADM"}), "dsp": _as(a, a["other"], {"DSP"}),
             "md-b": _as(other, other["user"], {"MD"})}
    app: FastAPI = create_app(Settings(environment="test", auth_mode="dev_header",
                                       database_url=TEST_DATABASE_URL))
    switch_to_role(app.state.db.engine.sync_engine, "shri_app")

    def signed_in(request: Request) -> CurrentUser:
        return users[request.headers[DEV_USER_HEADER]]

    app.dependency_overrides[current_user] = signed_in
    with TestClient(app, raise_server_exceptions=False) as test_client:
        def as_user(name: str) -> TestClient:
            test_client.headers[DEV_USER_HEADER] = name
            return test_client
        yield as_user
        assert test_client.portal is not None
        test_client.portal.call(app.state.db.dispose)


def test_add_change_and_tick_off_audited(client: Any, clinics: dict[str, Any],
                                         engines: tuple[Engine, Engine]) -> None:
    admin, tenant = engines[0], clinics["a"]["tenant"]
    created = client("md").post(URL, json={"text": "Call the lab", "dueDate": "2026-12-02"})
    assert created.status_code == 201, created.text
    note = created.json()
    assert note["version"] == 'W/"1"' and created.headers["ETag"] == '"1"'
    assert audit_problems(admin, created, "createTodoNote", tenant=tenant) == []

    listed = client("md").get(URL)
    assert listed.status_code == 200, listed.text
    assert [n["id"] for n in listed.json()["items"]] == [note["id"]]
    assert audit_rows(admin, listed) == []                # x-audit category none

    done = client("md").patch(f"{URL}/{note['id']}", json={"done": True},
                              headers={**PATCH, "If-Match": note["version"]})
    assert done.status_code == 200, done.text
    assert done.json()["done"] is True and done.headers["ETag"] == '"2"'
    assert audit_problems(admin, done, "updateTodoNote", tenant=tenant) == []
    assert client("md").get(URL).json()["items"] == []
    assert len(client("md").get(URL, params={"done": "true"}).json()["items"]) == 1

    stale = client("md").patch(f"{URL}/{note['id']}", json={"done": False},
                               headers={**PATCH, "If-Match": '"1"'})
    assert stale.status_code == 412 and stale.headers["ETag"] == '"2"'
    assert audit_rows(admin, stale) == []                 # a refusal writes no change row


def test_only_the_owner_sees_or_changes_a_note(client: Any) -> None:
    note = client("md").post(URL, json={"text": "Call the lab"}).json()
    for other in ("rn", "adm", "md-b"):                   # same clinic, an ADM, another clinic
        assert client(other).get(URL).json()["items"] == []
        changed = client(other).patch(f"{URL}/{note['id']}", json={"done": True},
                                      headers={**PATCH, "If-Match": '"1"'})
        assert changed.status_code == 404, (other, changed.text)
    assert client("md").get(URL).json()["items"][0]["done"] is False


def test_a_blank_note_is_refused(client: Any) -> None:
    refused = client("md").post(URL, json={"text": "   "})
    assert refused.status_code == 422, refused.text
    assert [e["pointer"] for e in refused.json()["errors"]] == ["/text"]


def test_a_role_without_the_inbox_is_refused(client: Any) -> None:
    assert client("dsp").get(URL).status_code == 403
    assert client("dsp").post(URL, json={"text": "Call the lab"}).status_code == 403
