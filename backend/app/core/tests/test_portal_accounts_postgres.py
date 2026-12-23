"""Staff actions on a portal account against the real schema, as shri_app (ADR-0013 §2, D92):
disable, enable and reset factors; the sessions they end, the realm calls, the audit rows, and the
refusals (permission, state, other clinic, merged chart, realm down). The patient realm is a fake
(httpx.MockTransport). Needs TEST_DATABASE_URL; skipped otherwise. Synthetic data only."""

import json
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.core import portal_sign_in as portal
from app.core.deps import CurrentUser, current_user
from app.core.routing import API_PREFIX
from app.core.tests.test_portal_sign_in_postgres import FakeRealm, _app
from app.db.models import MAPPERS as M
from app.db.tests import builders as b
from app.db.tests.conftest import (  # noqa: F401  (fixtures)
    SKIP_WITHOUT_DATABASE,
    admin_engine,
    app_engine,
    db,
    make_tenant,
    open_session,
    tenant,
)

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

FACILITY = UUID("fa000000-0000-4000-8000-0000000000f2")
REASON = "Synthetic test: the patient asked to close the account"


class Realm(FakeRealm):
    """FakeRealm plus the calls these actions make: enable or disable a user, its credentials,
    its required actions, and sign-out."""

    def __init__(self) -> None:
        super().__init__()
        self.enabled: dict[str, bool] = {}
        self.signed_out: list[str] = []
        self.credentials = [{"id": "cred-password", "type": "password"},
                            {"id": "cred-otp", "type": "otp"},
                            {"id": "cred-codes", "type": "recovery-authn-codes"}]
        self.required: list[str] = []
        self.down = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        if self.down and "/admin/" in path:
            return httpx.Response(503)
        if "/admin/realms/shri-patients/users/" in path:
            rest = path.split("/admin/realms/shri-patients/users/", 1)[1].split("/")
            user = rest[0]
            if rest[1:] == ["logout"] and method == "POST":
                self.signed_out.append(user)
                return httpx.Response(204)
            if rest[1:] == ["credentials"] and method == "GET":
                return httpx.Response(200, json=self.credentials)
            if len(rest) == 3 and rest[1] == "credentials" and method == "DELETE":
                self.credentials = [c for c in self.credentials if c["id"] != rest[2]]
                return httpx.Response(204)
            if len(rest) == 1 and method == "GET":
                return httpx.Response(200, json={"id": user, "requiredActions": self.required})
            if len(rest) == 1 and method == "PUT":
                body = json.loads(request.content)
                if "enabled" in body:
                    self.enabled[user] = body["enabled"]
                if "requiredActions" in body:
                    self.required = body["requiredActions"]
                return httpx.Response(204)
        return super().__call__(request)


@pytest.fixture
def realm() -> Realm:
    return Realm()


@pytest.fixture
def chart(db: Session, tenant: UUID) -> dict[str, Any]:  # noqa: F811
    staff = b.practitioner(db, "Halvorsen64", "Rowan318")["user"]
    patient = b.patient(db, "Lindgren118", "Kaia401")
    other = b.patient(db, "Okonkwo77", "Ines12")
    db.commit()
    return {"tenant": tenant, "staff": staff.id, "patient": patient.id, "other": other.id}


@pytest.fixture
def as_role(chart: dict[str, Any]) -> dict[str, str]:
    return {"role": "ADM"}


@pytest.fixture
def client(realm: Realm, chart: dict[str, Any], as_role: dict[str, str]) -> Iterator[TestClient]:
    app = _app(realm)
    app.dependency_overrides[current_user] = lambda: CurrentUser(
        id=chart["staff"], organization_id=chart["tenant"], roles=frozenset({as_role["role"]}),
        facility_ids=frozenset({FACILITY}), display_name="Rowan318 Halvorsen64")
    with TestClient(app, base_url="https://testserver", raise_server_exceptions=False) as c:
        yield c


def _url(patient: UUID, action: str) -> str:
    return f"{API_PREFIX}/patients/{patient}/portal-account/{action}"


def _account(admin: Engine, chart: dict[str, Any], status: str = "active",
             keycloak: bool = True) -> dict[str, Any]:
    """An account in the given state, with one live portal session."""
    account, user = uuid4(), (str(uuid4()) if keycloak else None)
    extra = {"active": ("now()", "NULL", "NULL"), "pending-setup": ("NULL", "NULL", "NULL"),
             "disabled": ("now()", "now()", "'Synthetic test'")}[status]
    with admin.begin() as c:
        c.execute(text(
            "INSERT INTO admin.portal_account (id, tenant_id, keycloak_user_id, sign_in_method, "
            "patient_id, status, enrolled_at, disabled_at, disabled_reason) VALUES (:i, :t, :k, "
            f":m, :p, :s, {extra[0]}, {extra[1]}, {extra[2]})"),  # noqa: S608 (fixed fragments)
            {"i": account, "t": chart["tenant"], "k": user, "p": chart["patient"], "s": status,
             "m": "keycloak" if keycloak else "demo-phone"})
        token = "'vault:v1:synthetic'" if keycloak else "NULL"  # demo-phone: none (0027)
        c.execute(text(
            "INSERT INTO admin.portal_session (id, tenant_id, account_id, patient_id, token_hash, "
            "sign_in_method, keycloak_access_token_enc, keycloak_refresh_token_enc, "
            f"idle_expires_at, expires_at) VALUES (:i, :t, :a, :p, :h, :m, {token}, {token}, "
            "now() + interval '15 minutes', now() + interval '12 hours')"),  # noqa: S608 (fixed)
            {"i": uuid4(), "t": chart["tenant"], "a": account, "p": chart["patient"],
             "h": uuid4().hex + uuid4().hex, "m": "keycloak" if keycloak else "demo-phone"})
    return {"id": account, "user": user}


def _row(admin: Engine, account: UUID) -> Any:
    with admin.connect() as c:
        return c.execute(text(
            "SELECT status, disabled_at, disabled_reason, factors_reset_at, "
            "(SELECT count(*) FROM admin.portal_session s WHERE s.account_id = a.id "
            " AND s.revoked_at IS NULL) AS live FROM admin.portal_account a WHERE id = :i"),
            {"i": account}).one()


def _audit(admin: Engine, tenant_id: UUID) -> list[Any]:
    with admin.connect() as c:
        return list(c.execute(text(
            "SELECT action, outcome, category, patient_id, reason FROM audit.audit_event "
            "WHERE tenant_id = :t AND category = 'security' ORDER BY id"), {"t": tenant_id}))


# ---------------------------------------------------------------------------- disable
def test_disable_ends_every_session_and_disables_the_realm_user(
        client: TestClient, realm: Realm, chart: dict[str, Any],
        admin_engine: Engine) -> None:  # noqa: F811
    account = _account(admin_engine, chart)

    r = client.post(_url(chart["patient"], "disable"), json={"reason": REASON})

    assert r.status_code == 200, r.text
    assert r.json()["status"] == "disabled" and r.json()["patientId"] == str(chart["patient"])
    assert "disabledAt" in r.json() and "email" not in r.json()
    row = _row(admin_engine, account["id"])
    assert (row.status, row.disabled_reason, row.live) == ("disabled", REASON, 0)
    assert realm.enabled == {account["user"]: False} and realm.signed_out == [account["user"]]
    (audit,) = _audit(admin_engine, chart["tenant"])
    assert (audit.action, audit.outcome, audit.patient_id) == ("update", "success",
                                                              chart["patient"])
    assert audit.reason == f"portal account disabled: {REASON}"


def test_a_demo_phone_account_is_disabled_without_the_realm(
        client: TestClient, realm: Realm, chart: dict[str, Any],
        admin_engine: Engine) -> None:  # noqa: F811
    account = _account(admin_engine, chart, keycloak=False)

    assert client.post(_url(chart["patient"], "disable"), json={"reason": REASON}).status_code \
        == 200
    assert _row(admin_engine, account["id"]).live == 0 and realm.admin_calls == []


@pytest.mark.parametrize("as_role", [{"role": "FD"}, {"role": "MD"}], indirect=False)
def test_only_adm_disables_or_enables(client: TestClient, chart: dict[str, Any],
                                      admin_engine: Engine, as_role: dict[str, str]) -> None:  # noqa: F811
    account = _account(admin_engine, chart)

    for action in ("disable", "enable"):
        r = client.post(_url(chart["patient"], action), json={"reason": REASON})
        assert (r.status_code, r.json()["code"]) == (403, "permission-denied")
    assert _row(admin_engine, account["id"]).status == "active"


def test_a_disabled_account_is_409_with_its_state(client: TestClient, chart: dict[str, Any],
                                                   admin_engine: Engine) -> None:  # noqa: F811
    _account(admin_engine, chart, status="disabled")

    r = client.post(_url(chart["patient"], "disable"), json={"reason": REASON})

    assert (r.status_code, r.json()["code"]) == (409, "invalid-state-transition")
    assert r.json()["currentState"] == "disabled"


def test_no_account_is_409_none(client: TestClient, chart: dict[str, Any]) -> None:
    r = client.post(_url(chart["patient"], "disable"), json={"reason": REASON})

    assert (r.status_code, r.json()["currentState"]) == (409, "none")


@pytest.mark.parametrize("body", [{}, {"reason": ""}, {"reason": "   "}, {"reason": "x" * 501},
                                  {"reason": REASON, "extra": 1}])
def test_a_missing_or_bad_reason_is_422(client: TestClient, chart: dict[str, Any],
                                        admin_engine: Engine, body: dict[str, Any]) -> None:  # noqa: F811
    account = _account(admin_engine, chart)

    r = client.post(_url(chart["patient"], "disable"), json=body)

    assert (r.status_code, r.json()["code"]) == (422, "validation-failed")
    assert _row(admin_engine, account["id"]).status == "active"


def test_a_patient_of_another_clinic_is_404(client: TestClient, admin_engine: Engine,  # noqa: F811
                                            app_engine: Engine) -> None:  # noqa: F811
    elsewhere = make_tenant(admin_engine)
    s = open_session(app_engine, elsewhere)
    try:
        theirs = b.patient(s, "Abernathy21", "Soren55").id
        s.commit()
    finally:
        connection = s.bind
        s.close()
        connection.close()  # type: ignore[union-attr]

    for action, body in (("disable", {"reason": REASON}), ("enable", {"reason": REASON}),
                         ("reset-factors", {"idChecked": True})):
        r = client.post(_url(theirs, action), json=body)
        assert (r.status_code, r.json()["code"]) == (404, "not-found")


def test_a_realm_failure_is_503_and_changes_nothing(
        client: TestClient, realm: Realm, chart: dict[str, Any],
        admin_engine: Engine) -> None:  # noqa: F811
    account = _account(admin_engine, chart)
    realm.down = True

    r = client.post(_url(chart["patient"], "disable"), json={"reason": REASON})

    assert (r.status_code, r.json()["code"]) == (503, "service-unavailable")
    row = _row(admin_engine, account["id"])
    assert (row.status, row.live) == ("active", 1)


# ----------------------------------------------------------------------------- enable
def test_enable_reopens_the_account_as_it_was(
        client: TestClient, realm: Realm, chart: dict[str, Any],
        admin_engine: Engine) -> None:  # noqa: F811
    account = _account(admin_engine, chart, status="disabled")

    r = client.post(_url(chart["patient"], "enable"), json={"reason": "Synthetic: ID checked"})

    assert (r.status_code, r.json()["status"]) == (200, "active"), r.text
    assert "disabledAt" not in r.json()
    row = _row(admin_engine, account["id"])
    assert (row.status, row.disabled_at, row.disabled_reason) == ("active", None, None)
    assert realm.enabled == {account["user"]: True}
    assert realm.credentials[1]["type"] == "otp"  # factors unchanged


def test_enable_refuses_an_active_account_and_a_merged_chart(
        client: TestClient, chart: dict[str, Any], db: Session,  # noqa: F811
        admin_engine: Engine) -> None:  # noqa: F811
    account = _account(admin_engine, chart)
    r = client.post(_url(chart["patient"], "enable"), json={"reason": REASON})
    assert (r.status_code, r.json()["currentState"]) == (409, "active")

    with admin_engine.begin() as c:
        c.execute(text("UPDATE admin.portal_account SET status = 'disabled', disabled_at = now(),"
                       " disabled_reason = 'Synthetic test' WHERE id = :i"), {"i": account["id"]})
    db.add(M["patient_link"](patient_id=chart["patient"], other_patient_id=chart["other"],
                             type="replaced-by"))
    db.commit()
    r = client.post(_url(chart["patient"], "enable"), json={"reason": REASON})
    assert (r.status_code, r.json()["code"]) == (409, "invalid-state-transition")
    assert _row(admin_engine, account["id"]).status == "disabled"


# ---------------------------------------------------------------------- reset factors
@pytest.mark.parametrize("as_role", [{"role": "FD"}, {"role": "ADM"}])
def test_reset_removes_second_factors_keeps_the_password_and_ends_sessions(
        client: TestClient, realm: Realm, chart: dict[str, Any],
        admin_engine: Engine, as_role: dict[str, str]) -> None:  # noqa: F811
    account = _account(admin_engine, chart)

    r = client.post(_url(chart["patient"], "reset-factors"),
                    json={"idChecked": True, "note": "Lost phone"})

    assert (r.status_code, r.json()["status"]) == (200, "active"), r.text
    assert "factorsResetAt" in r.json()
    assert realm.credentials == [{"id": "cred-password", "type": "password"}]
    assert realm.required == [portal.SECOND_FACTOR_ACTION]
    assert realm.signed_out == [account["user"]]
    row = _row(admin_engine, account["id"])
    assert row.factors_reset_at is not None and row.live == 0
    (audit,) = _audit(admin_engine, chart["tenant"])
    assert audit.reason == "factors reset after a photo-ID check: Lost phone"


@pytest.mark.parametrize("as_role", [{"role": "MD"}, {"role": "CO"}])
def test_reset_is_refused_to_other_roles(client: TestClient, realm: Realm,
                                         chart: dict[str, Any], admin_engine: Engine,  # noqa: F811
                                         as_role: dict[str, str]) -> None:
    _account(admin_engine, chart)

    r = client.post(_url(chart["patient"], "reset-factors"), json={"idChecked": True})

    assert (r.status_code, r.json()["code"]) == (403, "permission-denied")
    assert len(realm.credentials) == 3


@pytest.mark.parametrize("body", [{}, {"idChecked": False}, {"idChecked": True, "note": "x" * 501}])
def test_reset_needs_the_id_check(client: TestClient, chart: dict[str, Any],
                                  admin_engine: Engine, body: dict[str, Any]) -> None:  # noqa: F811
    _account(admin_engine, chart)

    r = client.post(_url(chart["patient"], "reset-factors"), json=body)

    assert (r.status_code, r.json()["code"]) == (422, "validation-failed")


def test_reset_refuses_a_disabled_or_demo_phone_account(
        client: TestClient, realm: Realm, chart: dict[str, Any],
        admin_engine: Engine) -> None:  # noqa: F811
    account = _account(admin_engine, chart, status="disabled")
    r = client.post(_url(chart["patient"], "reset-factors"), json={"idChecked": True})
    assert (r.status_code, r.json()["currentState"]) == (409, "disabled")

    with admin_engine.begin() as c:
        c.execute(text("DELETE FROM admin.portal_session WHERE account_id = :i"),
                  {"i": account["id"]})
        c.execute(text("DELETE FROM admin.portal_account WHERE id = :i"), {"i": account["id"]})
    _account(admin_engine, chart, keycloak=False)
    r = client.post(_url(chart["patient"], "reset-factors"), json={"idChecked": True})
    assert (r.status_code, r.json()["currentState"]) == (409, "active")
    assert realm.admin_calls == []
