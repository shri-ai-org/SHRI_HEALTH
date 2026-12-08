"""The Postgres-backed password-help store (D123): `PasswordResetStore` on
admin.password_reset_request, replacing the in-memory stand-in once Anand's table lands.

**STAND-IN SIGNATURES:** the table and its functions are Anand's, after the demo (#85,
7432430607 and his 7377463860). It is chosen only with `PASSWORD_HELP_STORE=postgres`, set
once his migration has landed (every call fails before that); the names below are the ones
proposed, and follow his once the migration exists.

- **Public calls** (no session yet: the request form, the status read, the purge) run as
  `shri_app` with no clinic set, through SECURITY DEFINER functions, each in its own
  transaction: `admin.create_password_reset_request(...)` (refuses a second pending request for
  one account inside the function: SQLSTATE P0001, constraint `password_reset_request_open`),
  `admin.find_password_reset_request(token_hash)` and `admin.purge_password_reset_requests(at)`.
- **The administrator's calls** read and update the table in the request's tenant_db session,
  so row-level security keeps them to the clinic and a decision commits with core's audit row.
- The audit row of a new request is written before the request is stored, as the stand-in does:
  without its audit row nothing is kept.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import Database
from app.core.password_help_store import (
    PURGE_AFTER,
    AuditWriter,
    DeclineReason,
    OpenRequestExists,
    ResetRequest,
    Status,
)

OPEN_CONSTRAINT = "password_reset_request_open"
_COLUMNS = ("id, tenant_id, realm, keycloak_subject, requested_with_kind, requested_with_display, "
            "requested_at, request_ip_prefix, status, status_token_hash, expires_at, "
            "decided_by_user_id AS decided_by, decided_at, decline_reason_code")

_CREATE = text(
    "SELECT admin.create_password_reset_request(:id, :tenant_id, :realm, :keycloak_subject, "
    ":kind, :display, :requested_at, :ip_prefix, :token_hash, :expires_at)")
_FIND = text(f"SELECT {_COLUMNS} FROM admin.find_password_reset_request(:token_hash)")  # noqa: S608 (constants only)
_PURGE = text("SELECT admin.purge_password_reset_requests(:before)")
# The administrator's reads: the clinic's requests with an account (RLS adds the clinic too).
_EFFECTIVE = ("CASE WHEN status = 'pending' AND expires_at <= :now THEN 'expired' "
              "ELSE status END")
_LIST = text(  # noqa: S608 (module constants only; values are bound)
    f"SELECT {_COLUMNS} FROM admin.password_reset_request WHERE tenant_id = :tenant "  # noqa: S608 (constants only)
    "AND keycloak_subject IS NOT NULL "
    f"AND (CAST(:status AS text) IS NULL OR {_EFFECTIVE} = :status) "
    f"ORDER BY ({_EFFECTIVE}) <> 'pending', requested_at DESC, id "
    "LIMIT :limit OFFSET :offset")
_GET = text(  # noqa: S608 (module constants only; values are bound)
    f"SELECT {_COLUMNS} FROM admin.password_reset_request WHERE id = :id "  # noqa: S608 (constants only)
    "AND tenant_id = :tenant AND keycloak_subject IS NOT NULL")
_DECIDE = text(  # noqa: S608 (module constants only; values are bound)
    "UPDATE admin.password_reset_request SET status = :status, decided_by_user_id = :by, "  # noqa: S608 (constants only)
    "decided_at = :now, decline_reason_code = :reason WHERE id = :id AND tenant_id = :tenant "
    "AND keycloak_subject IS NOT NULL AND status = 'pending' AND expires_at > :now "
    f"RETURNING {_COLUMNS}")


def _row(mapping: Any) -> ResetRequest:
    return ResetRequest(**dict(mapping))


def _is_open_request(error: DBAPIError) -> bool:
    cause = getattr(error.orig, "__cause__", None) or error.orig
    diag = getattr(cause, "diag", None)
    name = getattr(diag, "constraint_name", None) or getattr(cause, "constraint_name", None)
    return name == OPEN_CONSTRAINT


class SqlPasswordResetStore:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def create(self, request: ResetRequest, audit_rows: list[dict[str, Any]],
                     write_audit: AuditWriter) -> None:
        await write_audit(audit_rows)  # fails closed: nothing is kept without its audit
        async with self._db.sessions() as s:
            try:
                await s.execute(_CREATE, {
                    "id": request.id, "tenant_id": request.tenant_id, "realm": request.realm,
                    "keycloak_subject": request.keycloak_subject,
                    "kind": request.requested_with_kind,
                    "display": request.requested_with_display,
                    "requested_at": request.requested_at,
                    "ip_prefix": request.request_ip_prefix,
                    "token_hash": request.status_token_hash, "expires_at": request.expires_at})
            except DBAPIError as error:
                await s.rollback()
                if _is_open_request(error):
                    raise OpenRequestExists() from None
                raise
            await s.commit()

    async def find_by_token_hash(self, token_hash: str) -> ResetRequest | None:
        async with self._db.sessions() as s:
            found = (await s.execute(_FIND, {"token_hash": token_hash})).mappings().first()
            await s.commit()
        return _row(found) if found else None

    async def list_for_clinic(self, db: AsyncSession, tenant_id: UUID, status: Status | None,
                              now: datetime, offset: int, limit: int) -> list[ResetRequest]:
        rows = (await db.execute(_LIST, {"tenant": tenant_id, "status": status, "now": now,
                                         "limit": limit, "offset": offset})).mappings().all()
        return [_row(r) for r in rows]

    async def get_for_clinic(self, db: AsyncSession, tenant_id: UUID,
                             request_id: UUID) -> ResetRequest | None:
        found = (await db.execute(_GET, {"id": request_id, "tenant": tenant_id})
                 ).mappings().first()
        return _row(found) if found else None

    async def decide(self, db: AsyncSession, tenant_id: UUID, request_id: UUID,
                     status: Literal["approved", "declined"], decided_by: UUID, now: datetime,
                     reason: DeclineReason | None = None) -> ResetRequest | None:
        found = (await db.execute(_DECIDE, {"id": request_id, "tenant": tenant_id,
                                            "status": status, "by": decided_by, "now": now,
                                            "reason": reason})).mappings().first()
        return _row(found) if found else None

    async def purge_expired(self, now: datetime) -> None:
        async with self._db.sessions() as s:
            await s.execute(_PURGE, {"before": now - PURGE_AFTER})
            await s.commit()
