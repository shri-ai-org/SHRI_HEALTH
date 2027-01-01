"""Migration 0058: the patient's email notifications (#635 Stage 5, D81; Thulasi's #864).
admin.patient_notification_email(patient) gives the address and the clinic's name only for a
chart with an active portal account and a current email; admin.appointments_to_remind(from, to)
lists booked appointments in a window whose patient has an active account, across clinics, with
no clinic set. Both run as shri_integration, which has no privilege on the tables they read.
Grants, owner and pinning are in test_core_runtime.test_cross_clinic_functions_are_narrow.
Run as the real roles against the real database. Synthetic data only."""
from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.db.tests.conftest import SKIP_WITHOUT_DATABASE, make_tenant, switch_to_role, sync_url
from app.db.tests.test_core_runtime import with_clinic
from app.db.tests.test_portal_invitation_email import _email, _patient

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

ADDRESS = "mira.halvorsen@example.test"
EMAIL = text("SELECT * FROM admin.patient_notification_email(:p)")
REMIND = text("SELECT * FROM admin.appointments_to_remind(:f, :t)")
SETTING = text("SELECT current_setting('app.current_tenant_id', true)")


@pytest.fixture(scope="module")
def integration() -> Iterator[Engine]:
    engine = create_engine(sync_url(), poolclass=NullPool)
    switch_to_role(engine, "shri_integration")
    yield engine
    engine.dispose()


def _account(admin_engine: Engine, tenant: uuid.UUID, patient: uuid.UUID,
             status: str = "active") -> uuid.UUID:
    aid = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(text(
            "INSERT INTO admin.portal_account (id, tenant_id, keycloak_user_id, patient_id, "
            "status, enrolled_at, disabled_at, disabled_reason) VALUES (:i, :t, :k, :p, :s, "
            "CASE WHEN :set_up THEN now() END, CASE WHEN :off THEN now() END, "
            "CASE WHEN :off THEN 'Test: disabled' END)"),
            {"i": aid, "t": tenant, "k": f"kc-{aid}", "p": patient, "s": status,
             "set_up": status != "pending-setup", "off": status == "disabled"})
    return aid


def _chart(admin_engine: Engine, tenant: uuid.UUID, given: str, family: str, *,
           account: str | None = "active", email: str | None = ADDRESS) -> uuid.UUID:
    patient = _patient(admin_engine, tenant, given, family)
    if email is not None:
        _email(admin_engine, tenant, patient, email, rank=1)
    if account is not None:
        _account(admin_engine, tenant, patient, account)
    return patient


def _book(admin_engine: Engine, tenant: uuid.UUID, patient: uuid.UUID, start: dt.datetime,
          status: str = "booked") -> uuid.UUID:
    aid = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(text(
            "INSERT INTO clinical.appointment (id, tenant_id, status, subject_patient_id, start, "
            "\"end\", ext_cancelled_at, meta_security, extension) VALUES (:a, :t, :s, :p, :b, "
            ":e, CASE WHEN :x THEN now() END, '{}', '[]')"),
            {"a": aid, "t": tenant, "s": status, "p": patient, "b": start,
             "e": start + dt.timedelta(minutes=20), "x": status == "cancelled"})
    return aid


def _email_row(integration: Engine, patient: uuid.UUID,
               clinic: uuid.UUID | None = None) -> Any:
    with integration.connect() as c:
        with_clinic(c, clinic)
        row = c.execute(EMAIL, {"p": patient}).first()
        c.rollback()
    return row


# ======================================================== admin.patient_notification_email
def test_the_address_and_clinic_only_for_an_active_account_with_an_email(
        admin_engine: Engine, integration: Engine) -> None:
    tenant = make_tenant(admin_engine)
    active = _chart(admin_engine, tenant, "Mira", "Halvorsen")
    assert tuple(_email_row(integration, active)) == (ADDRESS, "Test practice")
    for status in ("pending-setup", "disabled"):
        other = _chart(admin_engine, tenant, "Ines", f"Okafor-{status}", account=status)
        assert _email_row(integration, other) is None, status
    assert _email_row(integration, _chart(admin_engine, tenant, "Tomas", "Reyes",
                                          account=None)) is None
    no_email = _chart(admin_engine, tenant, "Priya", "Navarro", email=None)
    assert _email_row(integration, no_email) is None
    # Only an old or ended address is no current address.
    _email(admin_engine, tenant, no_email, "priya.old@example.test", rank=1, use="old")
    _email(admin_engine, tenant, no_email, "priya.ended@example.test", rank=1, ended=True)
    assert _email_row(integration, no_email) is None
    assert _email_row(integration, uuid.uuid4()) is None


def test_the_email_by_rank_at_send_time(admin_engine: Engine, integration: Engine) -> None:
    tenant = make_tenant(admin_engine)
    patient = _chart(admin_engine, tenant, "Mira", "Halvorsen", email=None)
    _email(admin_engine, tenant, patient, "mira.second@example.test", rank=2)
    assert _email_row(integration, patient).address == "mira.second@example.test"
    _email(admin_engine, tenant, patient, "mira.first@example.test", rank=1)
    assert _email_row(integration, patient).address == "mira.first@example.test"


def test_with_a_clinic_set_only_that_clinics_chart_answers_and_the_setting_comes_back(
        admin_engine: Engine, integration: Engine) -> None:
    tenant, other = make_tenant(admin_engine), make_tenant(admin_engine)
    patient = _chart(admin_engine, tenant, "Mira", "Halvorsen")
    with integration.connect() as c:
        with_clinic(c, other)
        assert c.execute(EMAIL, {"p": patient}).first() is None
        assert c.execute(SETTING).scalar_one() == str(other)
        c.rollback()
    with integration.connect() as c:
        with_clinic(c, tenant)
        assert c.execute(EMAIL, {"p": patient}).one().address == ADDRESS
        assert c.execute(SETTING).scalar_one() == str(tenant)
        c.rollback()
    with integration.connect() as c:                           # no clinic, as the worker
        assert c.execute(EMAIL, {"p": patient}).one().address == ADDRESS
        assert c.execute(SETTING).scalar_one() == ""
        c.rollback()


def test_the_worker_reaches_no_table_itself(admin_engine: Engine, integration: Engine) -> None:
    tenant = make_tenant(admin_engine)
    for table in ("admin.portal_account", "clinical.contact_point"):
        with integration.connect() as c:
            with_clinic(c, tenant)
            with pytest.raises(DBAPIError) as err:
                c.execute(text(f"SELECT count(*) FROM {table}"))
            assert err.value.orig.sqlstate == "42501", table  # type: ignore[union-attr]


# ============================================================ admin.appointments_to_remind
def _remind(integration: Engine, start: dt.datetime, end: dt.datetime,
            clinics: set[uuid.UUID], clinic: uuid.UUID | None = None) -> list[tuple[Any, ...]]:
    """The rows for these clinics only (other tests' clinics share the database)."""
    with integration.connect() as c:
        with_clinic(c, clinic)
        rows = [tuple(r) for r in c.execute(REMIND, {"f": start, "t": end})
                if r.tenant_id in clinics]
        assert (c.execute(SETTING).scalar_one() or "") == (str(clinic) if clinic else "")
        c.rollback()
    return rows


def test_booked_appointments_in_the_window_of_patients_with_an_active_account(
        admin_engine: Engine, integration: Engine) -> None:
    now = dt.datetime.now(dt.UTC).replace(microsecond=0)
    start, end = now + dt.timedelta(hours=23), now + dt.timedelta(hours=25)
    a, b = make_tenant(admin_engine), make_tenant(admin_engine)
    mira = _chart(admin_engine, a, "Mira", "Halvorsen")
    tomas = _chart(admin_engine, b, "Tomas", "Reyes")
    pending = _chart(admin_engine, a, "Ines", "Okafor", account="pending-setup")
    none = _chart(admin_engine, a, "Priya", "Navarro", account=None)
    late = _book(admin_engine, a, mira, start + dt.timedelta(minutes=90))
    early = _book(admin_engine, a, mira, start)                       # the window's start
    other = _book(admin_engine, b, tomas, start + dt.timedelta(hours=1))
    _book(admin_engine, a, mira, end)                                 # the window's end
    _book(admin_engine, a, mira, start - dt.timedelta(minutes=1))
    _book(admin_engine, a, mira, start + dt.timedelta(minutes=5), status="cancelled")
    _book(admin_engine, a, mira, start + dt.timedelta(minutes=10), status="arrived")
    _book(admin_engine, a, pending, start + dt.timedelta(minutes=15))
    _book(admin_engine, a, none, start + dt.timedelta(minutes=20))
    rows = _remind(integration, start, end, {a, b})
    # Clinic by clinic, each in start order.
    by_clinic = {a: [(a, early, mira), (a, late, mira)], b: [(b, other, tomas)]}
    assert rows == [*by_clinic[min(a, b)], *by_clinic[max(a, b)]]
    # A clinic set by the caller changes nothing, and comes back.
    assert _remind(integration, start, end, {a, b}, clinic=b) == rows


def test_an_empty_window_gives_nothing_and_a_long_one_is_refused(
        admin_engine: Engine, integration: Engine) -> None:
    now = dt.datetime.now(dt.UTC)
    tenant = make_tenant(admin_engine)
    patient = _chart(admin_engine, tenant, "Mira", "Halvorsen")
    _book(admin_engine, tenant, patient, now + dt.timedelta(hours=24))
    at = now + dt.timedelta(hours=24)
    assert _remind(integration, at, at, {tenant}) == []
    assert _remind(integration, at, at - dt.timedelta(hours=1), {tenant}) == []
    with integration.connect() as c:
        assert c.execute(REMIND, {"f": None, "t": at}).first() is None
        with pytest.raises(DBAPIError) as err:
            c.execute(REMIND, {"f": now, "t": now + dt.timedelta(hours=48, seconds=1)})
        assert err.value.orig.sqlstate == "22023"  # type: ignore[union-attr]
        c.rollback()
    assert len(_remind(integration, now, now + dt.timedelta(hours=48), {tenant})) == 1
