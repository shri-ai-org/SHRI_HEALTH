"""Demo-only password help against the real schema, as shri_app (D123): the requests' audit
rows (with and without a clinic), and the administrator's list, approve and decline with
their audit rows, idempotent replays and 409s. Keycloak is a fake (no network); the requests
themselves live in the stand-in store until Anand's table exists.

Needs TEST_DATABASE_URL, migrated to head (app/db/tests/conftest.py). Skipped otherwise.
Synthetic staff only.
"""

import json
import os
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.core import password_help as help_
from app.core.config import Settings
from app.core.crypto import FieldCrypto
from app.core.deps import CurrentUser, current_user
from app.core.errors import ServiceUnavailable
from app.core.password_help_keycloak import Account
from app.db.tests import builders as b
from app.db.tests.conftest import (  # noqa: F401  (fixtures)
    SKIP_WITHOUT_DATABASE,
    TEST_DATABASE_URL,
    admin_engine,
    app_engine,
    db,
    make_tenant,
    open_session,
    switch_to_role,
    tenant,
)
from app.main import create_app

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

ORIGIN = "https://staff.example.test"
FORM, STATUS = "/api/v1/auth/password-help", "/api/v1/auth/password-help/status"
LIST = "/api/v1/password-reset-requests"
FACILITY = UUID("fa000000-0000-4000-8000-0000000000f1")
LOGIN, STRANGER = "rowan318.halvorsen64", "nobody.at.all"  # fictional


class FakeDirectory:
    def __init__(self) -> None:
        self.accounts: dict[str, Account] = {}
        self.sent: list[tuple[str, str]] = []
        self.refuse = False

    async def find(self, realm: str, kind: str, login: str) -> Account | None:
        return self.accounts.get(login)

    async def display_name(self, realm: str, subject: str) -> str | None:
        return "Rowan318 Halvorsen64"

    async def send_reset_email(self, realm: str, subject: str) -> None:
        if self.refuse:
            raise ServiceUnavailable("Keycloak is unavailable")
        self.sent.append((realm, subject))

    async def aclose(self) -> None:
        return None


def _fake_transit(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    if request.url.path.endswith("/encrypt/shri-fields"):
        return httpx.Response(200, json={"data": {"ciphertext": f"vault:v1:{body['plaintext']}"}})
    return httpx.Response(200, json={"data": {
        "plaintext": body["ciphertext"].removeprefix("vault:v1:")}})


@pytest.fixture
def staff(db: Session, tenant: UUID) -> dict[str, Any]:  # noqa: F811
    admin = b.practitioner(db, "Okonkwo77", "Ines12")["user"]
    member = b.practitioner(db, "Halvorsen64", "Rowan318")["user"]
    db.commit()
    return {"tenant": tenant, "admin": admin.id, "member_subject": member.keycloak_subject}


@pytest.fixture
def setup(staff: dict[str, Any]) -> Iterator[tuple[TestClient, FakeDirectory, dict[str, Any]]]:
    app = create_app(Settings(environment="test", auth_mode="dev_header", shri_demo=True,
                              password_help=True, allowed_origins=[ORIGIN],
                              database_url=TEST_DATABASE_URL))
    switch_to_role(app.state.db.engine.sync_engine, "shri_app")
    directory = FakeDirectory()
    directory.accounts[LOGIN] = Account("staff", staff["member_subject"], staff["tenant"])
    setattr(app.state, help_.DIRECTORY, directory)
    signed_in = {"user": CurrentUser(id=staff["admin"], organization_id=staff["tenant"],
                                     roles=frozenset({"ADM"}),
                                     facility_ids=frozenset({FACILITY}),
                                     display_name="Ines12 Okonkwo77")}
    app.dependency_overrides[current_user] = lambda: signed_in["user"]
    if not os.environ.get("OPENBAO_TRANSIT_ADDR"):  # no OpenBao on this machine
        app.state.crypto = FieldCrypto(
            Settings(environment="test", openbao_transit_addr="http://bao.test:8200",
                     openbao_transit_token=SecretStr("fake")),
            transport=httpx.MockTransport(_fake_transit))
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c, directory, signed_in
        assert c.portal is not None
        c.portal.call(app.state.db.dispose)


def _ask(client: TestClient, login: str) -> str:
    response = client.post(FORM, headers={"Origin": ORIGIN, "Idempotency-Key": str(uuid4())},
                           json={"login": login})
    assert response.status_code == 200, response.text
    token: str = response.json()["statusToken"]
    return token


def _status(client: TestClient, token: str) -> str:
    response = client.post(STATUS, headers={"Origin": ORIGIN}, json={"statusToken": token})
    status: str = response.json()["status"]
    return status


def _rows(admin: Engine, where: str, value: Any) -> list[Any]:
    with admin.connect() as c:
        return list(c.execute(text(
            "SELECT tenant_id, actor_type, actor_user_id, action, outcome, category, entity_type, "
            f"entity_id, patient_id, reason, user_agent FROM audit.audit_event WHERE {where} "
            "ORDER BY id"), {"v": value}))


def _post(client: TestClient, path: str, body: Any = None, key: str | None = None) -> Any:
    return client.post(path, headers={"Idempotency-Key": key or str(uuid4())}, json=body)


def test_requests_are_audited_with_and_without_a_clinic_and_never_the_login(
        setup: Any, admin_engine: Engine) -> None:  # noqa: F811
    client, _directory, _ = setup
    tokens = [_ask(client, LOGIN), _ask(client, STRANGER)]
    store = getattr(client.app.state, help_.STORE)
    ids = {r.keycloak_subject is not None: str(r.id) for r in store._rows.values()}
    [known] = _rows(admin_engine, "entity_id = :v", ids[True])
    [unknown] = _rows(admin_engine, "entity_id = :v", ids[False])
    assert known.tenant_id is not None and unknown.tenant_id is None
    assert (known.action, known.outcome, known.reason) == (
        "create", "success", "password-help-requested:staff")
    assert (unknown.action, unknown.outcome, unknown.reason) == (
        "access-denied", "denied", "password-help-no-account:staff")
    for row in (known, unknown):
        assert (row.actor_type, row.category) == ("anonymous", "security")
        flat = " ".join(str(v) for v in row)
        for secret in (LOGIN, STRANGER, *tokens):
            assert secret not in flat


def test_adm_lists_approves_and_the_requester_sees_it(
        setup: Any, staff: dict[str, Any], admin_engine: Engine) -> None:  # noqa: F811
    client, directory, _ = setup
    token = _ask(client, LOGIN)
    _ask(client, STRANGER)  # never listed
    listed = client.get(LIST)
    assert listed.status_code == 200, listed.text
    [item] = listed.json()["items"]
    assert item["status"] == "pending" and item["realm"] == "staff"
    assert item["requestedWith"] == {"kind": "username", "display": LOGIN}
    assert item["accountDisplayName"] == "Rowan318 Halvorsen64"
    assert "statusToken" not in json.dumps(listed.json())
    assert client.get(LIST, params={"status": "approved"}).json()["items"] == []

    key = str(uuid4())
    approved = _post(client, f"{LIST}/{item['id']}/approve", key=key)
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["status"] == "approved"
    assert body["decidedBy"] == {"id": str(staff["admin"]), "displayName": "Ines12 Okonkwo77"}
    assert directory.sent == [("staff", staff["member_subject"])]
    replay = _post(client, f"{LIST}/{item['id']}/approve", key=key)
    assert replay.status_code == 200 and replay.json() == body
    assert directory.sent == [("staff", staff["member_subject"])]  # sent once
    assert _status(client, token) == "approved"

    again = _post(client, f"{LIST}/{item['id']}/approve")
    assert again.status_code == 409 and again.json()["code"] == "invalid-state-transition"
    assert again.json()["currentState"] == "approved"
    declined = _post(client, f"{LIST}/{item['id']}/decline", {"reasonCode": "other"})
    assert declined.status_code == 409 and declined.json()["currentState"] == "approved"

    rows = _rows(admin_engine, "entity_type = 'password-reset-requests' AND tenant_id = :v",
                 staff["tenant"])
    decisions = [r for r in rows if r.actor_type == "user"]
    assert [(r.action, r.category, r.reason) for r in decisions] == [
        ("read", "security", None), ("read", "security", None),
        ("update", "security", "password-help-approved")]
    assert all(LOGIN not in " ".join(str(v) for v in r) for r in rows)


@pytest.mark.parametrize("reason", ["identity-not-confirmed", "not-requested-by-user",
                                    "duplicate", "other"])
def test_adm_declines_with_a_fixed_reason(setup: Any, admin_engine: Engine,  # noqa: F811
                                          reason: str) -> None:
    client, directory, _ = setup
    token = _ask(client, LOGIN)
    [item] = client.get(LIST).json()["items"]
    declined = _post(client, f"{LIST}/{item['id']}/decline", {"reasonCode": reason})
    assert declined.status_code == 200, declined.text
    assert declined.json()["status"] == "declined"
    assert declined.json()["declineReasonCode"] == reason
    assert directory.sent == [] and _status(client, token) == "declined"
    [row] = [r for r in _rows(admin_engine, "entity_id = :v", item["id"])
             if r.actor_type == "user"]
    assert row.reason == f"password-help-declined:{reason}"


def test_a_decline_reason_off_the_list_is_a_validation_failure(setup: Any) -> None:
    client, _directory, _ = setup
    _ask(client, LOGIN)
    [item] = client.get(LIST).json()["items"]
    for body in ({}, {"reasonCode": "because"}, {"reasonCode": "other", "note": "x"}):
        response = _post(client, f"{LIST}/{item['id']}/decline", body)
        assert response.status_code == 422 and response.json()["code"] == "validation-failed"


def test_keycloak_refusing_the_email_leaves_the_request_pending(setup: Any) -> None:
    client, directory, _ = setup
    token = _ask(client, LOGIN)
    [item] = client.get(LIST).json()["items"]
    directory.refuse = True
    refused = _post(client, f"{LIST}/{item['id']}/approve")
    assert refused.status_code == 503 and refused.json()["code"] == "service-unavailable"
    assert _status(client, token) == "waiting"


def test_another_clinics_request_or_an_unknown_one_is_404(
        setup: Any, admin_engine: Engine, app_engine: Engine) -> None:  # noqa: F811
    client, directory, signed_in = setup
    _ask(client, LOGIN)
    [item] = client.get(LIST).json()["items"]
    unknown = _post(client, f"{LIST}/{uuid4()}/approve")
    assert unknown.status_code == 404 and unknown.json()["code"] == "not-found"
    # The same request, seen by an ADM of another clinic.
    other = make_tenant(admin_engine)
    s = open_session(app_engine, other)
    try:
        other_admin = b.practitioner(s, "Achterberg9", "Noor55")["user"].id
        s.commit()
    finally:
        conn = s.bind
        s.close()
        conn.close()  # type: ignore[union-attr]
    signed_in["user"] = CurrentUser(
        id=other_admin, organization_id=other, roles=frozenset({"ADM"}),
        facility_ids=frozenset({FACILITY}), display_name="Noor55 Achterberg9")
    response = _post(client, f"{LIST}/{item['id']}/approve")
    assert response.status_code == 404 and response.json()["code"] == "not-found"
    assert client.get(LIST).json()["items"] == [] and directory.sent == []
