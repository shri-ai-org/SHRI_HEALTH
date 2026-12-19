"""Machine tokens for /fhir (core/machine_tokens.py): the token's shape, one 401 for every bad
token (malformed ones never reach the database), the lookup by hash only, the client's clinic
from the row, the session in that clinic, and 503 when /fhir isn't configured. Synthetic IDs
only; the lookup is a recording session until Anand's function lands."""

from __future__ import annotations

import hashlib
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core import machine_tokens as mt
from app.core.errors import install_error_handlers

CLIENT, CLINIC = uuid4(), uuid4()


class _Result:
    def __init__(self, row: Any) -> None:
        self.row = row

    def first(self) -> Any:
        return self.row


class FakeSession:
    def __init__(self, row: Any) -> None:
        self.row = row
        self.calls: list[dict[str, Any]] = []

    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def execute(self, statement: Any, params: dict[str, Any]) -> _Result:
        self.calls.append(params)
        return _Result(self.row)

    async def commit(self) -> None:
        return None


class FakeDatabase:
    def __init__(self, row: Any) -> None:
        self.session = FakeSession(row)
        self.scoped: list[tuple[Any, ...]] = []

    def sessions(self) -> FakeSession:
        return self.session

    def tenant_session(self, *args: Any) -> str:
        self.scoped.append(args)
        return "session"


def _tokens(row: Any) -> tuple[mt.MachineTokens, FakeDatabase]:
    db = FakeDatabase(row)
    return mt.MachineTokens(db), db  # type: ignore[arg-type]


def _row() -> SimpleNamespace:
    return SimpleNamespace(client_id=CLIENT, tenant_id=CLINIC, scopes=["patient/*.read"])


def test_a_new_token_is_256_bits_with_its_hash() -> None:
    token, digest = mt.new_token()
    assert mt.bearer(f"Bearer {token}") == token
    assert digest == hashlib.sha256(token.encode()).hexdigest()
    assert mt.new_token()[0] != token


@pytest.mark.parametrize("header", [None, "", "Bearer", "Basic abc", "Bearer shri_m_short",
                                    "Bearer " + "x" * 50, "Bearer shri_m_" + "!" * 43])
async def test_a_malformed_token_is_401_without_a_lookup(header: str | None) -> None:
    tokens, db = _tokens(_row())
    with pytest.raises(mt.MachineTokenRefused):
        await tokens.authenticate(header)
    assert db.session.calls == []


async def test_an_unknown_revoked_or_expired_token_is_the_same_401() -> None:
    tokens, db = _tokens(None)
    token, digest = mt.new_token()
    with pytest.raises(mt.MachineTokenRefused) as refused:
        await tokens.authenticate(f"Bearer {token}")
    assert refused.value.headers == {"WWW-Authenticate": "Bearer"}
    assert db.session.calls == [{"token_hash": digest}]  # only the hash leaves core


async def test_a_known_token_gives_its_client_and_clinic() -> None:
    tokens, db = _tokens(_row())
    token, _ = mt.new_token()
    client = await tokens.authenticate(f"bearer {token}")
    assert client == mt.MachineClient(CLIENT, CLINIC, frozenset({"patient/*.read"}))
    tokens.session(client)
    assert db.scoped[0][:2] == (CLINIC, CLIENT)


def _app(machine: mt.MachineTokens | None) -> TestClient:
    app = FastAPI()
    install_error_handlers(app)
    setattr(app.state, mt.STATE, machine)

    @app.get("/fhir/metadata")
    async def metadata(client: mt.MachineClient = Depends(mt.fhir_client)) -> dict[str, str]:
        return {"clinic": str(client.tenant_id)}

    return TestClient(app)


def test_the_dependency_answers_401_503_or_the_client() -> None:
    assert _app(None).get("/fhir/metadata").status_code == 503
    tokens, _ = _tokens(_row())
    assert _app(tokens).get("/fhir/metadata").status_code == 401
    token, _ = mt.new_token()
    found = _app(tokens).get("/fhir/metadata", headers={"Authorization": f"Bearer {token}"})
    assert found.status_code == 200 and found.json() == {"clinic": str(CLINIC)}
