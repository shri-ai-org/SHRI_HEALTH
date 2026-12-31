"""The patient's own portal sessions (contract #859): listMyPortalSessions and
signOutOfPortalEverywhere, on Anand's admin.portal_my_sessions and admin.portal_end_my_sessions
(migration 0057). Synthetic patients only."""

from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.core import portal_sign_in as portal
from app.core.tests.test_portal_sign_in_postgres import (  # noqa: F401  (fixtures)
    ORIGIN,
    FakeRealm,
    _app,
    _signed_in,
    chart,
)
from app.db.tests.conftest import (  # noqa: F401  (fixtures)
    SKIP_WITHOUT_DATABASE,
    admin_engine,
    app_engine,
    db,
    tenant,
)

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

LIST = "/api/v1/portal/me/sessions"
EVERYWHERE = "/api/v1/portal/auth/logout-everywhere"


class Realm(FakeRealm):
    """Also records the admin API's user sign-outs, and can refuse them."""

    def __init__(self) -> None:
        super().__init__()
        self.signed_out: list[str] = []
        self.fail_sign_out = False

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and "/admin/realms/shri-patients/users/" in path \
                and path.endswith("/logout"):
            if self.fail_sign_out:
                return httpx.Response(503)
            self.signed_out.append(path.split("/")[-2])
            return httpx.Response(204)
        return super().__call__(request)


@pytest.fixture
def realm() -> Realm:
    return Realm()


@pytest.fixture
def app(realm: Realm) -> Any:
    return _app(realm)


@pytest.fixture
def client(app: Any) -> Any:
    with TestClient(app, base_url="https://testserver", raise_server_exceptions=False) as c:
        yield c


def _another_browser(client: TestClient, realm: Realm) -> str:
    """A second sign-in of the same, already enrolled patient, in the same client (one event
    loop for the app's pools): returns the second session's cookie and puts the first back."""
    first = client.cookies[portal.PORTAL_COOKIE]
    client.cookies.delete(portal.PORTAL_COOKIE)
    login = client.get("/api/v1/portal/auth/login", follow_redirects=False)
    query = {k: v[0] for k, v in parse_qs(urlparse(login.headers["location"]).query).items()}
    realm.nonce = query["nonce"]
    done = client.get(f"/api/v1/portal/auth/callback?code=c-2&state={query['state']}",
                      follow_redirects=False)
    assert done.status_code == 302, done.text
    second = client.cookies[portal.PORTAL_COOKIE]
    _as(client, first)
    return second


def _as(client: TestClient, cookie: str) -> None:
    client.cookies.delete(portal.PORTAL_COOKIE)
    client.cookies.set(portal.PORTAL_COOKIE, cookie)


def _write_headers(client: TestClient) -> dict[str, str]:
    csrf = client.get("/api/v1/portal/auth/session").json()["csrfToken"]
    return {"Origin": ORIGIN, "X-CSRF-Token": csrf}


def _idle(admin: Engine, patient: Any) -> dict[str, Any]:
    with admin.connect() as c:
        return {r.id: r.idle_expires_at for r in c.execute(text(
            "SELECT id, idle_expires_at FROM admin.portal_session WHERE patient_id = :p"),
            {"p": patient})}


def _live(admin: Engine, patient: Any) -> int:
    with admin.connect() as c:
        return int(c.execute(text("SELECT count(*) FROM admin.portal_session WHERE patient_id = :p "
                                  "AND revoked_at IS NULL"), {"p": patient}).scalar_one())


async def test_the_list_shows_her_live_sessions_this_one_first_and_never_extends_one(
        app: Any, client: TestClient, realm: Realm, chart: dict[str, Any],  # noqa: F811
        admin_engine: Engine) -> None:  # noqa: F811
    await _signed_in(app, client, realm, chart, admin_engine)
    second_cookie = _another_browser(client, realm)
    before = _idle(admin_engine, chart["patient"])
    listed = client.get(LIST)
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert set(body) == {"items"} and len(body["items"]) == 2
    first, second = body["items"]
    assert first["current"] is True and second["current"] is False
    assert set(first) == {"id", "current", "createdAt", "lastActiveAt", "idleExpiresAt",
                          "expiresAt"}
    first_cookie = next(str(c.value) for c in client.cookies.jar if c.name == portal.PORTAL_COOKIE)
    for token in (first_cookie, second_cookie):
        assert token not in listed.text  # never a token
    assert _idle(admin_engine, chart["patient"]) == before  # reading moved no idle timer


async def test_the_list_pages_and_refuses_a_bad_limit_or_cursor(
        app: Any, client: TestClient, realm: Realm, chart: dict[str, Any],  # noqa: F811
        admin_engine: Engine) -> None:  # noqa: F811
    await _signed_in(app, client, realm, chart, admin_engine)
    _another_browser(client, realm)
    page = client.get(LIST, params={"limit": 1}).json()
    assert len(page["items"]) == 1 and page["items"][0]["current"] is True
    rest = client.get(LIST, params={"limit": 1, "cursor": page["nextCursor"]}).json()
    assert len(rest["items"]) == 1 and "nextCursor" not in rest
    assert client.get(LIST, params={"limit": 0}).status_code == 422
    bad = client.get(LIST, params={"cursor": "bm90LWFuLW9mZnNldA"})
    assert bad.status_code == 400 and bad.json()["code"] == "invalid-cursor"


def test_without_a_portal_session_both_are_401(client: TestClient) -> None:
    assert client.get(LIST).status_code == 401
    assert client.post(EVERYWHERE, headers={"Origin": ORIGIN}).status_code == 401


async def test_signing_out_everywhere_ends_every_session_and_the_realm_users(
        app: Any, client: TestClient, realm: Realm, chart: dict[str, Any],  # noqa: F811
        admin_engine: Engine) -> None:  # noqa: F811
    await _signed_in(app, client, realm, chart, admin_engine)
    second_cookie = _another_browser(client, realm)
    assert _live(admin_engine, chart["patient"]) == 2
    done = client.post(EVERYWHERE, headers=_write_headers(client))
    assert done.status_code == 204, done.text
    cleared = [c for c in done.headers.get_list("set-cookie")
               if c.startswith(f"{portal.PORTAL_COOKIE}=")]
    assert cleared and "max-age=0" in cleared[0].lower()
    assert _live(admin_engine, chart["patient"]) == 0
    _as(client, second_cookie)
    assert client.get("/api/v1/portal/auth/session").status_code == 401
    assert realm.signed_out == [realm.subject]
    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT actor_type, category, patient_id, reason FROM audit.audit_event "
            "WHERE action = 'logout' AND reason LIKE 'signed out everywhere%'")).all()
    assert len(rows) == 1
    assert rows[0].actor_type == "patient" and rows[0].category == "security"
    assert rows[0].patient_id == chart["patient"] and "2 portal session" in rows[0].reason


async def test_signing_out_everywhere_needs_the_portal_csrf_token(
        app: Any, client: TestClient, realm: Realm, chart: dict[str, Any],  # noqa: F811
        admin_engine: Engine) -> None:  # noqa: F811
    await _signed_in(app, client, realm, chart, admin_engine)
    csrf = _write_headers(client)["X-CSRF-Token"]
    for headers in ({}, {"Origin": ORIGIN}, {"X-CSRF-Token": csrf},
                    {"Origin": "https://staff.example.test", "X-CSRF-Token": csrf}):
        refused = client.post(EVERYWHERE, headers=headers)
        assert refused.status_code == 403 and refused.json()["code"] == "csrf-check-failed"
    assert _live(admin_engine, chart["patient"]) == 1 and realm.signed_out == []


async def test_when_the_realm_cannot_be_reached_her_portal_sessions_still_end(
        app: Any, client: TestClient, realm: Realm, chart: dict[str, Any],  # noqa: F811
        admin_engine: Engine) -> None:  # noqa: F811
    """As signOutOfPortal: the realm is best effort; the portal sessions are what every portal
    request checks, and they end either way."""
    await _signed_in(app, client, realm, chart, admin_engine)
    realm.fail_sign_out = True
    done = client.post(EVERYWHERE, headers=_write_headers(client))
    assert done.status_code == 204, done.text
    assert _live(admin_engine, chart["patient"]) == 0
    assert client.get("/api/v1/portal/auth/session").status_code == 401
