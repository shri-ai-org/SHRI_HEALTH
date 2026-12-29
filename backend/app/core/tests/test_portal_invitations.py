"""Portal invitations by email (core/portal_invitations.py, D124) on fakes: issuing (the chart's
email, one account per chart, the per-chart limit, the outbox in the same transaction, a token
nobody holds yet), and the token, hash and mask helpers. Enrolment against the real redeem
function is test_portal_invitations_postgres.py. Synthetic data only."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr

from app.core import portal_invitations as pi
from app.core.config import Settings
from app.core.db import TENANT_ID_INFO_KEY
from app.core.errors import Conflict, ServiceUnavailable, ValidationFailed

CLINIC, PATIENT, STAFF = uuid4(), uuid4(), uuid4()
ADDRESS = "kaia401.lindgren118@example.com"


class FakeDb:
    def __init__(self) -> None:
        self.info: dict[str, Any] = {TENANT_ID_INFO_KEY: CLINIC}


class FakeStorage:
    def __init__(self, email: str | None = ADDRESS, account: str | None = None,
                 today: int = 0) -> None:
        self.email, self.account, self.today = email, account, today
        self.inserted: list[dict[str, Any]] = []

    async def chart_email(self, db: Any, patient_id: UUID) -> str | None:
        return self.email

    async def account_status(self, db: Any, patient_id: UUID) -> str | None:
        return self.account

    async def invitations_today(self, db: Any, patient_id: UUID) -> int:
        return self.today

    async def replace_open(self, db: Any, **values: Any) -> tuple[datetime, datetime]:
        self.inserted.append(values)
        now = datetime(2026, 12, 8, 10, tzinfo=UTC)
        return now, now + timedelta(hours=values["hours"])

    async def prepare_email(self, db: Any, invitation_id: UUID, token_hash: str) -> None:
        return None

    async def sent_to_hash(self, db: Any, invitation_id: UUID) -> str | None:
        return None


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[tuple[Any, ...]]:
    found: list[tuple[Any, ...]] = []

    async def enqueue(db: Any, partner: str, message_type: str, payload: dict[str, Any],
                      idempotency_key: str, ordering_key: str | None = None) -> UUID:
        found.append((partner, message_type, payload, idempotency_key))
        return uuid4()

    monkeypatch.setattr("app.integration.api.enqueue", enqueue)
    return found


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {"environment": "test",
                              "portal_invitation_secret": SecretStr("s" * 40),
                              "portal_invite_base_url": "https://portal.example.test"}
    values.update(overrides)
    return Settings(**values)


async def _issue(storage: FakeStorage, **settings: Any) -> pi.IssuedEmailInvitation:
    return await pi.issue_email_invitation(FakeDb(), _settings(**settings), PATIENT,  # type: ignore[arg-type]
                                           STAFF, storage=storage)


async def test_an_invitation_goes_to_the_charts_email_through_the_outbox(
        queued: list[tuple[Any, ...]]) -> None:
    storage = FakeStorage()
    issued = await _issue(storage)
    assert issued.sent_to == "k•••@example.com"  # masked: never the address in the response
    assert issued.expires_at - issued.issued_at == timedelta(days=7)
    [row] = storage.inserted
    assert row["tenant_id"] == CLINIC and row["patient_id"] == PATIENT and row["user_id"] == STAFF
    assert row["sent_to_hash"] == pi.address_hash(_settings(), ADDRESS.upper())
    assert row["sent_to_masked"] == "k•••@example.com"
    assert re.fullmatch(r"[0-9a-f]{64}", row["placeholder_hash"])  # a token nobody holds
    assert queued == [("notification", "portal-invitation", {"invitationId": str(issued.id)},
                       f"portal-invitation:{issued.id}")]  # IDs only: no address, no token


async def test_a_chart_without_email_is_refused_naming_email(
        queued: list[tuple[Any, ...]]) -> None:
    with pytest.raises(ValidationFailed) as refused:
        await _issue(FakeStorage(email=None))
    assert refused.value.extensions["errors"] == [
        {"in": "body", "pointer": "/email", "code": "required"}]
    assert queued == []


@pytest.mark.parametrize("status", ["pending-setup", "active", "disabled", "suspended"])
async def test_a_chart_with_an_account_gets_no_invitation(
        queued: list[tuple[Any, ...]], status: str) -> None:
    with pytest.raises(Conflict) as refused:
        await _issue(FakeStorage(account=status))
    assert refused.value.extensions["currentState"] == status and queued == []


async def test_invitations_are_limited_per_chart_per_day(queued: list[tuple[Any, ...]]) -> None:
    with pytest.raises(pi.TooManyInvitations) as limited:
        await _issue(FakeStorage(today=pi.INVITES_PER_DAY))
    assert limited.value.headers == {"Retry-After": str(24 * 60 * 60)} and queued == []
    await _issue(FakeStorage(today=pi.INVITES_PER_DAY - 1))
    assert len(queued) == 1


async def test_without_the_portal_address_it_is_503_and_nothing_is_queued(
        queued: list[tuple[Any, ...]]) -> None:
    with pytest.raises(ServiceUnavailable):
        await _issue(FakeStorage(), portal_invite_base_url="")
    assert queued == []


async def test_without_the_invitation_secret_it_is_503_and_nothing_is_queued(
        queued: list[tuple[Any, ...]]) -> None:
    """The secret keys the address hash, so the email flow needs it too."""
    with pytest.raises(ServiceUnavailable):
        await _issue(FakeStorage(), portal_invitation_secret=None)
    assert queued == []


def test_the_sent_to_hash_is_keyed_never_a_plain_hash_of_the_address() -> None:
    """An address is easy to guess: without the server's key, its stored hash confirms nothing."""
    keyed = pi.address_hash(_settings(), ADDRESS)
    assert re.fullmatch(r"[0-9a-f]{64}", keyed)
    assert keyed == pi.address_hash(_settings(), f"  {ADDRESS.upper()} ")  # normalized
    assert keyed != hashlib.sha256(ADDRESS.encode()).hexdigest()
    assert keyed != hashlib.sha256(ADDRESS.lower().encode()).hexdigest()
    other_key = _settings(portal_invitation_secret=SecretStr("t" * 40))
    assert keyed != pi.address_hash(other_key, ADDRESS)
    with pytest.raises(ServiceUnavailable):
        pi.address_hash(_settings(portal_invitation_secret=None), ADDRESS)


def test_the_token_is_256_bits_in_the_contracts_shape_and_only_its_hash_is_kept() -> None:
    token = pi.new_token()
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", token)  # EnrollmentRequest.invitationToken
    assert pi.new_token() != token
    assert re.fullmatch(r"[0-9a-f]{64}", pi.token_hash(token)) and token not in pi.token_hash(token)
    assert pi.token_hash(token) == pi.token_hash(token)


@pytest.mark.parametrize(("address", "masked"), [
    ("kaia@example.com", "k•••@example.com"), ("x@example.org", "x•••@example.org"),
    ("not-an-address", "•••")])
def test_the_mask_keeps_one_letter_and_the_domain(address: str, masked: str) -> None:
    assert pi.mask(address) == masked


def test_every_refused_link_is_the_same_answer() -> None:
    refused = pi.link_refused()
    assert refused.extensions["errors"] == [
        {"in": "body", "pointer": "/invitationToken", "code": "not-allowed-value"}]
