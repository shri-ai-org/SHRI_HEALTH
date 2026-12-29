"""A portal invitation email through the real outbox worker, as shri_integration: a Brevo error is
retried with backoff and then dead-lettered, never dropped, and the log has no address or token.
Brevo is a fake, and so is the storage: admin.prepare_portal_invitation_email itself (0055) is
tested in app/db/tests/test_portal_invitation_email.py. Needs TEST_DATABASE_URL; skipped otherwise.
Synthetic data only; the key is a placeholder."""

from __future__ import annotations

import json
import logging
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import portal_invitations as pi
from app.db.tests.conftest import (  # noqa: F401 (fixtures)
    SKIP_WITHOUT_DATABASE,
    admin_engine,
    make_tenant,
)
from app.db.tests.test_core_runtime import make_user, with_clinic
from app.db.tests.test_portal_invitation_email import _email, _patient
from app.integration import portal_invitation_email as invite
from app.integration.mail import EmailSender
from app.integration.tests.test_portal_invitation_email import (
    TEAM,
    FakeStorage,
    Recorder,
    _settings,
)
from app.integration.tests.test_worker_postgres import (  # noqa: F401 (fixtures)
    _due_now,
    _state,
    database,
)
from app.integration.worker import OutboxWorker

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]


def _queued(admin: Engine, max_attempts: int) -> UUID:  # noqa: F811
    tenant, endpoint, message = make_tenant(admin), uuid4(), uuid4()
    invitation = uuid4()
    with admin.begin() as c:
        c.execute(text(
            "INSERT INTO admin.integration_endpoint (id, tenant_id, kind, adapter, name, "
            "environment, baa_on_file, is_active) VALUES (:i, :t, 'notification', 'email', "
            "'Email (test)', 'test', false, true)"), {"i": endpoint, "t": tenant})
        c.execute(text(
            "INSERT INTO admin.integration_message (id, tenant_id, endpoint_id, direction, "
            "message_type, status, idempotency_key, payload, attempts, max_attempts) VALUES "
            "(:i, :t, :e, 'outbound', 'portal-invitation', 'queued', :k, CAST(:p AS jsonb), 0, "
            ":m)"), {"i": message, "t": tenant, "e": endpoint,
                     "k": f"portal-invitation:{invitation}",
                     "p": json.dumps({"invitationId": str(invitation)}), "m": max_attempts})
    return message


async def test_a_brevo_error_is_retried_then_dead_lettered_never_dropped(
        database: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
        caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setattr(invite, "storage", FakeStorage(to=TEAM))
    monkeypatch.setattr(invite, "get_settings", lambda: _settings())
    message = _queued(admin_engine, max_attempts=2)
    seen: list[httpx.Request] = []

    def unavailable(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(503)

    sender = EmailSender(_settings(), client=httpx.AsyncClient(
        transport=httpx.MockTransport(unavailable)), smtp_send=Recorder())
    worker = OutboxWorker(database, {"email": sender}, batch=500, rng=lambda: 1.0)
    with caplog.at_level(logging.INFO):
        await worker.run_once()
        state = _state(admin_engine, message)
        assert (state.status, state.attempts, state.last_error) == ("failed", 1, "http-503")
        _due_now(admin_engine, message)
        await worker.run_once()
    state = _state(admin_engine, message)
    assert (state.status, state.attempts, state.last_error) == ("dead-letter", 2, "http-503")
    assert len(seen) == 2  # both attempts reached Brevo
    tokens = [json.loads(r.content)["textContent"].split("#t=")[1].split()[0] for r in seen]
    assert tokens[0] != tokens[1]  # a retry makes a new link
    assert TEAM not in caplog.text and not any(t in caplog.text for t in tokens)
    await sender.aclose()
    await database.dispose()


def _issued(admin: Engine, address: str) -> tuple[UUID, UUID]:  # noqa: F811
    """A chart with an email and an invitation issued to it (hash and masked form), as the API
    writes them. The keyed hash isn't checked on the send path, so any value stands in."""
    tenant = make_tenant(admin)
    user, patient, invitation = make_user(admin, tenant), _patient(admin, tenant), uuid4()
    _email(admin, tenant, patient, address, rank=1)
    with admin.begin() as c:
        c.execute(text("INSERT INTO admin.portal_invitation (id, tenant_id, patient_id, "
                       "code_hmac, issued_by_user_id, expires_at, sent_to_hash, sent_to_masked) "
                       "VALUES (:i, :t, :p, :c, :u, now() + interval '7 days', :s, :m)"),
                  {"i": invitation, "t": tenant, "p": patient, "c": pi.token_hash(pi.new_token()),
                   "u": user, "s": "0" * 64, "m": pi.mask(address)})
    return tenant, invitation


async def test_the_send_path_skips_a_changed_or_removed_chart_email(
        database: Any, admin_engine: Engine) -> None:  # noqa: F811
    """Through admin.prepare_portal_invitation_email as shri_integration (0055)."""
    store = pi.SqlInvitationStorage()

    async def prepared(invitation: UUID) -> Any:
        async with database.engine.connect() as conn:
            async with AsyncSession(bind=conn) as s:
                found = await store.prepare_email(s, invitation, pi.token_hash(pi.new_token()))
                await s.commit()
                return found

    tenant, same = _issued(admin_engine, TEAM)
    found = await prepared(same)
    assert found is not None and found.to == TEAM
    tenant, changed = _issued(admin_engine, TEAM)
    with admin_engine.begin() as c:
        with_clinic(c, tenant)
        c.execute(text("UPDATE clinical.contact_point SET value = 'new.synthetic@example.com' "
                       "WHERE tenant_id = :t AND system = 'email'"), {"t": tenant})
    assert await prepared(changed) is None  # the worker's invitation-closed
    tenant, removed = _issued(admin_engine, TEAM)
    with admin_engine.begin() as c:
        with_clinic(c, tenant)
        c.execute(text("UPDATE clinical.contact_point SET period_end = now() - interval '1 day' "
                       "WHERE tenant_id = :t AND system = 'email'"), {"t": tenant})
    assert await prepared(removed) is None
    await database.dispose()
