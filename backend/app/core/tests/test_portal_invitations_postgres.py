"""Enrolment from an emailed link (core/portal_invitations.py, D124) against the real schema and
admin.redeem_portal_invitation, as shri_app: a valid link makes one verified realm account for
the chart's email, and the expired, reused, locked (5 wrong dates of birth), changed-address and
second-account cases are the same refusal. The realm is a fake (httpx.MockTransport). The
invitation's address columns are Anand's to add (#85), so the storage's address reads are a
stand-in here. Needs TEST_DATABASE_URL; skipped otherwise. Synthetic data only."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.core import portal_invitations as pi
from app.core import portal_sign_in as portal
from app.core.db import Database
from app.core.errors import ValidationFailed
from app.core.tests.test_portal_sign_in_postgres import (  # noqa: F401 (fixtures)
    FakeRealm,
    _settings,
    chart,
    realm,
)
from app.db.tests.conftest import (  # noqa: F401  (fixtures)
    SKIP_WITHOUT_DATABASE,
    admin_engine,
    app_engine,
    db,
    switch_to_role,
    tenant,
)

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

ADDRESS = "mai.nguyen.synthetic@example.com"


class StandInStorage(pi.SqlInvitationStorage):
    """The real account check; the address the invitation went to is a stand-in until
    admin.portal_invitation.sent_to_hash exists."""

    def __init__(self, sent_to: str = ADDRESS) -> None:
        self.sent_to = sent_to
        self.settings: Any = None  # the harness's, so the hash uses the app's own key

    async def chart_email(self, session: AsyncSession, patient_id: UUID) -> str | None:
        return ADDRESS

    async def sent_to_hash(self, session: AsyncSession, invitation_id: UUID) -> str | None:
        return pi.address_hash(self.settings, self.sent_to)


def _invitation(admin: Engine, chart: dict[str, Any], token: str, *,  # noqa: F811
                expired: bool = False) -> UUID:
    invitation_id = uuid4()
    created = "now() - interval '8 days'" if expired else "now()"
    expires = "now() - interval '1 day'" if expired else "now() + interval '7 days'"
    with admin.begin() as c:
        c.execute(text(
            "INSERT INTO admin.portal_invitation (id, tenant_id, patient_id, code_hmac, "
            f"issued_by_user_id, created_at, expires_at) VALUES (:i, :t, :p, :h, :u, {created}, "
            f"{expires})"),
            {"i": invitation_id, "t": chart["tenant"], "p": chart["patient"],
             "h": pi.token_hash(token), "u": chart["staff"]})
    return invitation_id


class _Harness:
    def __init__(self, realm: FakeRealm) -> None:  # noqa: F811
        self.settings = _settings()
        self.db = Database(self.settings)
        switch_to_role(self.db.engine.sync_engine, "shri_app")
        accounts = portal.PatientAccounts(self.settings, transport=httpx.MockTransport(realm))
        self.app = SimpleNamespace(state=SimpleNamespace(
            db=self.db, patient_accounts=accounts, settings=self.settings))

    def request(self) -> Request:
        return Request({"type": "http", "method": "POST", "path": "/api/v1/portal/enrollments",
                        "headers": [(b"user-agent", b"pytest")], "client": ("203.0.113.9", 1),
                        "app": self.app})

    async def enroll(self, token: str, birth: date, storage: pi.InvitationStorage | None = None
                     ) -> None:
        storage = storage or StandInStorage()
        if isinstance(storage, StandInStorage):
            storage.settings = self.settings
        await pi.enroll_by_link(self.request(), token, birth, storage=storage)


@pytest.fixture
async def harness(realm: FakeRealm) -> Any:  # noqa: F811
    found = _Harness(realm)
    yield found
    await found.db.dispose()


def _account(admin: Engine, patient: UUID) -> Any:  # noqa: F811
    with admin.connect() as c:
        return c.execute(text("SELECT status FROM admin.portal_account WHERE patient_id = :p"),
                         {"p": patient}).all()


def _state(admin: Engine, invitation: UUID) -> Any:  # noqa: F811
    with admin.connect() as c:
        return c.execute(text("SELECT used_at, revoked_at, failed_tries FROM "
                              "admin.portal_invitation WHERE id = :i"), {"i": invitation}).one()


async def _refused(harness: _Harness, token: str, birth: date,
                   storage: pi.InvitationStorage | None = None) -> None:
    with pytest.raises(ValidationFailed) as refused:
        await harness.enroll(token, birth, storage)
    assert refused.value.extensions["errors"] == [
        {"in": "body", "pointer": "/invitationToken", "code": "not-allowed-value"}]


async def test_a_valid_link_makes_one_verified_account_for_the_charts_email(
        harness: _Harness, realm: FakeRealm, chart: dict[str, Any],  # noqa: F811
        admin_engine: Engine, db: Session) -> None:  # noqa: F811
    token = pi.new_token()
    invitation = _invitation(admin_engine, chart, token)
    await harness.enroll(token, chart["birth"])
    assert [a.status for a in _account(admin_engine, chart["patient"])] == ["pending-setup"]
    [user] = realm.users.values()
    assert user["username"] == user["email"] == ADDRESS and user["emailVerified"] is True
    assert user["requiredActions"] == ["UPDATE_PASSWORD", "CONFIGURE_TOTP"]
    assert len(realm.emails) == 1  # Keycloak's own set-password email (stand-in, option 1)
    assert _state(admin_engine, invitation).used_at is not None
    with admin_engine.connect() as c:
        row = c.execute(text("SELECT actor_type, action, category, reason FROM audit.audit_event "
                             "WHERE patient_id = :p ORDER BY id DESC LIMIT 1"),
                        {"p": chart["patient"]}).one()
    assert tuple(row) == ("patient", "create", "security", "enrolled-by-email-link")


async def test_a_used_link_is_refused(harness: _Harness, chart: dict[str, Any],  # noqa: F811
                                      admin_engine: Engine) -> None:  # noqa: F811
    token = pi.new_token()
    _invitation(admin_engine, chart, token)
    await harness.enroll(token, chart["birth"])
    await _refused(harness, token, chart["birth"])


async def test_an_expired_or_unknown_link_is_refused(harness: _Harness,
                                                     chart: dict[str, Any],  # noqa: F811
                                                     admin_engine: Engine) -> None:  # noqa: F811
    token = pi.new_token()
    _invitation(admin_engine, chart, token, expired=True)
    await _refused(harness, token, chart["birth"])
    await _refused(harness, pi.new_token(), chart["birth"])
    assert _account(admin_engine, chart["patient"]) == []


async def test_five_wrong_birth_dates_lock_the_link(harness: _Harness, chart: dict[str, Any],  # noqa: F811
                                                    admin_engine: Engine) -> None:  # noqa: F811
    token = pi.new_token()
    invitation = _invitation(admin_engine, chart, token)
    wrong = chart["birth"] - timedelta(days=1)
    for _ in range(5):
        await _refused(harness, token, wrong)
    state = _state(admin_engine, invitation)
    assert state.failed_tries == 5 and state.revoked_at is not None
    await _refused(harness, token, chart["birth"])  # locked: even the right date is refused
    assert _account(admin_engine, chart["patient"]) == []


async def test_a_changed_chart_email_refuses_the_link(harness: _Harness, realm: FakeRealm,  # noqa: F811
                                                      chart: dict[str, Any],  # noqa: F811
                                                      admin_engine: Engine) -> None:  # noqa: F811
    token = pi.new_token()
    _invitation(admin_engine, chart, token)
    await _refused(harness, token, chart["birth"],
                   StandInStorage(sent_to="old.address.synthetic@example.com"))
    assert realm.users == {} and _account(admin_engine, chart["patient"]) == []


async def test_one_account_per_chart(harness: _Harness, chart: dict[str, Any],  # noqa: F811
                                     admin_engine: Engine) -> None:  # noqa: F811
    first, second = pi.new_token(), pi.new_token()
    _invitation(admin_engine, chart, first)
    await harness.enroll(first, chart["birth"])
    _invitation(admin_engine, chart, second)
    await _refused(harness, second, chart["birth"])
    assert len(_account(admin_engine, chart["patient"])) == 1


async def test_an_address_already_in_the_realm_is_refused(harness: _Harness, realm: FakeRealm,  # noqa: F811
                                                          chart: dict[str, Any],  # noqa: F811
                                                          admin_engine: Engine) -> None:  # noqa: F811
    realm.taken.add(ADDRESS)
    token = pi.new_token()
    _invitation(admin_engine, chart, token)
    await _refused(harness, token, chart["birth"])
    assert _account(admin_engine, chart["patient"]) == []
