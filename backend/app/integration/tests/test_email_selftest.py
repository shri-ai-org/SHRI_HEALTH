"""The email self-test (integration/email_selftest.py) against a fake Brevo (httpx mock): it
sends only to an allowlisted address and only through Brevo, prints Brevo's message ID or a
short code, and never the key or the address. The key is a made-up placeholder; addresses are
fictional."""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.integration import email_selftest
from app.integration.mail import BREVO_URL

PLACEHOLDER_KEY = "placeholder-not-a-brevo-key"  # noqa: S105 (a test placeholder, never real)
TEAM = "team.member@example.org"


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "environment": "test", "brevo_api_key": SecretStr(PLACEHOLDER_KEY),
        "email_team_allowlist": TEAM, "email_from_address": "demo@example.org",
        "mailpit_smtp_host": "mailpit"}
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def _brevo(status: int, seen: list[httpx.Request], body: object = None) -> httpx.AsyncClient:
    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json=body)
    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


async def test_an_allowlisted_address_is_sent_through_brevo() -> None:
    seen: list[httpx.Request] = []
    code, line = await email_selftest.run(
        _settings(), f" {TEAM.upper()} ", client=_brevo(201, seen, {"messageId": "<abc@brevo>"}))
    assert (code, line) == (0, "sent <abc@brevo>")
    [request] = seen
    assert str(request.url) == BREVO_URL and request.headers["api-key"] == PLACEHOLDER_KEY
    body = json.loads(request.content)
    assert body["to"] == [{"email": TEAM.upper()}]
    assert body["sender"]["email"] == "demo@example.org"
    assert body["subject"] == email_selftest.SUBJECT and "no patient" in body["textContent"]


@pytest.mark.parametrize(("overrides", "to", "reason"), [
    ({}, "someone.else@example.com", "not-on-allowlist"),
    ({"brevo_api_key": None}, TEAM, "no-brevo-key"),
    ({"email_team_allowlist": ""}, TEAM, "not-on-allowlist"),
])
async def test_it_refuses_without_sending(overrides: dict[str, object], to: str,
                                          reason: str) -> None:
    seen: list[httpx.Request] = []
    code, line = await email_selftest.run(_settings(**overrides), to, client=_brevo(201, seen))
    assert (code, line) == (2, f"refused {reason}")
    assert seen == []  # nothing reached Brevo, and Mailpit is never used


@pytest.mark.parametrize(("status", "code"), [
    (401, "http-401"), (400, "http-400"), (429, "http-429"), (503, "http-503")])
async def test_brevo_errors_are_a_short_code(status: int, code: str) -> None:
    exit_code, line = await email_selftest.run(
        _settings(), TEAM, client=_brevo(status, [], {"message": f"bad {TEAM}"}))
    assert (exit_code, line) == (1, f"failed {code}")
    assert TEAM not in line  # Brevo's reply body (which can echo the address) is never shown


async def test_a_timeout_is_a_failure() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)
    client = httpx.AsyncClient(transport=httpx.MockTransport(slow))
    assert await email_selftest.run(_settings(), TEAM, client=client) == (1, "failed timeout")


def test_main_prints_one_line_without_the_key_or_address(
        monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(email_selftest, "get_settings", lambda: _settings())
    assert email_selftest.main(["--to", "someone.else@example.com"]) == 2
    out = capsys.readouterr().out
    assert out == "refused not-on-allowlist\n"
    assert PLACEHOLDER_KEY not in out
