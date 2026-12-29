"""Portal invitations by email (D124, amending D85 and ADR-0013 §3): core's side.

- **Issue** (`issue_email_invitation`, for createPortalInvitation, x-owner Vimal): in the staff
  request's tenant session, after the caller's chart check. The invitation goes to the email on
  the chart (none: 422 `/email` required), one open invitation per chart (a new one revokes the
  open one), none while the chart has a portal account (409), at most INVITES_PER_DAY a day per
  chart (429). It is queued through the outbox in the same transaction (partner `notification`,
  D25); the row starts with an unusable hash, so nothing can be redeemed until the email is sent.
- **Send** (integration/portal_invitation_email.py, in the worker): the token is made at send
  time, only its SHA-256 is stored (`InvitationStorage.prepare_email`), and the email carries the
  clinic's name and the link only (D81). The token is never logged, returned or kept.
- **Enrol** (`enroll_by_link`, for enrollInPortal): the token's hash and the date of birth are
  checked together by the database (`admin.redeem_portal_invitation`: single use, 7 days, the
  fifth wrong date of birth revokes the link). The account's username is the chart's email, the
  one the invitation went to; one account per chart. The realm, never our API, sets the password
  and the second factor (D3).

Every failure to enrol is the same answer (`link_refused`), so links, accounts and charts can't
be probed. Nothing here logs an address, a link, a token or a date of birth.

Storage (migration 0055, Anand, #825): `admin.portal_invitation.sent_to_hash` and
`.sent_to_masked` written at issue; `admin.patient_contact_email(patient)` for the chart's
address; `admin.prepare_portal_invitation_email(invitation, token_hmac)` (shri_integration only)
sets `email_token_hmac` and returns the address; `admin.redeem_portal_invitation` matches the
code or the link. All reached through `InvitationStorage` (SqlInvitationStorage).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol
from uuid import UUID, uuid4

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import (
    CORRELATION_SETTING,
    TENANT_ID_INFO_KEY,
    TENANT_SETTING,
    USER_SETTING,
    Database,
)
from app.core.errors import AppError, Conflict, ServiceUnavailable, ValidationFailed, field_error
from app.core.request_id import current_request_id

log = logging.getLogger(__name__)

INVITATION_HOURS = 7 * 24  # the link is valid for 7 days (D124)
INVITES_PER_DAY = 5  # per chart (D124: rate limits per chart)
TOKEN_BYTES = 32  # 256 bits; token_urlsafe gives 43 characters
PARTNER, MESSAGE_TYPE = "notification", "portal-invitation"


class TooManyInvitations(AppError):
    default_code = "rate-limited"


@dataclass(frozen=True)
class IssuedEmailInvitation:
    id: UUID
    sent_to: str  # masked: k•••@example.com
    issued_at: datetime
    expires_at: datetime


@dataclass(frozen=True)
class InvitationEmail:
    to: str
    clinic_name: str
    expires_at: datetime  # the invitation's own expiry (from issue): the email states it


# --------------------------------------------------------------------------- the token
def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def token_hash(token: str) -> str:
    """What is stored and compared: SHA-256 of a 256-bit random token (no key needed)."""
    return hashlib.sha256(b"shri-portal-invite:" + token.encode()).hexdigest()


ADDRESS_HASH_CONTEXT = b"shri-portal-invite-address:"


def address_hash(settings: Settings, address: str) -> str:
    """The address an invitation was sent to, as stored (``sent_to_hash``): HMAC-SHA256 under the
    server-held invitation secret, never a plain hash, since email addresses are easy to guess
    and a plain hash would let anyone who reads the table confirm one (as D96 keys the rate
    limiter's email). Normalized (trimmed, lower-case) first. No secret, no hash."""
    if settings.portal_invitation_secret is None:
        raise ServiceUnavailable("Portal invitations are not set up on this server")
    key = settings.portal_invitation_secret.get_secret_value().encode()
    return hmac.new(key, ADDRESS_HASH_CONTEXT + address.strip().lower().encode(),
                    hashlib.sha256).hexdigest()


def mask(address: str) -> str:
    """k•••@example.com: the first character of the local part and the domain."""
    local, _, domain = address.strip().partition("@")
    return f"{local[:1]}•••@{domain}" if local and domain else "•••"


def link_refused() -> ValidationFailed:
    """The one answer for every reason a link can't be used (enrollInPortal's 422)."""
    return ValidationFailed("We couldn't use that link", code="business-rule-violation",
                            errors=[field_error("body", "/invitationToken", "not-allowed-value")])


# ---------------------------------------------------------------- storage (Anand's, #85)
class InvitationStorage(Protocol):
    async def chart_email(self, db: AsyncSession, patient_id: UUID) -> str | None:
        """The chart's email (its first, by rank), or None."""
        ...

    async def account_status(self, db: AsyncSession, patient_id: UUID) -> str | None: ...

    async def invitations_today(self, db: AsyncSession, patient_id: UUID) -> int: ...

    async def replace_open(self, db: AsyncSession, *, invitation_id: UUID, tenant_id: UUID,
                           patient_id: UUID, user_id: UUID, placeholder_hash: str,
                           sent_to_hash: str, sent_to_masked: str, hours: int
                           ) -> tuple[datetime, datetime]:
        """Revoke the chart's open invitation and insert this one: (issued_at, expires_at)."""
        ...

    async def prepare_email(self, db: AsyncSession, invitation_id: UUID, token_hash: str
                            ) -> InvitationEmail | None:
        """In the worker: set the token's hash on an open invitation whose chart email is still
        the one it was sent to, and return the address and the clinic's name; None otherwise."""
        ...

    async def sent_to_hash(self, db: AsyncSession, invitation_id: UUID) -> str | None: ...


_CHART_EMAIL = text("SELECT admin.patient_contact_email(:patient)")
_ACCOUNT = text("SELECT status FROM admin.portal_account WHERE patient_id = :patient")
_TODAY = text("SELECT count(*) FROM admin.portal_invitation WHERE patient_id = :patient "
              "AND created_at > now() - interval '1 day'")
_REVOKE_OPEN = text(
    "UPDATE admin.portal_invitation SET revoked_at = now(), updated_at = now(), "
    "updated_by_user_id = :user WHERE patient_id = :patient AND used_at IS NULL "
    "AND revoked_at IS NULL")
_INSERT = text(
    "INSERT INTO admin.portal_invitation (id, tenant_id, patient_id, code_hmac, sent_to_hash, "
    "sent_to_masked, issued_by_user_id, expires_at, created_by_user_id, updated_by_user_id) "
    "VALUES (:id, :tenant, :patient, :hash, :sent_hash, :sent_masked, :user, "
    "now() + make_interval(hours => :hours), :user, :user) RETURNING created_at, expires_at")
_PREPARE = text("SELECT address, address_masked, clinic_name, expires_at "
                "FROM admin.prepare_portal_invitation_email(:id, :token_hash)")
_SENT_TO = text("SELECT sent_to_hash FROM admin.portal_invitation WHERE id = :id")


class SqlInvitationStorage:
    async def chart_email(self, db: AsyncSession, patient_id: UUID) -> str | None:
        found = (await db.execute(_CHART_EMAIL, {"patient": patient_id})).scalar_one_or_none()
        return str(found) if found else None

    async def account_status(self, db: AsyncSession, patient_id: UUID) -> str | None:
        found = (await db.execute(_ACCOUNT, {"patient": patient_id})).scalar_one_or_none()
        return str(found) if found else None

    async def invitations_today(self, db: AsyncSession, patient_id: UUID) -> int:
        return int((await db.execute(_TODAY, {"patient": patient_id})).scalar_one())

    async def replace_open(self, db: AsyncSession, *, invitation_id: UUID, tenant_id: UUID,
                           patient_id: UUID, user_id: UUID, placeholder_hash: str,
                           sent_to_hash: str, sent_to_masked: str, hours: int
                           ) -> tuple[datetime, datetime]:
        await db.execute(_REVOKE_OPEN, {"patient": patient_id, "user": user_id})
        row = (await db.execute(_INSERT, {
            "id": invitation_id, "tenant": tenant_id, "patient": patient_id,
            "hash": placeholder_hash, "sent_hash": sent_to_hash, "sent_masked": sent_to_masked,
            "user": user_id, "hours": hours})).one()
        return row.created_at, row.expires_at

    async def prepare_email(self, db: AsyncSession, invitation_id: UUID, token_hash: str
                            ) -> InvitationEmail | None:
        row = (await db.execute(_PREPARE, {"id": invitation_id, "token_hash": token_hash})
               ).one_or_none()
        # The database returns the chart's address now; the worker holds no secret, so the
        # address it was issued to is compared by its stored masked form (#571 review). A
        # removed or changed address is not sent; enrolment's keyed-hash check stays the guard.
        if row is None or not row.address or mask(str(row.address)) != row.address_masked:
            return None
        return InvitationEmail(str(row.address), str(row.clinic_name), row.expires_at)

    async def sent_to_hash(self, db: AsyncSession, invitation_id: UUID) -> str | None:
        found = (await db.execute(_SENT_TO, {"id": invitation_id})).scalar_one_or_none()
        return str(found) if found else None


# ----------------------------------------------------------------------------- issuing
async def issue_email_invitation(db: AsyncSession, settings: Settings, patient_id: UUID,
                                 user_id: UUID, *, storage: InvitationStorage | None = None
                                 ) -> IssuedEmailInvitation:
    """For createPortalInvitation, in the staff request's tenant session (tenant_db). The caller
    has checked the chart (ensure_chart_access, not merged), audits and commits; the email is
    queued in this transaction, so it goes out only if the invitation commits."""
    from app.integration.api import enqueue  # the outbox (D25)

    # Contract: 503 when not set up. The email flow needs the portal's address for the link (the
    # worker drops the email without it) and the invitation secret, which keys the address hash.
    if not settings.portal_invite_base_url or settings.portal_invitation_secret is None:
        raise ServiceUnavailable("Portal invitations are not set up on this server")
    store = storage or SqlInvitationStorage()
    tenant_id = db.info.get(TENANT_ID_INFO_KEY)
    if not isinstance(tenant_id, UUID):
        raise RuntimeError("issue_email_invitation needs a clinic session (tenant_db)")
    account = await store.account_status(db, patient_id)
    if account is not None:
        raise Conflict("This patient already has a portal account", currentState=account)
    address = await store.chart_email(db, patient_id)
    if address is None:
        raise ValidationFailed("The chart has no email address", code="business-rule-violation",
                               errors=[field_error("body", "/email", "required")])
    if await store.invitations_today(db, patient_id) >= INVITES_PER_DAY:
        raise TooManyInvitations("Too many invitations for this patient today; try tomorrow",
                                 headers={"Retry-After": str(24 * 60 * 60)})
    invitation_id = uuid4()
    issued, expires = await store.replace_open(
        db, invitation_id=invitation_id, tenant_id=tenant_id, patient_id=patient_id,
        user_id=user_id, placeholder_hash=token_hash(new_token()),  # never revealed: unusable
        sent_to_hash=address_hash(settings, address), sent_to_masked=mask(address),
        hours=INVITATION_HOURS)
    await enqueue(db, PARTNER, MESSAGE_TYPE, {"invitationId": str(invitation_id)},
                  idempotency_key=f"portal-invitation:{invitation_id}")
    return IssuedEmailInvitation(invitation_id, mask(address), issued, expires)


# ---------------------------------------------------------------------------- enrolment
_REDEEM = text("SELECT tenant_id, patient_id, invitation_id "
               "FROM admin.redeem_portal_invitation(:hmac, :birth_date)")
_NEW_ACCOUNT = text(
    "INSERT INTO admin.portal_account (id, tenant_id, keycloak_user_id, patient_id) "
    "VALUES (:id, :tenant, :kc, :patient)")


class Accounts(Protocol):
    async def create_user(self, email: str, *, email_verified: bool = ...) -> str: ...
    async def send_setup_email(self, user_id: str, *, email_verified: bool = ...) -> None: ...
    async def delete_user(self, user_id: str) -> None: ...


async def enroll_by_link(request: Request, token: str, birth_date: date, *,
                         storage: InvitationStorage | None = None) -> None:
    """enrollInPortal, in one transaction: redeem the link with the date of birth, check the
    chart's email is still the one the invitation went to, create the realm user (username = that
    email, verified by the link), record the account and its audit row. A failed redemption still
    commits, so wrong dates of birth count toward the lock. The realm user is deleted again if the
    transaction doesn't commit. Then Keycloak sends its set-password and second-factor email
    (STAND-IN for the set-password link, option 1 on #85)."""
    from app.core.portal_sign_in import EmailInUse, _write, security_row

    db: Database | None = request.app.state.db
    accounts: Accounts | None = getattr(request.app.state, "patient_accounts", None)
    settings: Settings = request.app.state.settings
    if db is None or accounts is None or settings.portal_invitation_secret is None:
        raise ServiceUnavailable("Enrolment is not available")
    store = storage or SqlInvitationStorage()
    async with db.sessions() as s:
        redeemed = (await s.execute(_REDEEM, {"hmac": token_hash(token),
                                              "birth_date": birth_date})).one_or_none()
        if redeemed is None:
            await s.commit()  # a wrong date of birth counted toward the fifth (D124)
            raise link_refused()
        for name, value in ((TENANT_SETTING, str(redeemed.tenant_id)), (USER_SETTING, ""),
                            (CORRELATION_SETTING, current_request_id() or "")):
            await s.execute(text("SELECT set_config(:n, :v, true)"), {"n": name, "v": value})
        address = await store.chart_email(s, redeemed.patient_id)
        sent_to = await store.sent_to_hash(s, redeemed.invitation_id)
        if (address is None or sent_to is None
                or not hmac.compare_digest(address_hash(settings, address), sent_to)
                or await store.account_status(s, redeemed.patient_id) is not None):
            await s.rollback()  # the address changed, or the chart has an account already
            raise link_refused()
        try:
            realm_user = await accounts.create_user(address, email_verified=True)
        except EmailInUse:
            await s.rollback()
            raise link_refused() from None
        account_id = uuid4()
        try:
            await s.execute(_NEW_ACCOUNT, {"id": account_id, "tenant": redeemed.tenant_id,
                                           "kc": realm_user, "patient": redeemed.patient_id})
            await _write(s, [security_row(request, redeemed.tenant_id, redeemed.patient_id,
                                          "create", "portal-account", account_id,
                                          reason="enrolled-by-email-link")])
            await s.commit()
        except BaseException:
            await s.rollback()
            try:
                await accounts.delete_user(realm_user)
            except ServiceUnavailable:
                log.error("Enrolment failed and its realm user couldn't be deleted (request %s)",
                          current_request_id())
            raise
    try:
        await accounts.send_setup_email(realm_user, email_verified=True)
    except ServiceUnavailable:
        log.error("The set-password email couldn't be sent; the patient can use Forgot password "
                  "(request %s)", current_request_id())
