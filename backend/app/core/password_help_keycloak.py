"""Password help's view of the accounts (D123): find the one account a login names, its display
name for the administrator, and Keycloak's own reset email on approval.

**A narrow client per realm** (`RealmUsers`): a service account's client-credentials token, and
only three admin calls: find users by exact username or email, read one user, and
`execute-actions-email` with UPDATE_PASSWORD and a short `lifespan`. The staff realm uses
`shri-password-help` (PASSWORD_HELP_ADMIN_CLIENT_SECRET), the patient realm the portal's
`shri-portal-admin` (PORTAL_ADMIN_CLIENT_SECRET); both secrets come from settings (OpenBao).
The API never sees a password or the reset link (D3): Keycloak makes the link and sends it.

**Nothing here logs a login, a mobile number, a subject or a token**, only HTTP status codes.

`KeycloakDirectory` combines the realm with core's existing clinic lookups
(admin.lookup_staff_user, admin.lookup_portal_account): an account counts only when it is
exactly one realm user, active, with a clinic. **Patients by mobile number: STAND-IN.** The
chart's number lives in the clinical tables, which only a database function can search across
clinics; until Anand adds one, `_portal_subjects_by_mobile` finds nobody, so such a request
reads `waiting` until it expires (the same answer as an unknown number).
"""

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from uuid import UUID

import httpx
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.config import Settings
from app.core.db import Database
from app.core.errors import ServiceUnavailable
from app.core.password_help_store import LoginKind, Realm

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 10.0
REQUIRED_ACTION = "UPDATE_PASSWORD"  # Keycloak's action name, not a secret

_STAFF_ACCOUNT = text("SELECT user_id, tenant_id, is_active FROM admin.lookup_staff_user(:sub)")
_PORTAL_ACCOUNT = text("SELECT account_id, tenant_id, patient_id, status "
                       "FROM admin.lookup_portal_account(:sub)")


@dataclass(frozen=True)
class Account:
    realm: Realm
    subject: str  # the Keycloak user ID
    tenant_id: UUID


class AccountDirectory(Protocol):
    """What password help asks about accounts. Tests use a fake; nothing calls the network."""

    async def find(self, realm: Realm, kind: LoginKind, login: str) -> Account | None:
        """The one active account this login names in the realm, with its clinic; None for no
        account, several, or one that can't sign in."""

    async def display_name(self, realm: Realm, subject: str) -> str | None:
        """The account's name in Keycloak, for the administrator's screen."""

    async def send_reset_email(self, realm: Realm, subject: str) -> None:
        """Keycloak's UPDATE_PASSWORD email, with a short link. ServiceUnavailable if Keycloak
        doesn't accept it."""


class RealmUsers:
    """One realm's admin API, through one service account, for password help only."""

    def __init__(self, *, internal_url: str, realm: str, client_id: str, secret: str,
                 link_seconds: int, app_client_id: str | None = None,
                 redirect_uri: str | None = None,
                 transport: httpx.AsyncBaseTransport | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        base = internal_url.rstrip("/")
        self.realm = realm
        self._token_url = f"{base}/realms/{realm}/protocol/openid-connect/token"
        self._users_url = f"{base}/admin/realms/{realm}/users"
        self._client_id = client_id
        self._secret = secret
        self._link_seconds = link_seconds
        # Where Keycloak's "back to the application" link goes after the new password.
        self._app_client_id = app_client_id if redirect_uri else None
        self._redirect_uri = redirect_uri
        self._client = httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=transport)
        self._clock = clock
        self._token: tuple[str, float] | None = None

    async def _call(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        try:
            if method == "TOKEN":
                return await self._client.post(url, data=kwargs["data"])
            headers = {"Authorization": f"Bearer {await self._access_token()}"}
            return await self._client.request(method, url, headers=headers, **kwargs)
        except httpx.HTTPError as error:
            log.error("Keycloak unreachable for password help (%s)", type(error).__name__)
            raise ServiceUnavailable("Keycloak is unavailable") from None

    async def _access_token(self) -> str:
        if self._token and self._token[1] > self._clock():
            return self._token[0]
        response = await self._call("TOKEN", self._token_url, data={
            "grant_type": "client_credentials", "client_id": self._client_id,
            "client_secret": self._secret})
        if response.status_code != 200:
            log.error("Keycloak refused password help's service account (HTTP %s)",
                      response.status_code)
            raise ServiceUnavailable("Keycloak is unavailable")
        try:
            body = response.json()
            token, lifetime = str(body["access_token"]), int(body.get("expires_in", 60))
        except (ValueError, KeyError, TypeError):
            raise ServiceUnavailable("Keycloak is unavailable") from None
        self._token = (token, self._clock() + max(lifetime - 30, 5))
        return token

    def _expect(self, response: httpx.Response, *ok: int) -> None:
        if response.status_code not in ok:
            log.error("Keycloak's admin API answered password help with HTTP %s",
                      response.status_code)
            raise ServiceUnavailable("Keycloak is unavailable")

    async def find(self, field: str, value: str) -> list[str]:
        """The IDs of the enabled users whose `field` (username or email) is exactly `value`."""
        response = await self._call("GET", self._users_url,
                                    params={field: value, "exact": "true", "max": 5})
        self._expect(response, 200)
        try:
            users = response.json()
            return [str(u["id"]) for u in users
                    if isinstance(u, dict) and u.get("enabled", True) and u.get("id")
                    and str(u.get(field, "")).lower() == value.lower()]
        except (ValueError, TypeError):
            raise ServiceUnavailable("Keycloak is unavailable") from None

    async def display_name(self, subject: str) -> str | None:
        response = await self._call("GET", f"{self._users_url}/{subject}")
        if response.status_code == 404:
            return None
        self._expect(response, 200)
        try:
            user = response.json()
            name = " ".join(str(user.get(p) or "") for p in ("firstName", "lastName")).strip()
            return (name or str(user.get("username") or ""))[:200] or None
        except (ValueError, TypeError, AttributeError):
            return None

    async def send_update_password(self, subject: str) -> None:
        params: dict[str, Any] = {"lifespan": self._link_seconds}
        if self._app_client_id and self._redirect_uri:
            params.update(client_id=self._app_client_id, redirect_uri=self._redirect_uri)
        response = await self._call("PUT", f"{self._users_url}/{subject}/execute-actions-email",
                                    params=params, json=[REQUIRED_ACTION])
        self._expect(response, 204)

    async def aclose(self) -> None:
        await self._client.aclose()


def staff_realm_users(settings: Settings,
                      transport: httpx.AsyncBaseTransport | None = None) -> RealmUsers | None:
    """The staff realm's client, or None while KEYCLOAK_INTERNAL_URL or
    PASSWORD_HELP_ADMIN_CLIENT_SECRET is unset (staff requests then match no account)."""
    if not (settings.keycloak_internal_url and settings.password_help_admin_client_secret):
        return None
    return RealmUsers(internal_url=settings.keycloak_internal_url, realm=settings.keycloak_realm,
                      client_id=settings.password_help_admin_client_id,
                      secret=settings.password_help_admin_client_secret.get_secret_value(),
                      link_seconds=settings.password_help_link_seconds,
                      app_client_id=settings.keycloak_client_id,
                      redirect_uri=settings.keycloak_redirect_uri, transport=transport)


def patient_realm_users(settings: Settings,
                        transport: httpx.AsyncBaseTransport | None = None) -> RealmUsers | None:
    """The patient realm's client (shri-portal-admin), or None while it isn't configured."""
    if not (settings.keycloak_internal_url and settings.portal_admin_client_secret):
        return None
    return RealmUsers(internal_url=settings.keycloak_internal_url,
                      realm=settings.portal_keycloak_realm,
                      client_id=settings.portal_admin_client_id,
                      secret=settings.portal_admin_client_secret.get_secret_value(),
                      link_seconds=settings.password_help_link_seconds,
                      app_client_id=settings.portal_client_id,
                      redirect_uri=settings.portal_redirect_uri, transport=transport)


class KeycloakDirectory:
    """The accounts in Keycloak, their clinics from core's lookups (shri_app, no clinic yet)."""

    def __init__(self, db: Database | None, staff: RealmUsers | None,
                 patient: RealmUsers | None) -> None:
        self._db = db
        self._realms: dict[Realm, RealmUsers | None] = {"staff": staff, "patient": patient}

    def _users(self, realm: Realm) -> RealmUsers:
        users = self._realms[realm]
        if users is None:
            raise ServiceUnavailable("Password help is not configured for this realm")
        return users

    async def find(self, realm: Realm, kind: LoginKind, login: str) -> Account | None:
        if kind == "mobile":
            subjects = await self._portal_subjects_by_mobile(login)
        else:
            users = self._users(realm)
            fields = ("username",) if kind == "username" else ("email", "username")
            subjects = []
            for field in fields:
                subjects.extend(await users.find(field, login))
        distinct = set(subjects)
        if len(distinct) != 1:
            return None  # nobody, or more than one: never pick
        subject = distinct.pop()
        tenant = await self._clinic(realm, subject)
        return Account(realm, subject, tenant) if tenant is not None else None

    async def _portal_subjects_by_mobile(self, digits: str) -> list[str]:
        """STAND-IN: no lookup by the chart's mobile number until Anand's database function
        exists (it returns the Keycloak subjects of active portal accounts whose chart has this
        number, across clinics). Until then a mobile number matches no account."""
        return []

    async def _clinic(self, realm: Realm, subject: str) -> UUID | None:
        if self._db is None:
            return None
        try:
            async with self._db.sessions() as s:
                if realm == "staff":
                    row = (await s.execute(_STAFF_ACCOUNT, {"sub": subject})).one_or_none()
                    ok = row is not None and row.is_active
                else:
                    row = (await s.execute(_PORTAL_ACCOUNT, {"sub": subject})).one_or_none()
                    ok = row is not None and row.status == "active"  # it has a password
        except DBAPIError:
            log.error("Password help couldn't look up an account's clinic")
            return None
        return row.tenant_id if ok and row is not None and row.tenant_id else None

    async def display_name(self, realm: Realm, subject: str) -> str | None:
        return await self._users(realm).display_name(subject)

    async def send_reset_email(self, realm: Realm, subject: str) -> None:
        await self._users(realm).send_update_password(subject)

    async def aclose(self) -> None:
        for users in self._realms.values():
            if users is not None:
                await users.aclose()
