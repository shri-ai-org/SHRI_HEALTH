"""The patient's "new item" email against the real schema, as shri_integration (Vimal on #864):
the hourly reminders queue one message per appointment and never read admin.portal_account, and
the builder finds the address through Anand's function (0058). Needs TEST_DATABASE_URL, migrated
to head; skipped otherwise. Synthetic names and addresses only."""

# ruff: noqa: F811 (the live fixtures are parameters here)
from __future__ import annotations

import datetime as dt
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text

from app.core.config import Settings
from app.core.db import Database
from app.db.tests.conftest import (  # noqa: F401  (fixtures)
    SKIP_WITHOUT_DATABASE,
    TEST_DATABASE_URL,
    admin_engine,
    make_tenant,
    switch_to_role,
)
from app.db.tests.test_patient_notification_functions import ADDRESS, _book, _chart
from app.integration import patient_notifications as pn

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]


def _settings() -> Settings:
    return Settings(environment="test", database_url=TEST_DATABASE_URL,
                    patient_notifications=True)


@pytest.fixture
async def integration() -> AsyncIterator[Database]:
    found = Database(_settings())
    switch_to_role(found.engine.sync_engine, "shri_integration")
    yield found
    await found.dispose()


def _clinic_that_sends_email(admin: Engine) -> UUID:
    tenant = make_tenant(admin)
    with admin.begin() as c:
        c.execute(text(
            "INSERT INTO admin.integration_endpoint (id, tenant_id, kind, adapter, name, "
            "environment, baa_on_file, is_active) VALUES (:i, :t, 'notification', 'email', "
            "'Clinic email', 'test', false, true)"), {"i": uuid4(), "t": tenant})
    return tenant


def _reminders(admin: Engine, tenant: UUID) -> list[str]:
    with admin.connect() as c:
        return [r.idempotency_key for r in c.execute(text(
            "SELECT idempotency_key FROM admin.integration_message WHERE tenant_id = :t "
            "AND message_type = 'patient-new-item' ORDER BY created_at"), {"t": tenant})]


async def test_a_reminder_is_queued_once_as_shri_integration(
        admin_engine: Engine, integration: Database) -> None:
    now = dt.datetime.now(dt.UTC).replace(microsecond=0)
    tenant = _clinic_that_sends_email(admin_engine)
    patient = _chart(admin_engine, tenant, "Mira", "Halvorsen")
    appointment = _book(admin_engine, tenant, patient, now + dt.timedelta(hours=24))
    no_account = _chart(admin_engine, tenant, "Oren", "Vasquez", account=None)
    _book(admin_engine, tenant, no_account, now + dt.timedelta(hours=24, minutes=10))

    first = await pn.remind_due(_settings(), now=now, database=integration)
    again = await pn.remind_due(_settings(), now=now, database=integration)

    assert first.queued >= 1 and first.failed_clinics == again.failed_clinics == 0
    assert _reminders(admin_engine, tenant) == [f"notify:appointment-reminder:{appointment}"]


async def test_the_builder_finds_the_address_as_shri_integration(
        admin_engine: Engine, integration: Database) -> None:
    tenant = _clinic_that_sends_email(admin_engine)
    patient = _chart(admin_engine, tenant, "Mira", "Halvorsen")
    async with integration.system_session(tenant) as session:
        email = await pn.build_new_item(session, {"patientId": str(patient), "kind": "result",
                                                  "refId": str(uuid4())})
    assert email["to"] == ADDRESS and email["subject"] == pn.SUBJECT
    assert "Mira" not in email["text"] and "Halvorsen" not in email["text"]
