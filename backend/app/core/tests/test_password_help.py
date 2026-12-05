"""Demo-only password help without a database (D123; core/password_help.py): the startup
refusals, the off switch, the two public forms (Origin, Idempotency-Key, rate limits, the same
answer for any login, the token only as its hash), the status page, the stand-in store, the
narrow Keycloak client against a fake Keycloak, and the administrator's permission refusals.
The administrator's flow against PostgreSQL is test_password_help_postgres.py.

Synthetic logins and numbers only; secrets are made at run time. Nothing calls the network.
"""

import json
import logging
import re
import secrets
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.core import password_help as help_
from app.core.config import Settings
from app.core.deps import DEV_USER_HEADER
from app.core.errors import ServiceUnavailable
from app.core.password_help_keycloak import Account, KeycloakDirectory, RealmUsers
from app.core.password_help_store import (
    PURGE_AFTER,
    InMemoryPasswordResetStore,
    OpenRequestExists,
    ResetRequest,
)

STAFF_ORIGIN = "https://staff.example.test"
PORTAL_ORIGIN = "https://portal.example.test"
STAFF_FORM, STAFF_STATUS = "/api/v1/auth/password-help", "/api/v1/auth/password-help/status"
PORTAL_FORM = "/api/v1/portal/password-help"
PORTAL_STATUS = "/api/v1/portal/password-help/status"
LIST = "/api/v1/password-reset-requests"
CLINIC = UUID("c1000000-0000-4000-8000-000000000001")
KNOWN = "kaia401.lindgren118"  # a fictional staff username
UNKNOWN = "nobody.here"
MOBILE, MOBILE_DIGITS = "(408) 555-0142", "14085550142"  # fictional


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "environment": "staging", "shri_demo": True, "password_help": True,
        "allowed_origins": [STAFF_ORIGIN], "portal_origin": PORTAL_ORIGIN,
        "public_form_secret": SecretStr(secrets.token_hex(32))}  # the portal host's forms
    values.update(overrides)
    return Settings(**values)


class FakeDirectory:
    """Accounts by (realm, normalized login); records every reset email instead of sending."""

    def __init__(self) -> None:
        self.accounts: dict[tuple[str, str], Account] = {}
        self.sent: list[tuple[str, str]] = []
        self.refuse = False

    def add(self, realm: str, login: str) -> Account:
        account = Account(realm, str(uuid4()), CLINIC)  # type: ignore[arg-type]
        self.accounts[(realm, login)] = account
        return account

    async def find(self, realm: str, kind: str, login: str) -> Account | None:
        return self.accounts.get((realm, login))

    async def display_name(self, realm: str, subject: str) -> str | None:
        return "Kaia401 Lindgren118"

    async def send_reset_email(self, realm: str, subject: str) -> None:
        if self.refuse:
            raise ServiceUnavailable("Keycloak is unavailable")
        self.sent.append((realm, subject))

    async def aclose(self) -> None:
        return None


@pytest.fixture
def audited(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    async def write(request: Any, new: list[dict[str, Any]]) -> None:
        rows.extend(new)

    monkeypatch.setattr(help_, "write_audit", write)
    return rows


def _client(settings: Settings | None = None) -> tuple[TestClient, FakeDirectory]:
    from app.main import create_app

    app = create_app(settings or _settings(environment="test", auth_mode="dev_header"))
    directory = FakeDirectory()
    if getattr(app.state, help_.DIRECTORY, None) is not None:
        setattr(app.state, help_.DIRECTORY, directory)
    client = TestClient(app, base_url="https://testserver", raise_server_exceptions=False)
    return client, directory


def _limited(**limits: int) -> TestClient:
    return _client(_settings(environment="test", auth_mode="dev_header", **limits))[0]


def _ask(client: TestClient, login: str = KNOWN, *, url: str = STAFF_FORM,
         origin: str | None = STAFF_ORIGIN, key: str | None = None,
         body: Any = None) -> Any:
    headers = {"Origin": origin} if origin else {}
    headers["Idempotency-Key"] = key or str(uuid4())
    return client.post(url, headers=headers, json=body if body is not None else {"login": login})


def _status(client: TestClient, token: str, *, url: str = STAFF_STATUS,
            origin: str = STAFF_ORIGIN) -> Any:
    return client.post(url, headers={"Origin": origin}, json={"statusToken": token})


def _app_state(client: TestClient) -> Any:
    return client.app.state  # type: ignore[attr-defined]


def _store(client: TestClient) -> InMemoryPasswordResetStore:
    store = getattr(_app_state(client), help_.STORE)
    assert isinstance(store, InMemoryPasswordResetStore)
    return store


# ------------------------------------------------------------------- startup refusals
def test_off_by_default() -> None:
    settings = Settings(environment="test")
    assert settings.password_help is False and settings.shri_demo is False


def test_on_with_shri_demo_outside_production_starts() -> None:
    assert _settings().password_help is True


def test_on_in_production_refuses_to_start() -> None:
    with pytest.raises(ValidationError, match="never allowed in production"):
        _settings(environment="production")


def test_on_without_shri_demo_refuses_to_start() -> None:
    with pytest.raises(ValidationError, match="needs SHRI_DEMO=true"):
        _settings(shri_demo=False)


def test_a_long_reset_link_refuses_to_start() -> None:
    with pytest.raises(ValidationError, match="PASSWORD_HELP_LINK_SECONDS"):
        _settings(password_help_link_seconds=86400)


def test_the_environment_variables_turn_it_on_and_refuse_it_the_same_way(
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.setenv("PASSWORD_HELP", "true")
    with pytest.raises(ValidationError, match="needs SHRI_DEMO=true"):
        Settings()
    monkeypatch.setenv("SHRI_DEMO", "true")
    assert Settings().password_help is True
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(ValidationError, match="never allowed in production"):
        Settings()


def test_the_secret_never_shows() -> None:
    secret = secrets.token_hex(24)
    settings = _settings(password_help_admin_client_secret=SecretStr(secret))
    assert secret not in repr(settings) and secret not in str(settings.model_dump())


# ------------------------------------------------------------------------ off is a 404
def test_off_every_route_is_a_404() -> None:
    client, _ = _client(Settings(environment="test", auth_mode="dev_header"))
    rid = uuid4()
    calls = [client.post(STAFF_FORM, json={"login": KNOWN}),
             client.post(STAFF_STATUS, json={"statusToken": "x" * 43}),
             client.post(PORTAL_FORM, json={"login": KNOWN}),
             client.post(PORTAL_STATUS, json={"statusToken": "x" * 43}),
             client.get(LIST, headers={DEV_USER_HEADER: "adm"}),
             client.post(f"{LIST}/{rid}/approve", headers={DEV_USER_HEADER: "adm"}),
             client.post(f"{LIST}/{rid}/decline", headers={DEV_USER_HEADER: "adm"},
                         json={"reasonCode": "other"})]
    for response in calls:
        assert response.status_code == 404 and response.json()["code"] == "not-found"


# -------------------------------------------------------------------- the request form
def test_a_known_account_gets_a_token_and_a_pending_request(
        audited: list[dict[str, Any]]) -> None:
    client, directory = _client()
    account = directory.add("staff", KNOWN)
    response = _ask(client, KNOWN.upper())  # normalized: the same account
    assert response.status_code == 200, response.text
    body = response.json()
    assert set(body) == {"statusToken", "expiresAt"}
    token = body["statusToken"]
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", token)  # 256 random bits
    expires = datetime.fromisoformat(body["expiresAt"].replace("Z", "+00:00"))
    assert timedelta(hours=23, minutes=59) < expires - datetime.now(UTC) <= timedelta(hours=24)
    assert response.headers["cache-control"] == "no-store"
    [row] = _store(client)._rows.values()
    assert row.keycloak_subject == account.subject and row.tenant_id == CLINIC
    assert row.status_token_hash == help_.token_hash(token) and token not in repr(row)
    assert row.requested_with_kind == "username" and row.requested_with_display == KNOWN
    [entry] = audited
    assert entry["actor_type"] == "anonymous" and entry["category"] == "security"
    assert entry["action"] == "create" and entry["tenant_id"] == CLINIC
    assert entry["entity_id"] == str(row.id) and entry["actor_user_id"] is None
    assert _status(client, token).json() == {"status": "waiting", "expiresAt": body["expiresAt"]}


def test_an_unknown_account_gets_the_same_answer_and_is_never_listed(
        audited: list[dict[str, Any]]) -> None:
    client, directory = _client()
    directory.add("staff", KNOWN)
    known, unknown = _ask(client, KNOWN), _ask(client, UNKNOWN)
    assert known.status_code == unknown.status_code == 200
    assert set(known.json()) == set(unknown.json())
    assert len(known.json()["statusToken"]) == len(unknown.json()["statusToken"])
    assert _status(client, unknown.json()["statusToken"]).json()["status"] == "waiting"
    rows = list(_store(client)._rows.values())
    stranger = next(r for r in rows if r.keycloak_subject is None)
    assert stranger.tenant_id is None and stranger.requested_with_display == ""
    assert [(a["tenant_id"], a["action"], a["outcome"]) for a in audited] == [
        (CLINIC, "create", "success"), (None, "access-denied", "denied")]


def test_one_open_request_per_account(audited: list[dict[str, Any]]) -> None:
    client, directory = _client()
    directory.add("staff", KNOWN)
    first, second = _ask(client, KNOWN), _ask(client, KNOWN)
    assert first.status_code == second.status_code == 200
    rows = list(_store(client)._rows.values())
    assert sum(r.keycloak_subject is not None for r in rows) == 1
    assert _status(client, second.json()["statusToken"]).json()["status"] == "waiting"


async def test_the_stand_in_refuses_a_second_pending_request_for_one_account() -> None:
    store = InMemoryPasswordResetStore()
    now = datetime.now(UTC)

    def row(subject: str | None) -> ResetRequest:
        return ResetRequest(uuid4(), CLINIC, "staff", subject, "username", "u", now, None,
                            "pending", secrets.token_hex(32), now + timedelta(hours=24))

    async def write(rows: list[dict[str, Any]]) -> None:
        return None

    await store.create(row("sub-1"), [], write)
    with pytest.raises(OpenRequestExists):
        await store.create(row("sub-1"), [], write)
    await store.create(row(None), [], write)  # no account: never one-per-account
    await store.create(row(None), [], write)


async def test_nothing_is_kept_if_its_audit_row_cant_be_written() -> None:
    store = InMemoryPasswordResetStore()
    now = datetime.now(UTC)

    async def broken(rows: list[dict[str, Any]]) -> None:
        raise RuntimeError("audit down")

    with pytest.raises(RuntimeError):
        await store.create(ResetRequest(uuid4(), None, "staff", None, "username", "", now, None,
                                        "pending", "h" * 64, now + timedelta(hours=24)),
                           [], broken)
    assert store._rows == {} and store._by_hash == {}


def test_without_a_database_the_request_fails_closed() -> None:
    client, _ = _client()
    response = _ask(client)
    assert response.status_code == 503 and response.json()["code"] == "service-unavailable"
    assert _store(client)._rows == {}


def test_a_patient_mobile_number_is_kept_masked(audited: list[dict[str, Any]]) -> None:
    client, directory = _client()
    directory.add("patient", MOBILE_DIGITS)
    response = _ask(client, MOBILE, url=PORTAL_FORM, origin=PORTAL_ORIGIN)
    assert response.status_code == 200
    [row] = _store(client)._rows.values()
    assert row.realm == "patient" and row.requested_with_kind == "mobile"
    assert row.requested_with_display == "•••• 0142"
    assert MOBILE_DIGITS not in repr(row) and "555-0142" not in repr(audited)


@pytest.mark.parametrize(("url", "origin"), [
    (STAFF_FORM, None), (STAFF_FORM, "null"), (STAFF_FORM, PORTAL_ORIGIN),
    (STAFF_FORM, STAFF_ORIGIN + "/"), (PORTAL_FORM, STAFF_ORIGIN), (PORTAL_FORM, None)])
def test_only_from_the_apps_own_host(url: str, origin: str | None,
                                     audited: list[dict[str, Any]]) -> None:
    client, _ = _client()
    response = _ask(client, url=url, origin=origin)
    assert response.status_code == 403 and response.json()["code"] == "csrf-check-failed"
    status_url = STAFF_STATUS if url == STAFF_FORM else PORTAL_STATUS
    refused = client.post(status_url, headers={"Origin": origin} if origin else {},
                          json={"statusToken": "x" * 43})
    assert refused.status_code == 403 and refused.json()["code"] == "csrf-check-failed"
    assert audited == []


@pytest.mark.parametrize("body", [{}, {"login": ""}, {"login": "x" * 255},
                                  {"login": KNOWN, "password": "nope"}, {"login": 7}])
def test_a_body_off_the_schema_is_a_validation_failure(body: dict[str, Any]) -> None:
    client, _ = _client()
    response = _ask(client, body=body)
    assert response.status_code == 422 and response.json()["code"] == "validation-failed"


def test_a_body_that_isnt_json_is_malformed() -> None:
    client, _ = _client()
    response = client.post(STAFF_FORM, content=b"{not json",
                           headers={"Origin": STAFF_ORIGIN, "Idempotency-Key": str(uuid4()),
                                    "Content-Type": "application/json"})
    assert response.status_code == 400 and response.json()["code"] == "malformed-request"


def test_the_idempotency_key_is_required_and_a_uuid() -> None:
    client, _ = _client()
    missing = client.post(STAFF_FORM, headers={"Origin": STAFF_ORIGIN}, json={"login": KNOWN})
    assert missing.status_code == 400 and missing.json()["code"] == "idempotency-key-missing"
    malformed = _ask(client, key="not-a-uuid")
    assert malformed.status_code == 422 and malformed.json()["code"] == "validation-failed"


def test_a_retry_with_the_same_key_gets_the_same_answer_once(
        audited: list[dict[str, Any]]) -> None:
    client, directory = _client()
    directory.add("staff", KNOWN)
    key = str(uuid4())
    first, again = _ask(client, key=key), _ask(client, key=key)
    assert first.status_code == again.status_code == 200
    assert again.json() == first.json() and again.headers["idempotent-replayed"] == "true"
    assert len(_store(client)._rows) == 1 and len(audited) == 1
    reused = _ask(client, UNKNOWN, key=key)
    assert reused.status_code == 422 and reused.json()["code"] == "idempotency-key-reused"


def test_a_key_held_by_a_running_request_is_409() -> None:
    guard = help_.PasswordHelpGuard(_settings())
    login_key = guard.login_key("staff", KNOWN)
    slot, finished = guard.claim("staff", "198.51.100.7", str(uuid4()), login_key)
    assert finished is None
    guard.hold(slot, login_key)
    key = str(uuid4())
    slot, _ = guard.claim("staff", "198.51.100.7", key, login_key)
    guard.hold(slot, login_key)
    with pytest.raises(help_.RequestInProgress) as running:
        guard.claim("staff", "198.51.100.7", key, login_key)
    assert running.value.status == 409


def test_requests_are_limited_per_login(audited: list[dict[str, Any]]) -> None:
    client = _limited(password_help_login_limit=2)
    codes = [_ask(client, KNOWN).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    limited = _ask(client, KNOWN.upper())  # the same login however it is typed
    assert limited.status_code == 429 and limited.json()["code"] == "rate-limited"
    assert int(limited.headers["retry-after"]) > 0
    assert _ask(client, UNKNOWN).status_code == 200  # another login has its own budget


def test_requests_are_limited_per_ip(audited: list[dict[str, Any]]) -> None:
    client = _limited(password_help_ip_limit=2)
    codes = [_ask(client, f"user{n}").status_code for n in range(3)]
    assert codes == [200, 200, 429]


def test_status_reads_are_limited_per_ip() -> None:
    client = _limited(password_help_status_ip_limit=2)
    codes = [_status(client, "x" * 43).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_the_login_is_kept_only_as_a_keyed_hash(audited: list[dict[str, Any]]) -> None:
    client, _ = _client()
    _ask(client, UNKNOWN)
    guard: help_.PasswordHelpGuard = getattr(_app_state(client), help_.GUARD)
    keys = [key for _, key in guard.limiter._windows]
    assert keys and UNKNOWN not in repr(guard.limiter._windows) + repr(guard._replays)
    assert all(re.fullmatch(r"[0-9a-f]{64}|unknown", key) for key in keys)


def test_no_log_or_audit_row_holds_the_login_the_number_or_the_token(
        audited: list[dict[str, Any]], caplog: pytest.LogCaptureFixture) -> None:
    client, directory = _client()
    directory.add("staff", KNOWN)
    with caplog.at_level(logging.DEBUG):
        tokens = [_ask(client, KNOWN).json()["statusToken"],
                  _ask(client, UNKNOWN).json()["statusToken"],
                  _ask(client, MOBILE, url=PORTAL_FORM,
                       origin=PORTAL_ORIGIN).json()["statusToken"]]
        for token in tokens[:2]:
            _status(client, token)
    seen = caplog.text + json.dumps(audited, default=str)
    for secret in (KNOWN, UNKNOWN, MOBILE, MOBILE_DIGITS, "555-0142", *tokens):
        assert secret not in seen, secret
    assert len(audited) == 3


# ------------------------------------------------------------------------- the status
def test_an_unknown_or_malformed_token_is_unavailable() -> None:
    client, _ = _client()
    for token in ("x" * 43, "short", "has spaces in it!!", "é" * 20):
        response = _status(client, token)
        assert response.status_code == 200 and response.json() == {"status": "unavailable"}


def test_the_status_body_is_checked() -> None:
    client, _ = _client()
    for body in ({}, {"statusToken": ""}, {"statusToken": "x" * 129},
                 {"statusToken": "x" * 43, "extra": 1}):
        response = client.post(STAFF_STATUS, headers={"Origin": STAFF_ORIGIN}, json=body)
        assert response.status_code == 422 and response.json()["code"] == "validation-failed"


def test_a_token_from_the_other_form_is_unavailable(audited: list[dict[str, Any]]) -> None:
    client, _ = _client()
    token = _ask(client, UNKNOWN).json()["statusToken"]
    patient = _status(client, token, url=PORTAL_STATUS, origin=PORTAL_ORIGIN)
    assert patient.json() == {"status": "unavailable"}


def _age(client: TestClient, token: str, **changes: Any) -> None:
    store = _store(client)
    row_id = store._by_hash[help_.token_hash(token)]

    store._rows[row_id] = replace(store._rows[row_id], **changes)


def test_the_requesters_statuses(audited: list[dict[str, Any]]) -> None:
    client, directory = _client()
    directory.add("staff", KNOWN)
    now = datetime.now(UTC)
    token = _ask(client, KNOWN).json()["statusToken"]
    _age(client, token, status="approved", decided_at=now)
    assert _status(client, token).json() == {"status": "approved"}
    _age(client, token, decided_at=now - timedelta(hours=1))  # past the link's 15 minutes
    assert _status(client, token).json() == {"status": "expired"}
    _age(client, token, status="declined", decline_reason_code="other")
    assert _status(client, token).json() == {"status": "declined"}  # never the reason


async def test_an_unknown_account_expires_like_a_known_one_then_is_purged(
        audited: list[dict[str, Any]]) -> None:
    client, directory = _client()
    directory.add("staff", KNOWN)
    tokens = [_ask(client, login).json()["statusToken"] for login in (KNOWN, UNKNOWN)]
    past = datetime.now(UTC) - timedelta(minutes=1)
    for token in tokens:
        _age(client, token, expires_at=past)
    assert [_status(client, t).json() for t in tokens] == [{"status": "expired"}] * 2
    for token in tokens:
        _age(client, token, expires_at=past - PURGE_AFTER)
    assert [_status(client, t).json() for t in tokens] == [{"status": "unavailable"}] * 2
    await _store(client).purge_expired(datetime.now(UTC))
    assert [r.keycloak_subject is not None for r in _store(client)._rows.values()] == [True]


# ------------------------------------------------------------ administrators (no database)
@pytest.mark.parametrize("role", ["fd", "md", "co", "sup", "none"])
def test_only_adm_reads_and_decides(role: str) -> None:
    client, _ = _client()
    headers = {DEV_USER_HEADER: role, "Idempotency-Key": str(uuid4())}
    rid = uuid4()
    for response in (client.get(LIST, headers=headers),
                     client.post(f"{LIST}/{rid}/approve", headers=headers),
                     client.post(f"{LIST}/{rid}/decline", headers=headers,
                                 json={"reasonCode": "other"})):
        assert response.status_code == 403, (role, response.text)
        assert response.json()["code"] == "permission-denied"


def test_without_a_session_it_is_401() -> None:
    client, _ = _client()
    assert client.get(LIST).status_code == 401


def test_adm_holds_both_permissions_and_nobody_else_does() -> None:
    from app.core.permissions import ROLE_PERMISSIONS

    holders = {role for role, granted in ROLE_PERMISSIONS.items()
               if granted & {"password-resets:read", "password-resets:approve"}}
    assert holders == {"ADM"}
    assert {"password-resets:read", "password-resets:approve"} <= ROLE_PERMISSIONS["ADM"]


# --------------------------------------------------------------- the login and the IP
@pytest.mark.parametrize(("realm", "typed", "kind", "normalized"), [
    ("staff", " Kaia401.Lindgren118 ", "username", KNOWN),
    ("staff", "Kaia@Example.TEST", "email", "kaia@example.test"),
    ("staff", MOBILE, "username", MOBILE.lower()),  # staff have no mobile sign-in
    ("patient", MOBILE, "mobile", MOBILE_DIGITS),
    ("patient", "+1 408 555 0142", "mobile", MOBILE_DIGITS),
    ("patient", "kaia@example.test", "email", "kaia@example.test")])
def test_the_login_is_classified(realm: str, typed: str, kind: str, normalized: str) -> None:
    assert help_.classify(realm, typed) == (kind, normalized)  # type: ignore[arg-type]


@pytest.mark.parametrize(("host", "prefix"), [
    ("198.51.100.77", "198.51.100.0/24"), ("2001:db8:1234:5678::1", "2001:db8:1234::/48"),
    ("::ffff:203.0.113.9", "203.0.113.0/24"), ("testclient", None)])
def test_only_the_ip_prefix_is_kept(host: str, prefix: str | None) -> None:
    class Client:
        pass

    class FakeRequest:
        client = Client()

    FakeRequest.client.host = host  # type: ignore[attr-defined]
    assert help_.ip_prefix(FakeRequest()) == prefix  # type: ignore[arg-type]


# ------------------------------------------------------------------ the fake Keycloak
class FakeKeycloak:
    """A realm's token and admin endpoints, in memory."""

    def __init__(self, users: list[dict[str, Any]]) -> None:
        self.users = users
        self.calls: list[httpx.Request] = []
        self.answer_actions = 204

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        path = request.url.path
        if path.endswith("/protocol/openid-connect/token"):
            return httpx.Response(200, json={"access_token": "fake-access", "expires_in": 300})
        if path.endswith("/execute-actions-email"):
            return httpx.Response(self.answer_actions)
        if path.endswith("/users"):
            params = request.url.params
            field = "username" if "username" in params else "email"
            value = params[field].lower()
            return httpx.Response(200, json=[u for u in self.users
                                             if str(u.get(field, "")).lower() == value])
        user_id = path.rsplit("/", 1)[-1]
        found = [u for u in self.users if u["id"] == user_id]
        return httpx.Response(200, json=found[0]) if found else httpx.Response(404)


def _realm(fake: FakeKeycloak, secret: str) -> RealmUsers:
    return RealmUsers(internal_url="http://keycloak.test:8080/kc", realm="shri-staff",
                      client_id="shri-password-help", secret=secret, link_seconds=900,
                      app_client_id="shri-web",
                      redirect_uri="https://staff.example.test/api/v1/auth/callback",
                      transport=httpx.MockTransport(fake))


async def test_approval_asks_keycloak_for_update_password_with_a_short_link(
        caplog: pytest.LogCaptureFixture) -> None:
    secret = secrets.token_hex(24)
    fake = FakeKeycloak([{"id": "u-1", "username": KNOWN, "firstName": "Kaia401",
                          "lastName": "Lindgren118", "enabled": True}])
    users = _realm(fake, secret)
    with caplog.at_level(logging.DEBUG):
        await users.send_update_password("u-1")
    token_call, call = fake.calls
    assert secret in token_call.content.decode()  # only to Keycloak's token endpoint
    assert call.method == "PUT" and call.url.path.endswith("/users/u-1/execute-actions-email")
    assert json.loads(call.content) == ["UPDATE_PASSWORD"]
    assert call.url.params["lifespan"] == "900" and call.url.params["client_id"] == "shri-web"
    assert call.headers["authorization"] == "Bearer fake-access"
    assert secret not in caplog.text
    assert await users.display_name("u-1") == "Kaia401 Lindgren118"
    fake.answer_actions = 400  # e.g. no email on the account
    with pytest.raises(ServiceUnavailable):
        await users.send_update_password("u-1")
    await users.aclose()


async def test_the_directory_finds_exactly_one_account_or_none() -> None:
    fake = FakeKeycloak([
        {"id": "u-1", "username": KNOWN, "email": "kaia@example.test", "enabled": True},
        {"id": "u-2", "username": "twin.a", "email": "twins@example.test", "enabled": True},
        {"id": "u-3", "username": "twin.b", "email": "twins@example.test", "enabled": True},
        {"id": "u-4", "username": "gone", "enabled": False}])
    directory = KeycloakDirectory(None, _realm(fake, secrets.token_hex(24)), None)
    clinic: dict[str, UUID] = {"u-1": CLINIC, "u-2": CLINIC, "u-3": CLINIC}

    async def lookup(realm: str, subject: str) -> UUID | None:
        return clinic.get(subject)

    directory._clinic = lookup  # type: ignore[method-assign]
    assert await directory.find("staff", "username", KNOWN) == Account("staff", "u-1", CLINIC)
    assert await directory.find("staff", "email", "kaia@example.test") == Account(
        "staff", "u-1", CLINIC)
    assert await directory.find("staff", "email", "twins@example.test") is None  # two: none
    assert await directory.find("staff", "username", "gone") is None  # disabled
    assert await directory.find("staff", "username", UNKNOWN) is None
    # A mobile number matches nobody until Anand's lookup exists (the stand-in).
    assert await directory.find("patient", "mobile", MOBILE_DIGITS) is None
    with pytest.raises(ServiceUnavailable):  # the patient realm isn't configured here
        await directory.send_reset_email("patient", "u-1")
    await directory.aclose()


async def test_an_account_without_a_clinic_is_no_account() -> None:
    fake = FakeKeycloak([{"id": "u-1", "username": KNOWN, "enabled": True}])
    directory = KeycloakDirectory(None, _realm(fake, secrets.token_hex(24)), None)
    assert await directory.find("staff", "username", KNOWN) is None  # no database: no clinic
    await directory.aclose()


def test_keycloak_down_at_request_time_gives_the_same_answer(
        audited: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch) -> None:
    client, directory = _client()

    async def down(realm: str, kind: str, login: str) -> Account | None:
        raise ServiceUnavailable("Keycloak is unavailable")

    monkeypatch.setattr(directory, "find", down)
    response = _ask(client, KNOWN)
    assert response.status_code == 200 and set(response.json()) == {"statusToken", "expiresAt"}
    assert audited[0]["tenant_id"] is None
