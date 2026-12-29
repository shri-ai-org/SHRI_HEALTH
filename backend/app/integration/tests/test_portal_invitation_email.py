"""The portal invitation email (integration/portal_invitation_email.py, D124) through the real
email sender with a fake Brevo and a recording Mailpit: only the clinic's name and the link (no
patient information, D81), the token in the fragment with only its hash stored, an allowlisted
address to Brevo and anyone else to Mailpit, a Brevo error retried (never dropped), and a closed
invitation not sent. The key is a placeholder; addresses are fictional."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime, time, timedelta
from email.message import EmailMessage
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic import SecretStr

from app.core import portal_invitations as pi
from app.core.config import Settings
from app.integration import portal_invitation_email as invite
from app.integration.mail import BREVO_URL, EmailSender
from app.integration.worker import DeliveryError, OutboundMessage

PLACEHOLDER_KEY = "placeholder-not-a-brevo-key"  # noqa: S105 (a test placeholder, never real)
TEAM = "team.member@example.org"
PATIENT = "kaia401.lindgren118@example.com"
CLINIC = "Sunrise Family Clinic"
BASE = "https://portal.example.test/dep/portal"
EXPIRES = datetime(2026, 12, 22, 10, 5, tzinfo=UTC)  # 7 days after a 15 Dec issue


class FakeStorage:
    def __init__(self, to: str = PATIENT, closed: bool = False) -> None:
        self.to, self.closed = to, closed
        self.hashes: list[tuple[UUID, str]] = []

    async def prepare_email(self, db: Any, invitation_id: UUID, token_hash: str
                            ) -> pi.InvitationEmail | None:
        self.hashes.append((invitation_id, token_hash))
        return None if self.closed else pi.InvitationEmail(self.to, CLINIC, EXPIRES)


@pytest.fixture
def storage(monkeypatch: pytest.MonkeyPatch) -> FakeStorage:
    found = FakeStorage()
    monkeypatch.setattr(invite, "storage", found)
    monkeypatch.setattr(invite, "get_settings", lambda: _settings())
    return found


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "environment": "test", "brevo_api_key": SecretStr(PLACEHOLDER_KEY),
        "email_team_allowlist": TEAM, "email_from_address": "demo@example.org",
        "mailpit_smtp_host": "mailpit", "portal_invite_base_url": BASE}
    values.update(overrides)
    return Settings(**values)


def _message(invitation: UUID) -> OutboundMessage:
    return OutboundMessage(
        id=uuid4(), tenant_id=uuid4(), endpoint_id=uuid4(), adapter="email",
        message_type="portal-invitation", payload={"invitationId": str(invitation)},
        idempotency_key=f"portal-invitation:{invitation}", ordering_key=None, attempts=1,
        max_attempts=8, correlation_id=None, partner="notification")


def _brevo(status: int, seen: list[httpx.Request]) -> httpx.AsyncClient:
    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json={"messageId": "<m1@brevo>"})
    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


def _token(text: str) -> str:
    found = re.search(r"/invite#t=([A-Za-z0-9_-]+)\n", text)
    assert found, text
    return found.group(1)


async def test_the_email_has_only_the_clinic_and_the_link(storage: FakeStorage) -> None:
    invitation = uuid4()
    built = await invite.build_portal_invitation(None, {"invitationId": str(invitation)})  # type: ignore[arg-type]
    assert built["to"] == PATIENT
    assert built["subject"] == f"Your invitation to the {CLINIC} patient portal"
    token = _token(built["text"])
    assert f"{BASE}/invite#t={token}" in built["text"] and "?" not in built["text"]
    assert storage.hashes == [(invitation, pi.token_hash(token))]  # only the hash is stored
    words = built["text"].lower()
    for clinical in ("diagnos", "result", "appointment", "medication", "lindgren", "kaia"):
        assert clinical not in words  # D81: nothing about the patient but the address


async def test_the_email_states_the_invitations_own_last_day(storage: FakeStorage) -> None:
    built = await invite.build_portal_invitation(None, {"invitationId": str(uuid4())})  # type: ignore[arg-type]
    # 22 Dec 10:05 UTC: the last day that still works at its end at UTC-11 is 20 Dec.
    assert "open this link by December 20, 2026:" in built["text"]
    assert "7 days" not in built["text"]  # a retried send never promises a fresh week


def test_the_last_day_still_works_at_its_end_in_every_us_time_zone() -> None:
    for expires in (EXPIRES, datetime(2026, 12, 22, 9, 0, tzinfo=UTC),
                    datetime(2026, 12, 22, 23, 59, tzinfo=UTC)):
        day = invite.last_day(expires)
        end_in_samoa = datetime.combine(day + timedelta(days=1), time(), UTC) + timedelta(hours=11)
        assert end_in_samoa <= expires, expires


async def test_each_send_makes_a_new_token(storage: FakeStorage) -> None:
    payload = {"invitationId": str(uuid4())}
    first = await invite.build_portal_invitation(None, payload)  # type: ignore[arg-type]
    second = await invite.build_portal_invitation(None, payload)  # type: ignore[arg-type]
    assert _token(first["text"]) != _token(second["text"])
    assert storage.hashes[0][1] != storage.hashes[1][1]


async def test_a_closed_invitation_or_no_portal_address_is_never_sent(
        storage: FakeStorage, monkeypatch: pytest.MonkeyPatch) -> None:
    storage.closed = True
    with pytest.raises(DeliveryError) as closed:
        await invite.build_portal_invitation(None, {"invitationId": str(uuid4())})  # type: ignore[arg-type]
    assert (closed.value.code, closed.value.permanent) == ("invitation-closed", True)
    monkeypatch.setattr(invite, "get_settings", lambda: _settings(portal_invite_base_url=""))
    with pytest.raises(DeliveryError) as unset:
        await invite.build_portal_invitation(None, {"invitationId": str(uuid4())})  # type: ignore[arg-type]
    assert (unset.value.code, unset.value.permanent) == ("no-invite-url", True)


class Recorder:
    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    def __call__(self, host: str, port: int, message: EmailMessage) -> None:
        self.sent.append(message)


async def test_a_fictional_patient_goes_to_mailpit_never_brevo(storage: FakeStorage,
                                                               caplog: pytest.LogCaptureFixture
                                                               ) -> None:
    seen: list[httpx.Request] = []
    mailpit = Recorder()
    sender = EmailSender(_settings(), client=_brevo(201, seen), smtp_send=mailpit)
    with caplog.at_level(logging.DEBUG):
        await sender.send(_message(uuid4()), None)  # type: ignore[arg-type]
    assert seen == [] and len(mailpit.sent) == 1 and mailpit.sent[0]["To"] == PATIENT
    token = _token(mailpit.sent[0].get_content())
    assert PATIENT not in caplog.text and token not in caplog.text  # never logged


async def test_an_allowlisted_address_goes_to_brevo(storage: FakeStorage) -> None:
    storage.to = TEAM
    seen: list[httpx.Request] = []
    mailpit = Recorder()
    sender = EmailSender(_settings(), client=_brevo(201, seen), smtp_send=mailpit)
    delivered = await sender.send(_message(uuid4()), None)  # type: ignore[arg-type]
    assert delivered.control_id == "<m1@brevo>" and mailpit.sent == []
    [request] = seen
    assert str(request.url) == BREVO_URL
    assert json.loads(request.content)["to"] == [{"email": TEAM}]


@pytest.mark.parametrize(("status", "permanent"), [(503, False), (429, False), (401, True)])
async def test_a_brevo_error_is_a_failure_the_worker_records(storage: FakeStorage, status: int,
                                                             permanent: bool) -> None:
    storage.to = TEAM
    sender = EmailSender(_settings(), client=_brevo(status, []), smtp_send=Recorder())
    with pytest.raises(DeliveryError) as failed:
        await sender.send(_message(uuid4()), None)  # type: ignore[arg-type]
    assert (failed.value.code, failed.value.permanent) == (f"http-{status}", permanent)
