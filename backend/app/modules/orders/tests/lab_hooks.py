"""The /hooks/lab side of the live orders tests: an API app (as ``shri_app``) whose settings carry
every partner's hook secret, the simulated partners on, and a way to post a signed lab message
to it. Messages start from the recorded examples (contracts/partners/lab/examples), pointed at
one of our orders. Synthetic data only."""

from __future__ import annotations

import json
import secrets
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi import FastAPI
from pydantic import SecretStr

from app.core.config import Settings
from app.core.partner_hooks import sign
from app.db.tests.conftest import TEST_DATABASE_URL, switch_to_role

BASE_URL = "http://api.test"
LAB = Path(__file__).resolve().parents[5] / "contracts" / "partners" / "lab"


def schema(name: str) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((LAB / name).read_text(encoding="utf-8"))
    return found


def example(name: str, order_id: str, **changes: Any) -> dict[str, Any]:
    """A recorded example for our order, with a fresh response ID."""
    message = schema(f"examples/{name}") | {"correlationId": order_id,
                                            "responseId": f"SIM-LAB-{uuid4().hex[:12].upper()}"}
    return message | changes


def settings() -> Settings:
    extra: dict[str, Any] = {
        "hook_secret_clearinghouse": SecretStr(secrets.token_hex(32)),
        "hook_secret_erx": SecretStr(secrets.token_hex(32)),
        "hook_secret_lab": SecretStr(secrets.token_hex(32)),
        "simulated_partners": True, "simulated_partner_callback_url": BASE_URL}
    return Settings(environment="test", auth_mode="dev_header", database_url=TEST_DATABASE_URL,
                    **extra)


async def hook_app() -> AsyncIterator[FastAPI]:
    """The API app that receives the lab's callbacks, as shri_app (use as an async fixture)."""
    from app.main import create_app

    app = create_app(settings())
    switch_to_role(app.state.db.engine.sync_engine, "shri_app")
    try:
        yield app
    finally:
        await app.state.db.dispose()


def signed(app: FastAPI, clinic: UUID, message: dict[str, Any]) -> tuple[bytes, dict[str, str]]:
    body = json.dumps(message, separators=(",", ":")).encode()
    return body, sign(app.state.settings, "lab", message["responseId"], clinic, body)


async def post(app: FastAPI, body: bytes, headers: dict[str, str]) -> httpx.Response:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                 base_url=BASE_URL) as c:
        return await c.post("/hooks/lab", content=body, headers=headers)


async def send(app: FastAPI, clinic: UUID, message: dict[str, Any]) -> httpx.Response:
    """Signs and posts one lab message (webhook-id = its responseId, as the lab sends it)."""
    return await post(app, *signed(app, clinic, message))
