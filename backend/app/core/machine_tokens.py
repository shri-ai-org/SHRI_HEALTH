"""Machine tokens for the read-only /fhir API (D21, D22, D23): core's check behind the facade's
`machine_token_auth` and `fhir_db` seams (backend/app/fhir/api.py, Anand's).

- **The token:** an opaque bearer token, `shri_m_` plus 43 URL-safe characters (256 random
  bits), issued once to an outside system. Only its SHA-256 is stored; the token itself is
  never logged, audited or kept.
- **The check:** `Authorization: Bearer <token>`, looked up as `shri_fhir_reader`
  (FHIR_DATABASE_URL) through `admin.lookup_fhir_client(token_hash)`. **STAND-IN SIGNATURE**
  until Anand's migration (#85, 7432430607): SECURITY DEFINER, active clients only (not revoked,
  not expired), returning `(client_id, tenant_id, scopes)`. The clinic comes from that row only,
  never from the request (D21). A missing, malformed, unknown, revoked or expired token is the
  same 401, so tokens can't be probed.
- **The session:** `shri_fhir_reader` with the client's clinic, the client as the user and the
  request ID set on every transaction (the facade commits its audit rows mid-request), rolled
  back at the end. Row-level security decides what it reads (D22's restricted-chart policies).

The facade keeps its OperationOutcome errors (D22): it maps `MachineTokenRefused` (401) and
`ServiceUnavailable` (503) to them.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from fastapi import Depends, FastAPI, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.db import Database
from app.core.errors import ServiceUnavailable, Unauthorized
from app.core.lifecycle import on_shutdown
from app.core.request_id import current_request_id

PREFIX = "shri_m_"
_TOKEN = re.compile(r"^shri_m_[A-Za-z0-9_-]{43}$")
STATE = "machine_tokens"
_LOOKUP = text("SELECT client_id, tenant_id, scopes FROM admin.lookup_fhir_client(:token_hash)")


@dataclass(frozen=True)
class MachineClient:
    client_id: UUID
    tenant_id: UUID
    scopes: frozenset[str]


class MachineTokenRefused(Unauthorized):
    """Every reason a token can't be used: one answer."""


def new_token() -> tuple[str, str]:
    """(token to hand over once, its hash to store)."""
    token = PREFIX + secrets.token_urlsafe(32)
    return token, token_hash(token)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def bearer(authorization: str | None) -> str | None:
    """The token from `Authorization: Bearer …`, if well formed; None otherwise."""
    scheme, _, value = (authorization or "").strip().partition(" ")
    value = value.strip()
    if scheme.lower() != "bearer" or not _TOKEN.fullmatch(value):
        return None
    return value


class MachineTokens:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def authenticate(self, authorization: str | None) -> MachineClient:
        token = bearer(authorization)
        if token is None:
            raise MachineTokenRefused("A valid machine token is required",
                                      headers={"WWW-Authenticate": "Bearer"})
        async with self.db.sessions() as s:
            row = (await s.execute(_LOOKUP, {"token_hash": token_hash(token)})).first()
            await s.commit()  # the lookup records the client's last use
        if row is None:
            raise MachineTokenRefused("A valid machine token is required",
                                      headers={"WWW-Authenticate": "Bearer"})
        return MachineClient(row.client_id, row.tenant_id, frozenset(row.scopes or ()))

    def session(self, client: MachineClient) -> AsyncSession:
        return self.db.tenant_session(client.tenant_id, client.client_id, current_request_id())


def register(app: FastAPI, settings: Settings) -> None:
    """Only with FHIR_DATABASE_URL (shri_fhir_reader); otherwise /fhir answers 503."""
    machine = (MachineTokens(Database(settings, settings.fhir_database_url))
               if settings.fhir_database_url else None)
    setattr(app.state, STATE, machine)
    if machine is not None:
        on_shutdown(app, machine.db.dispose)


def _machine(request: Request) -> MachineTokens:
    found: MachineTokens | None = getattr(request.app.state, STATE, None)
    if found is None:
        raise ServiceUnavailable("The FHIR API is not available")
    return found


async def fhir_client(request: Request) -> MachineClient:
    """FastAPI dependency: the calling system, from its machine token (401 otherwise)."""
    return await _machine(request).authenticate(request.headers.get("authorization"))


async def fhir_session(request: Request, client: MachineClient = Depends(fhir_client)
                       ) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: the /fhir session as shri_fhir_reader in the client's clinic,
    rolled back at the end of the request (what the facade commits stays)."""
    session = _machine(request).session(client)
    try:
        yield session
    finally:
        await session.rollback()
        await session.close()


def describe(client: MachineClient) -> dict[str, Any]:
    """For the facade's AuthContext: the clinic, the client as the user, its scopes."""
    return {"tenant_id": client.tenant_id, "user_id": client.client_id,
            "roles": client.scopes, "correlation_id": current_request_id()}
