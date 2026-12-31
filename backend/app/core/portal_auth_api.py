"""The patient portal's sign-in routes (contract operations startPortalLogin, completePortalLogin,
getPortalSession, refreshPortalSession, signOutOfPortal, signOutOfPortalEverywhere,
listMyPortalSessions and enrollInPortal; x-owner thulasi).
The rules are in portal_sign_in.py. The demo server's signInToPortalForDemo (D121) is registered
only when its switch is on; its rules are in portal_demo_sign_in.py.

They audit themselves as security events (operations.SELF_AUDITED), with the patient as the
actor once known, and a clinic-less `access-denied` row for a refused enrolment (A47). The two
session-list operations (contract #859) run on portal_db as shri_portal, through Anand's
admin.portal_my_sessions and admin.portal_end_my_sessions (migration 0057), and are audited by
the portal trail like any portal read or write.
"""

import hashlib
import hmac
import json
import logging
from datetime import UTC, date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, Query, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit, cookies
from app.core import portal_demo_sign_in as demo
from app.core import portal_sign_in as portal
from app.core import sign_in_restart as restart
from app.core.admin_api import _decode as decode_cursor
from app.core.admin_api import _encode as encode_cursor
from app.core.audit import audit_detail
from app.core.config import Settings
from app.core.deps import PortalPatient, portal_db, require_patient
from app.core.errors import ServiceUnavailable, ValidationFailed, field_error
from app.core.portal_accounts_api import _realm as patient_realm
from app.core.public_form import require_portal_origin
from app.core.routing import API_PREFIX
from app.core.session import KeycloakRefused

log = logging.getLogger(__name__)
router = APIRouter(tags=["portal"])
# Included only when PORTAL_DEMO_SIGN_IN is on (D121); otherwise the path is a plain 404.
demo_router = APIRouter(tags=["portal"])
Patient = Annotated[PortalPatient, Depends(require_patient("authenticated"))]


def _keycloak(request: Request) -> portal.PortalKeycloak:
    keycloak: portal.PortalKeycloak | None = getattr(request.app.state, "portal_keycloak", None)
    if keycloak is None:
        raise ServiceUnavailable("The patient realm is unavailable")
    return keycloak


@router.get("/portal/auth/login", operation_id="startPortalLogin", status_code=302)
async def start_portal_login(request: Request) -> RedirectResponse:
    keycloak = _keycloak(request)
    key, state = request.app.state.portal_login_states.new()
    response = RedirectResponse(keycloak.login_redirect(state), status_code=302)
    cookies.put(response, request.app.state.settings, portal.PORTAL_LOGIN_COOKIE, key,
                samesite="lax", max_age=600)
    return response


def _bad_login(name: str) -> ValidationFailed:
    return ValidationFailed("The sign-in didn't match this login; start again",
                            errors=[field_error("query", name, "invalid-format")])


@router.get("/portal/auth/callback", operation_id="completePortalLogin", status_code=302)
async def complete_portal_login(
    request: Request,
    code: Annotated[str | None, Query(min_length=1, max_length=2048)] = None,
    state: Annotated[str | None, Query(min_length=1, max_length=256)] = None,
) -> Response:
    keycloak = _keycloak(request)
    # No matching login: a browser starts again (303, contract #309), an API client gets 422.
    browser = restart.browser_navigation(request)
    if code is None or state is None:  # Keycloak sent an error (access_denied, expired login)
        if browser:
            return restart.start_again(request, portal.PORTAL_LOGIN_COOKIE, "Portal")
        missing = [field_error("query", name, "required")
                   for name, value in (("code", code), ("state", state)) if value is None]
        raise ValidationFailed("1 field is invalid." if len(missing) == 1
                               else f"{len(missing)} fields are invalid.", errors=missing)
    login = request.app.state.portal_login_states.take(
        cookies.read(request, portal.PORTAL_LOGIN_COOKIE))
    if login is None or not hmac.compare_digest(state.encode(), login.state.encode()):
        if browser:
            return restart.start_again(request, portal.PORTAL_LOGIN_COOKIE, "Portal")
        raise _bad_login("state")
    try:
        tokens = await keycloak.exchange(code, login.verifier)
    except KeycloakRefused:
        raise _bad_login("code") from None
    keycloak.check_id_claims(tokens.id_claims, login.nonce)
    found = await portal.sign_in(request, keycloak, tokens)
    settings: Settings = request.app.state.settings
    response = RedirectResponse(settings.portal_after_login_path, status_code=302)
    portal.set_session_cookie(response, settings, found.token)  # a new ID at every sign-in
    cookies.remove(response, settings, portal.PORTAL_LOGIN_COOKIE, samesite="lax")
    return response


def _found(request: Request) -> portal.PortalSessionRow:
    found: portal.PortalSessionRow | None = getattr(request.state, portal.PORTAL_SESSION_STATE,
                                                     None)
    if found is None:  # the dev_header stand-in: there's no server session to show or end
        raise ServiceUnavailable("There is no sign-in session in this mode")
    return found


def _time(value: Any) -> str:
    return str(value.astimezone(UTC).isoformat().replace("+00:00", "Z"))


async def _session_body(request: Request, found: portal.PortalSessionRow) -> dict[str, Any]:
    settings: Settings = request.app.state.settings
    return {"patient": {"displayName": await portal.display_name(request, found)},
            "csrfToken": portal.csrf_token(settings, found.token),
            "idleExpiresAt": _time(found.idle_expires_at), "expiresAt": _time(found.expires_at)}


@router.get("/portal/auth/session", operation_id="getPortalSession")
async def get_portal_session(request: Request, patient: Patient) -> dict[str, Any]:
    return await _session_body(request, _found(request))


@router.post("/portal/auth/refresh", operation_id="refreshPortalSession")
async def refresh_portal_session(request: Request, patient: Patient) -> dict[str, Any]:
    # current_patient already moved the idle timer: this is a user-initiated request.
    found = _found(request)
    await portal.audit_refresh(request, found)
    return await _session_body(request, found)


# ------------------------------------------------------------------- the account's sessions
PortalDB = Annotated[AsyncSession, Depends(portal_db)]
Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[str | None, Query(max_length=512, pattern=r"^[A-Za-z0-9_-]+$")]
# Both functions take the account from app.current_tenant_id and app.current_patient_id, never
# from an argument (0057); the one argument says which row is this request's own session.
_MY_SESSIONS = text("SELECT id, current, created_at, last_active_at, idle_expires_at, expires_at "
                    "FROM admin.portal_my_sessions(:current)")
_END_MY_SESSIONS = text("SELECT session_id FROM admin.portal_end_my_sessions()")


@router.get("/portal/me/sessions", operation_id="listMyPortalSessions")
async def list_my_portal_sessions(request: Request, patient: Patient, db: PortalDB,
                                  limit: Limit = 25, cursor: Cursor = None) -> dict[str, Any]:
    """The account's live sessions, this one first. Never a token, a Keycloak session ID or
    where it was used from. Reading it doesn't move the idle timer
    (portal_sign_in._NOT_ACTIVITY)."""
    found = _found(request)
    offset = decode_cursor(cursor)
    rows = (await db.execute(_MY_SESSIONS, {"current": found.id})).all()
    audit_detail(request, action="read")
    await db.commit()  # writes the portal trail's read row
    items = [{"id": str(r.id), "current": r.current, "createdAt": _time(r.created_at),
              "lastActiveAt": _time(r.last_active_at), "idleExpiresAt": _time(r.idle_expires_at),
              "expiresAt": _time(r.expires_at)} for r in rows[offset:offset + limit + 1]]
    if len(items) > limit:
        return {"items": items[:limit], "nextCursor": encode_cursor(offset + limit)}
    return {"items": items}


@router.post("/portal/auth/logout-everywhere", operation_id="signOutOfPortalEverywhere",
             status_code=204)
async def sign_out_of_portal_everywhere(request: Request, patient: Patient,
                                        db: PortalDB) -> Response:
    """Ends every session of the account, this one included, in one transaction, then the realm
    user's sessions (as signOutOfPortal does for one, best effort: ours are ended either way, and
    they are what every portal request checks). One audit row, with the count."""
    found = _found(request)
    ended = (await db.execute(_END_MY_SESSIONS)).all()
    audit_detail(request, action="logout",
                 reason=f"signed out everywhere: {len(ended)} portal session(s) ended")
    await db.commit()
    realm_user = await portal.realm_user_id(request, found)
    if realm_user:  # a demo-phone sign-in (D121) has no realm account behind it
        try:
            await patient_realm(request).sign_out(realm_user)
        except ServiceUnavailable:
            log.warning("Patient realm sign-out not reached; the portal sessions are ended")
    response = Response(status_code=204)
    portal.clear_session_cookie(response, request.app.state.settings)
    return response


@router.post("/portal/auth/logout", operation_id="signOutOfPortal", status_code=204)
async def sign_out_of_portal(request: Request, patient: Patient) -> Response:
    found = _found(request)
    refresh_token = await portal.stored_refresh_token(request, found)
    await portal.revoke(request, found)
    if refresh_token:
        await _keycloak(request).end_session(refresh_token)
    response = Response(status_code=204)
    portal.clear_session_cookie(response, request.app.state.settings)
    return response


class EnrollmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invitation_code: str = Field(alias="invitationCode", min_length=12, max_length=14,
                                 pattern=r"^[0-9A-Za-z]{4}-?[0-9A-Za-z]{4}-?[0-9A-Za-z]{4}$")
    birth_date: date = Field(alias="birthDate")
    # The realm verifies the address before the first sign-in; this only refuses what can't be one.
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@router.post("/portal/enrollments", operation_id="enrollInPortal", status_code=204)
async def enroll_in_portal(request: Request, body: EnrollmentRequest) -> Response:
    """§3: the code, the date of birth and an email, from the portal host only. Every reason
    the code can't be used gets the same 422; a retry with the same Idempotency-Key and body
    gets the same 204."""
    require_portal_origin(request)
    guard: portal.EnrollmentGuard = request.app.state.enrollment_guard
    guard.attempt(audit._client_ip(request) or "unknown")
    key = request.headers.get("idempotency-key")
    body_hash = hashlib.sha256(json.dumps(
        {"c": portal.normalize_code(body.invitation_code) or body.invitation_code,
         "b": body.birth_date.isoformat(), "e": body.email.lower()},
        sort_keys=True).encode()).hexdigest()
    if guard.replayed(key, body_hash):
        return Response(status_code=204)
    try:
        await portal.enroll(request, body.invitation_code, body.birth_date, body.email)
    except ValidationFailed:
        await portal.audit_refused_enrollment(request)
        raise
    guard.finished(key, body_hash)
    return Response(status_code=204)


class DemoSignInRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mobile_number: str = Field(alias="mobileNumber", min_length=10, max_length=25,
                               pattern=r"^\+?[0-9 ().-]{10,25}$")
    birth_date: date = Field(alias="birthDate")


@demo_router.post("/portal/auth/demo-sign-in", operation_id="signInToPortalForDemo")
async def sign_in_to_portal_for_demo(request: Request, body: DemoSignInRequest) -> Response:
    """D121, demo servers only: the mobile number and date of birth, from the portal host only;
    rate-limited per IP and per number; every refusal the same 401 (#458), audited without
    the number or the date of birth. A match gets a new portal session (cookie) and the
    session's body."""
    require_portal_origin(request)
    guard: demo.DemoSignInGuard = request.app.state.demo_sign_in_guard
    guard.attempt(audit._client_ip(request) or "unknown", body.mobile_number)
    try:
        found = await demo.sign_in(request, body.mobile_number, body.birth_date)
    except demo.DemoSignInRefused:
        await demo.audit_refused(request)
        raise
    response = JSONResponse(await _session_body(request, found))  # no-store: the middleware
    portal.set_session_cookie(response, request.app.state.settings, found.token)
    return response


def register(app: FastAPI, settings: Settings) -> None:
    app.include_router(router, prefix=API_PREFIX)
    if settings.portal_demo_sign_in:  # Settings refuses it outside a demo server (D121)
        app.state.demo_sign_in_guard = demo.guard_for(settings)
        app.include_router(demo_router, prefix=API_PREFIX)
