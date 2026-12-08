"""Where password-help requests are kept (D123): the repository's final signature, and the
in-memory STAND-IN used until Anand's table `admin.password_reset_request` exists.

**Two implementations; `store_for()` is the one place that picks.** The in-memory stand-in (the
default) keeps everything in this process's memory, so a restart forgets every request
(acceptable on a demo server, where requests live 24 hours). The Postgres store
(password_help_sql.py) is chosen with PASSWORD_HELP_STORE=postgres once Anand's table lands.

The agreed table, which the Protocol mirrors: id, tenant_id, realm (staff | patient),
keycloak_subject (null for a request that matched no account), requested_at,
request_ip_prefix (/24 IPv4, /48 IPv6), status (pending | approved | declined | expired),
status_token_hash (unique), decided_by, decided_at, decline_reason_code, expires_at; at most
one pending request per (realm, keycloak_subject) where the subject isn't null. Core also needs
how the account was named, masked (`requested_with_kind`, `requested_with_display`), for the
administrator's screen: two columns to add (the report for Anand).

Rules every implementation keeps:
- **Never a login, a mobile number or a token.** Only the token's SHA-256 hash and the masked
  `requested_with_display` (a mobile number's last 4 digits; a username or email as given, which
  only an ADM of that clinic ever reads).
- **A request with no account** (unknown login, a mobile number on several accounts, or an
  account that already has an open request) has no subject and, for staff, no clinic: it is
  never listed, never decided, and is purged after it expires (PURGE_AFTER).
- **`create()` writes the request and its audit row together** (one transaction for the table;
  the stand-in writes the audit row first and keeps nothing if that fails).
"""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Literal, Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import Database

Realm = Literal["staff", "patient"]
Status = Literal["pending", "approved", "declined", "expired"]
LoginKind = Literal["username", "email", "mobile"]
DeclineReason = Literal["identity-not-confirmed", "not-requested-by-user", "duplicate", "other"]

REQUEST_LIFETIME = timedelta(hours=24)
# A request's token reads `expired` this long after the request expired, whether or not it
# named an account, so the two can't be told apart; then it is purged and reads `unavailable`.
PURGE_AFTER = timedelta(hours=24)


@dataclass(frozen=True)
class ResetRequest:
    """One row. `tenant_id` and `keycloak_subject` are None for a request with no account."""

    id: UUID
    tenant_id: UUID | None
    realm: Realm
    keycloak_subject: str | None
    requested_with_kind: LoginKind
    requested_with_display: str
    requested_at: datetime
    request_ip_prefix: str | None
    status: Status
    status_token_hash: str
    expires_at: datetime
    decided_by: UUID | None = None
    decided_at: datetime | None = None
    decline_reason_code: DeclineReason | None = None

    def status_at(self, now: datetime) -> Status:
        """The stored status, with a pending request past its expiry read as `expired`."""
        if self.status == "pending" and self.expires_at <= now:
            return "expired"
        return self.status


class OpenRequestExists(Exception):  # noqa: N818 (a state, not a failure)
    """The account already has a pending request (the one-pending-per-account constraint)."""


AuditWriter = Callable[[list[dict[str, Any]]], Awaitable[None]]


class PasswordResetStore(Protocol):
    """The repository the password-help flow uses. Public forms have no session yet, so
    `create`, `find_by_token_hash` and `purge_expired` open their own transaction (the table's
    SECURITY DEFINER functions); the administrator's methods take the request's tenant_db
    session, so a decision commits with its audit row."""

    async def create(self, request: ResetRequest, audit_rows: list[dict[str, Any]],
                     write_audit: AuditWriter) -> None:
        """Stores a new request and its audit rows together. Raises OpenRequestExists if
        `request.keycloak_subject` already has a pending, unexpired request in that realm."""

    async def find_by_token_hash(self, token_hash: str) -> ResetRequest | None:
        """The request a status token belongs to, account or not."""

    async def list_for_clinic(self, db: AsyncSession, tenant_id: UUID, status: Status | None,
                              now: datetime, offset: int, limit: int) -> list[ResetRequest]:
        """The clinic's requests with an account, pending first, then newest; `status` is the
        effective one (`ResetRequest.status_at`). At most `limit` rows from `offset`."""

    async def get_for_clinic(self, db: AsyncSession, tenant_id: UUID,
                             request_id: UUID) -> ResetRequest | None:
        """One of the clinic's requests with an account; None otherwise."""

    async def decide(self, db: AsyncSession, tenant_id: UUID, request_id: UUID,
                     status: Literal["approved", "declined"], decided_by: UUID, now: datetime,
                     reason: DeclineReason | None = None) -> ResetRequest | None:
        """Moves a pending, unexpired request to `status`; None if it isn't (any more)."""

    async def purge_expired(self, now: datetime) -> None:
        """Removes requests with no account once PURGE_AFTER has passed since they expired."""


class InMemoryPasswordResetStore:
    """STAND-IN for admin.password_reset_request (Anand): this process's memory only. The
    `db` sessions it is handed are not used; the audit rows still go to the database."""

    def __init__(self) -> None:
        self._rows: dict[UUID, ResetRequest] = {}
        self._by_hash: dict[str, UUID] = {}
        self._lock = asyncio.Lock()

    def _pending(self, realm: Realm, subject: str, now: datetime) -> bool:
        return any(r.realm == realm and r.keycloak_subject == subject
                   and r.status_at(now) == "pending" for r in self._rows.values())

    async def create(self, request: ResetRequest, audit_rows: list[dict[str, Any]],
                     write_audit: AuditWriter) -> None:
        async with self._lock:
            if request.keycloak_subject is not None and self._pending(
                    request.realm, request.keycloak_subject, request.requested_at):
                raise OpenRequestExists()
            if request.status_token_hash in self._by_hash:
                raise ValueError("status_token_hash is unique")
            await write_audit(audit_rows)  # fails closed: nothing is kept without its audit
            self._rows[request.id] = request
            self._by_hash[request.status_token_hash] = request.id

    async def find_by_token_hash(self, token_hash: str) -> ResetRequest | None:
        found = self._by_hash.get(token_hash)
        return self._rows.get(found) if found else None

    async def list_for_clinic(self, db: AsyncSession, tenant_id: UUID, status: Status | None,
                              now: datetime, offset: int, limit: int) -> list[ResetRequest]:
        rows = [r for r in self._rows.values()
                if r.tenant_id == tenant_id and r.keycloak_subject is not None
                and (status is None or r.status_at(now) == status)]
        rows.sort(key=lambda r: (r.status_at(now) != "pending",
                                 -r.requested_at.timestamp(), str(r.id)))
        return rows[offset:offset + limit]

    async def get_for_clinic(self, db: AsyncSession, tenant_id: UUID,
                             request_id: UUID) -> ResetRequest | None:
        row = self._rows.get(request_id)
        if row is None or row.tenant_id != tenant_id or row.keycloak_subject is None:
            return None
        return row

    async def decide(self, db: AsyncSession, tenant_id: UUID, request_id: UUID,
                     status: Literal["approved", "declined"], decided_by: UUID, now: datetime,
                     reason: DeclineReason | None = None) -> ResetRequest | None:
        async with self._lock:
            row = await self.get_for_clinic(db, tenant_id, request_id)
            if row is None or row.status_at(now) != "pending":
                return None
            decided = replace(row, status=status, decided_by=decided_by, decided_at=now,
                              decline_reason_code=reason)
            self._rows[request_id] = decided
            return decided

    async def purge_expired(self, now: datetime) -> None:
        async with self._lock:
            for row in [r for r in self._rows.values() if r.keycloak_subject is None
                        and r.expires_at + PURGE_AFTER <= now]:
                del self._rows[row.id]
                self._by_hash.pop(row.status_token_hash, None)


def store_for(settings: Settings, db: Database | None = None) -> PasswordResetStore:
    """The one place that picks the store: the in-memory stand-in by default; the Postgres store
    (password_help_sql.py) with PASSWORD_HELP_STORE=postgres, once admin.password_reset_request
    exists (Anand)."""
    if settings.password_help_store == "postgres":  # noqa: S105 (a store name)
        if db is None:
            raise RuntimeError("PASSWORD_HELP_STORE=postgres needs the database")
        from app.core.password_help_sql import SqlPasswordResetStore  # it imports this module
        return SqlPasswordResetStore(db)
    return InMemoryPasswordResetStore()
