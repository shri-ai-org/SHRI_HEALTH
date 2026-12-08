"""Demo-only password help, "Forgot password?" (D123; contract operations requestPasswordHelp,
getPasswordHelpStatus, requestPortalPasswordHelp, getPortalPasswordHelpStatus,
listPasswordResetRequests, approvePasswordResetRequest and declinePasswordResetRequest; x-owner
thulasi). The routes are password_help_api.py; storage is password_help_store.py (a stand-in
until Anand's table); Keycloak is password_help_keycloak.py.

The rules:
- **Off unless PASSWORD_HELP=true with SHRI_DEMO=true outside production;** the API refuses to
  start otherwise (Settings). Off, the routes aren't there (404).
- **The forms are public:** `Origin` must be the app's host (staff: ALLOWED_ORIGINS; patients:
  PORTAL_ORIGIN), an Idempotency-Key is required, and requests are rate-limited per client IP
  and per login. The limiter keeps only an HMAC of the login under this process's random key.
- **The same answer for any valid input:** 200 with a fresh `statusToken` (256 random bits),
  shown once; only its SHA-256 hash is kept, and it expires with the request after 24 hours. A
  login that names no account, a mobile number on several portal accounts, or an account that
  already has an open request gets a request with no account: it reads `waiting`, then
  `expired`, is never listed for an administrator and is purged afterwards.
- **The status page reads a token from a POST body only;** an unknown or malformed token reads
  `unavailable`, and nothing in the answer says whether an account exists.
- **ADM approves or declines** (`password-resets:approve`); only a pending request can be
  decided (409 with `currentState`). Approving asks Keycloak to send its own UPDATE_PASSWORD
  email with a short link; the API never sees a password or a link (D3).
- **Never logged or audited:** the login, the mobile number, the token. A request is audited
  as `security` with actor `anonymous`; a decision as `security` by the administrator.

Per process, like the demo sign-in's guard: the counters and the replay window live in this
process's memory (the API runs as one process until the shared store exists).
"""

import hashlib
import hmac
import ipaddress
import logging
import re
import secrets
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core import audit
from app.core.config import Settings
from app.core.db import Database
from app.core.errors import AppError, Conflict, Forbidden, NotFound, ServiceUnavailable
from app.core.idempotency import HEADER, IdempotencyKeyMissing, parse_key
from app.core.lifecycle import on_shutdown
from app.core.password_help_keycloak import (
    AccountDirectory,
    KeycloakDirectory,
    patient_realm_users,
    staff_realm_users,
)
from app.core.password_help_store import (
    PURGE_AFTER,
    REQUEST_LIFETIME,
    DeclineReason,
    LoginKind,
    OpenRequestExists,
    PasswordResetStore,
    Realm,
    ResetRequest,
    Status,
    store_for,
)
from app.core.public_form import RateLimiter, origin_matches
from app.core.request_id import current_request_id
from app.core.safe_logging import log_failure

log = logging.getLogger(__name__)

STORE = "password_help_store"  # app.state keys
DIRECTORY = "password_help_directory"
GUARD = "password_help_guard"

REPLAY_SECONDS = 600  # a retry with the same Idempotency-Key gets the same answer this long
MAX_TRACKED = 20_000
ENTITY = "password-reset-requests"
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{16,128}$")
_E164_DIGITS = re.compile(r"^[1-9][0-9]{7,14}$")
_PHONE_TYPED = re.compile(r"^\+?[0-9 ().-]{10,25}$")
_STAFF_NAMES = text("SELECT id, display_name, username FROM admin.app_user WHERE id = ANY(:ids)")


class TooManyPasswordHelpRequests(AppError):
    default_code = "rate-limited"


class RequestInProgress(AppError):
    default_code = "idempotency-request-in-progress"


class KeyReused(AppError):
    default_code = "idempotency-key-reused"


# ------------------------------------------------------------------------------ the guard
@dataclass
class _Replay:
    fingerprint: str
    at: float
    body: dict[str, Any] | None = None  # None while the first request is still running


class PasswordHelpGuard:
    """Rate limits per IP and per login, and the forms' Idempotency-Key. Logins are kept only as
    an HMAC under this process's own random key, never as typed. A finished request's answer is
    kept in memory for REPLAY_SECONDS so a retry gets the same token; nothing is written to disk."""

    def __init__(self, settings: Settings, clock: Callable[[], float] = time.monotonic) -> None:
        window = settings.password_help_window_seconds
        self._key = secrets.token_bytes(32)
        self._clock = clock
        self.limiter = RateLimiter({
            "ip": (settings.password_help_ip_limit, window),
            "login": (settings.password_help_login_limit, window),
            "status": (settings.password_help_status_ip_limit, window),
        }, clock)
        self._replays: OrderedDict[str, _Replay] = OrderedDict()

    def _mac(self, *parts: str) -> str:
        return hmac.new(self._key, "\x00".join(parts).encode(), hashlib.sha256).hexdigest()

    def login_key(self, realm: Realm, login: str) -> str:
        return self._mac("login", realm, login)

    @staticmethod
    def _limited(wait: int | None) -> None:
        if wait is not None:
            raise TooManyPasswordHelpRequests("Too many requests; try again later",
                                              headers={"Retry-After": str(wait)})

    def check_request(self, ip: str, login_key: str) -> None:
        self._limited(self.limiter.hit("ip", ip))
        self._limited(self.limiter.hit("login", login_key))

    def check_status(self, ip: str) -> None:
        self._limited(self.limiter.hit("status", ip))

    def _forget_old(self, now: float) -> None:
        while self._replays:
            key, entry = next(iter(self._replays.items()))
            if entry.at > now - REPLAY_SECONDS and len(self._replays) <= MAX_TRACKED:
                break
            del self._replays[key]

    def claim(self, realm: Realm, ip: str, raw_key: str | None,
              login_key: str) -> tuple[str, dict[str, Any] | None]:
        """(replay slot, a finished answer to send again or None). 400 without a key, 422 for a
        malformed key or the same key with another login, 409 while the first still runs."""
        if raw_key is None:
            raise IdempotencyKeyMissing("This request needs an Idempotency-Key header")
        slot = self._mac("replay", realm, ip, parse_key(raw_key))
        now = self._clock()
        self._forget_old(now)
        entry = self._replays.get(slot)
        if entry is not None:
            if not hmac.compare_digest(entry.fingerprint, login_key):
                raise KeyReused("This Idempotency-Key was used with a different request")
            if entry.body is None:
                raise RequestInProgress("A request with this Idempotency-Key is still running")
            return slot, dict(entry.body)
        return slot, None

    def hold(self, slot: str, login_key: str) -> None:
        self._replays[slot] = _Replay(login_key, self._clock())

    def finish(self, slot: str, body: dict[str, Any]) -> None:
        entry = self._replays.get(slot)
        if entry is not None:
            entry.body = dict(body)

    def release(self, slot: str) -> None:
        self._replays.pop(slot, None)


# --------------------------------------------------------------------------- the login
def normalize_mobile(typed: str) -> str | None:
    """E.164 digits without the `+`, a 10-digit number read as a U.S. one; None otherwise."""
    if not _PHONE_TYPED.fullmatch(typed):
        return None
    digits = re.sub(r"[^0-9]", "", typed)
    if len(digits) == 10:
        digits = "1" + digits
    return digits if _E164_DIGITS.fullmatch(digits) else None


def classify(realm: Realm, login: str) -> tuple[LoginKind, str]:
    """(kind, normalized login). Staff give a username or an email; patients may also give the
    chart's mobile number."""
    value = login.strip()
    if realm == "patient":
        digits = normalize_mobile(value)
        if digits is not None:
            return "mobile", digits
    return ("email" if "@" in value else "username"), value.lower()


def masked(kind: LoginKind, login: str) -> str:
    """What the administrator sees: a mobile number's last 4 digits only."""
    return f"•••• {login[-4:]}" if kind == "mobile" else login[:254]


def ip_prefix(request: Request) -> str | None:
    """/24 for IPv4, /48 for IPv6: never the whole address."""
    host = audit._client_ip(request)
    if host is None:
        return None
    address = ipaddress.ip_address(host)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    bits = 24 if address.version == 4 else 48
    return str(ipaddress.ip_network(f"{address}/{bits}", strict=False))


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _time(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _now() -> datetime:
    return datetime.now(UTC)


# ------------------------------------------------------------------------------- audit
def _request_row(request: Request, row: ResetRequest) -> dict[str, Any]:
    """The request's audit row: who asked is anonymous; never the login or the token. With an
    account, a `create` in the account's clinic. With none there is no clinic, and a clinic-less
    security row may only be `login` or `access-denied` (0005's platform_security_insert): an
    `access-denied` (outcome `denied`), as for a refused demo sign-in. The requester never sees
    either, so the answer stays the same."""
    known = row.tenant_id is not None
    return {"tenant_id": row.tenant_id, "actor_type": "anonymous", "actor_user_id": None,
            "actor_display": None, "action": "create" if known else "access-denied",
            "outcome": "success" if known else "denied",
            "category": "security", "entity_type": ENTITY, "entity_id": str(row.id),
            "patient_id": None, "purpose_of_use": None,
            "reason": (f"password-help-requested:{row.realm}" if known
                       else f"password-help-no-account:{row.realm}"),
            "source_ip": audit._client_ip(request),
            "user_agent": (request.headers.get("user-agent") or "")[:300] or None,
            "correlation_id": current_request_id()}


def _inserter(rows: list[dict[str, Any]]) -> Callable[[Session], None]:
    def insert(sync: Session) -> None:
        audit.insert_rows(sync.connection(), rows)

    return insert


async def write_audit(request: Request, rows: list[dict[str, Any]]) -> None:
    """Writes the rows as shri_app, in their own transaction: in the clinic's scope (no staff
    user) when they name one, else clinic-less. Fails closed (no database, or the write fails:
    the request fails and nothing is kept)."""
    db: Database | None = request.app.state.db
    if db is None:
        raise ServiceUnavailable("Password help is not available")
    for clinic in dict.fromkeys(r["tenant_id"] for r in rows):
        mine = [r for r in rows if r["tenant_id"] == clinic]
        session = (db.system_session(clinic, current_request_id()) if clinic is not None
                   else db.sessions())
        async with session as s:
            await s.run_sync(_inserter(mine))
            await s.commit()


# ------------------------------------------------------------------------------ helpers
def _state(request: Request) -> tuple[PasswordResetStore, AccountDirectory, PasswordHelpGuard]:
    app_state = request.app.state
    store: PasswordResetStore | None = getattr(app_state, STORE, None)
    directory: AccountDirectory | None = getattr(app_state, DIRECTORY, None)
    guard: PasswordHelpGuard | None = getattr(app_state, GUARD, None)
    if store is None or directory is None or guard is None:
        raise ServiceUnavailable("Password help is not available")
    return store, directory, guard


def client_ip(request: Request) -> str:
    return audit._client_ip(request) or "unknown"


def require_origin(request: Request, realm: Realm) -> None:
    """403 `csrf-check-failed` unless `Origin` is the app's own host: the staff app's
    (ALLOWED_ORIGINS) or the portal's (PORTAL_ORIGIN), exactly."""
    settings: Settings = request.app.state.settings
    allowed = settings.allowed_origins if realm == "staff" else (
        [settings.portal_origin] if settings.portal_origin else [])
    origin = request.headers.get("origin")
    if not any(origin_matches(origin, host) for host in allowed):
        raise Forbidden("Requests are accepted only from the app", code="csrf-check-failed")


# ------------------------------------------------------------------------ the request
async def request_help(request: Request, realm: Realm, login: str) -> dict[str, Any]:
    """The public form: the same answer for any valid input, with a fresh token."""
    require_origin(request, realm)
    store, directory, guard = _state(request)
    kind, normalized = classify(realm, login)
    login_key = guard.login_key(realm, normalized)
    ip = client_ip(request)
    slot, finished = guard.claim(realm, ip, request.headers.get(HEADER), login_key)
    if finished is not None:
        request.state.password_help_replayed = True
        return finished
    guard.check_request(ip, login_key)
    guard.hold(slot, login_key)
    try:
        body = await _create(request, store, directory, realm, kind, normalized)
    except BaseException:
        guard.release(slot)
        raise
    guard.finish(slot, body)
    return body


async def _create(request: Request, store: PasswordResetStore, directory: AccountDirectory,
                  realm: Realm, kind: LoginKind, login: str) -> dict[str, Any]:
    now = _now()
    try:
        account = await directory.find(realm, kind, login)
    except Exception:  # noqa: BLE001 (Keycloak down: the same answer, matching no account)
        log_failure(log, "Password help couldn't look up an account (request %s)",
                    current_request_id())
        account = None
    if account is not None and account.realm != realm:
        account = None
    token = secrets.token_urlsafe(32)  # 256 bits; only its hash is kept
    row = ResetRequest(
        id=uuid4(), tenant_id=account.tenant_id if account else None, realm=realm,
        keycloak_subject=account.subject if account else None, requested_with_kind=kind,
        requested_with_display=masked(kind, login) if account else "",
        requested_at=now, request_ip_prefix=ip_prefix(request), status="pending",
        status_token_hash=token_hash(token), expires_at=now + REQUEST_LIFETIME)

    async def writer(rows: list[dict[str, Any]]) -> None:
        await write_audit(request, rows)

    try:
        await store.create(row, [_request_row(request, row)], writer)
    except OpenRequestExists:  # one open request per account: this one matches none
        row = replace(row, tenant_id=None, keycloak_subject=None, requested_with_display="")
        await store.create(row, [_request_row(request, row)], writer)
    await store.purge_expired(now)
    return {"statusToken": token, "expiresAt": _time(row.expires_at)}


# ------------------------------------------------------------------------- the status
async def read_status(request: Request, realm: Realm, token: str) -> dict[str, Any]:
    """The requester's view: never whether an account exists. `realm` is the form's: a token
    from the other form reads `unavailable`."""
    require_origin(request, realm)
    store, _directory, guard = _state(request)
    guard.check_status(client_ip(request))
    if not _TOKEN.fullmatch(token):
        return {"status": "unavailable"}
    row = await store.find_by_token_hash(token_hash(token))
    now = _now()
    if row is None or row.realm != realm or now >= row.expires_at + PURGE_AFTER:
        return {"status": "unavailable"}
    status = row.status_at(now)
    if status == "pending":
        return {"status": "waiting", "expiresAt": _time(row.expires_at)}
    if status == "approved":
        settings: Settings = request.app.state.settings
        link = timedelta(seconds=settings.password_help_link_seconds)
        link_ends = (row.decided_at or now) + link
        return {"status": "expired" if now >= link_ends else "approved"}
    return {"status": status}


# ---------------------------------------------------------------------- administrators
async def _names(db: AsyncSession, ids: set[UUID]) -> dict[UUID, str]:
    if not ids:
        return {}
    rows = await db.execute(_STAFF_NAMES, {"ids": list(ids)})
    return {r.id: (r.display_name or r.username or "")[:200] for r in rows}


async def _view(directory: AccountDirectory, row: ResetRequest, now: datetime,
                names: dict[UUID, str]) -> dict[str, Any]:
    """The administrator's view of one request: never a token, a password or a link."""
    try:
        name = await directory.display_name(row.realm, row.keycloak_subject or "")
    except Exception:  # noqa: BLE001 (the list still shows the request)
        log_failure(log, "Password help couldn't read an account's name (request %s)",
                    current_request_id())
        name = None
    item: dict[str, Any] = {
        "id": str(row.id), "realm": row.realm,
        "accountDisplayName": name or ("Staff account" if row.realm == "staff"
                                       else "Patient account"),
        "requestedWith": {"kind": row.requested_with_kind,
                          "display": row.requested_with_display},
        "requestedAt": _time(row.requested_at), "expiresAt": _time(row.expires_at),
        "status": row.status_at(now)}
    if row.request_ip_prefix:
        item["requestIpPrefix"] = row.request_ip_prefix
    if row.decided_at is not None:
        item["decidedAt"] = _time(row.decided_at)
    if row.decided_by is not None:
        item["decidedBy"] = {"id": str(row.decided_by),
                             "displayName": names.get(row.decided_by) or "Administrator"}
    if row.decline_reason_code is not None:
        item["declineReasonCode"] = row.decline_reason_code
    return item


async def list_requests(request: Request, db: AsyncSession, tenant_id: UUID,
                        status: Status | None, offset: int, limit: int) -> list[dict[str, Any]]:
    """Up to `limit` + 1 of the clinic's requests with an account (the caller pages)."""
    store, directory, _guard = _state(request)
    now = _now()
    rows = await store.list_for_clinic(db, tenant_id, status, now, offset, limit + 1)
    names = await _names(db, {r.decided_by for r in rows if r.decided_by})
    audit.audit_detail(request, action="read")
    return [await _view(directory, r, now, names) for r in rows]


async def _pending(store: PasswordResetStore, db: AsyncSession, tenant_id: UUID,
                   request_id: UUID, now: datetime) -> ResetRequest:
    row = await store.get_for_clinic(db, tenant_id, request_id)
    if row is None:
        raise NotFound("No such request")
    if row.status_at(now) != "pending":
        raise Conflict("Only a pending request can be decided",
                       currentState=row.status_at(now))
    return row


async def decide(request: Request, db: AsyncSession, tenant_id: UUID, user_id: UUID,
                 request_id: UUID, decision: Literal["approved", "declined"],
                 reason: DeclineReason | None = None) -> dict[str, Any]:
    """Approve (Keycloak's reset email first; if Keycloak refuses, 503 and the request stays
    pending) or decline (nothing is sent). Committed with its audit row."""
    store, directory, _guard = _state(request)
    now = _now()
    row = await _pending(store, db, tenant_id, request_id, now)
    if decision == "approved":
        if row.keycloak_subject is None:  # never listed, so never reachable; kept as a guard
            raise NotFound("No such request")
        await directory.send_reset_email(row.realm, row.keycloak_subject)
    decided = await store.decide(db, tenant_id, request_id, decision, user_id, now, reason)
    if decided is None:  # decided or expired meanwhile
        await _pending(store, db, tenant_id, request_id, _now())
        raise Conflict("Only a pending request can be decided", currentState="expired")
    audit.audit_detail(request, action="update",
                       reason=(f"password-help-declined:{reason}" if decision == "declined"
                               else "password-help-approved"))
    names = await _names(db, {user_id})
    await db.commit()
    return await _view(directory, decided, now, names)


# ------------------------------------------------------------------------------- setup
def register_state(app: FastAPI, settings: Settings) -> None:
    """The store (stand-in), the accounts and the guard; only when password help is on."""
    staff, patient = staff_realm_users(settings), patient_realm_users(settings)
    if staff is None or patient is None:
        log.warning("Password help is on, but a realm's service account isn't configured; "
                    "requests for that realm match no account")
    directory = KeycloakDirectory(getattr(app.state, "db", None), staff, patient)
    on_shutdown(app, directory.aclose)
    setattr(app.state, STORE, store_for(settings, getattr(app.state, "db", None)))
    setattr(app.state, DIRECTORY, directory)
    setattr(app.state, GUARD, PasswordHelpGuard(settings))
