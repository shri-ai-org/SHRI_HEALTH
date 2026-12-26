"""Migration 0055: portal invitations by email (D124; the storage for #571). shri_app and
shri_integration by SET ROLE from the superuser URL (see conftest.py), with forced row-level
security in force. Synthetic data only."""
from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.db.tests import builders as b
from app.db.tests.conftest import (
    SERVICE_ROLES,
    SKIP_WITHOUT_DATABASE,
    make_tenant,
    open_session,
    switch_to_role,
    sync_url,
)
from app.db.tests.test_core_runtime import make_user, token_hash, with_clinic

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

DOB = dt.date(1984, 3, 9)                   # builders.patient's date of birth
ADDRESS = "kaia.lindgren@example.test"
MASKED = "k***@e***.test"
WORKER_COLUMNS = {"email_token_hmac", "email_prepared_at"}
PREPARE = text("SELECT * FROM admin.prepare_portal_invitation_email(:i, :h)")
REDEEM = text("SELECT * FROM admin.redeem_portal_invitation(:h, :d)")


@pytest.fixture(scope="module")
def engines() -> Iterator[dict[str, Engine]]:
    out: dict[str, Engine] = {}
    for role in ("shri_app", "shri_integration"):
        engine = create_engine(sync_url(), poolclass=NullPool)
        switch_to_role(engine, role)
        out[role] = engine
    yield out
    for engine in out.values():
        engine.dispose()


def _patient(admin_engine: Engine, tenant: uuid.UUID, given: str = "Kaia",
             family: str = "Lindgren") -> uuid.UUID:
    """A chart written as shri_app through the builders (born on DOB, a phone, no email)."""
    engine = create_engine(sync_url(), poolclass=NullPool)
    switch_to_role(engine, "shri_app")
    s = open_session(engine, tenant)
    pid: uuid.UUID = b.patient(s, family=family, given=given).id
    s.commit()
    conn = s.bind
    s.close()
    conn.close()  # type: ignore[union-attr]
    engine.dispose()
    return pid


def _email(admin_engine: Engine, tenant: uuid.UUID, patient: uuid.UUID, value: str, *,
           rank: int | None = None, use: str | None = "home",
           ended: bool = False) -> None:
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO clinical.contact_point (id, tenant_id, patient_id, system, "
                       "value, use, rank, period_end) VALUES (gen_random_uuid(), :t, :p, "
                       "'email', :v, :u, :r, CASE WHEN :e THEN now() - interval '1 day' END)"),
                  {"t": tenant, "p": patient, "v": value, "u": use, "r": rank, "e": ended})


def _issue(app: Engine, tenant: uuid.UUID, patient: uuid.UUID, user: uuid.UUID, *,
           hours: int = 72, sent_to: bool = True) -> tuple[uuid.UUID, str]:
    """The API's issue: an INSERT as shri_app with the address's hash and its masked form."""
    iid, code = uuid.uuid4(), token_hash()
    with app.connect() as c:
        with_clinic(c, tenant)
        c.execute(text("INSERT INTO admin.portal_invitation (id, tenant_id, patient_id, "
                       "code_hmac, issued_by_user_id, expires_at, created_at, sent_to_hash, "
                       "sent_to_masked) VALUES (:i, :t, :p, :h, :u, "
                       "now() + make_interval(hours => :x), "
                       "now() + make_interval(hours => :x - 72), :s, :m)"),
                  {"i": iid, "t": tenant, "p": patient, "h": code, "u": user, "x": hours,
                   "s": token_hash() if sent_to else None, "m": MASKED if sent_to else None})
        c.commit()
    return iid, code


def _setup(admin_engine: Engine, app: Engine, **issue: Any
           ) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, str]:
    tenant = make_tenant(admin_engine)
    user, patient = make_user(admin_engine, tenant), _patient(admin_engine, tenant)
    _email(admin_engine, tenant, patient, ADDRESS, rank=1)
    iid, code = _issue(app, tenant, patient, user, **issue)
    return tenant, patient, iid, code


def _fails(conn: Connection, sql: str, params: dict[str, Any]) -> Any:
    with pytest.raises(DBAPIError) as err:
        conn.execute(text(sql), params)
    conn.rollback()
    return err.value.orig


def _row(admin_engine: Engine, iid: uuid.UUID) -> Any:
    with admin_engine.connect() as c:
        return c.execute(text("SELECT * FROM admin.portal_invitation WHERE id = :i"),
                         {"i": iid}).one()


def _prepare(integration: Engine, iid: uuid.UUID, token: str) -> Any:
    with integration.connect() as c:                     # no clinic set, as the worker
        row = c.execute(PREPARE, {"i": iid, "h": token}).first()
        c.commit()
    return row


# ================================================================== issue: the address
def test_issue_writes_the_address_and_it_never_changes(admin_engine: Engine,
                                                       engines: dict[str, Engine]) -> None:
    tenant, _, iid, _ = _setup(admin_engine, engines["shri_app"])
    row = _row(admin_engine, iid)
    assert len(row.sent_to_hash) == 64 and row.sent_to_masked == MASKED
    assert row.email_token_hmac is None and row.email_prepared_at is None
    with engines["shri_app"].connect() as c:
        for column, value in (("sent_to_hash", token_hash()), ("sent_to_hash", None),
                              ("sent_to_masked", "x***@y***.test")):
            with_clinic(c, tenant)
            err = _fails(c, f"UPDATE admin.portal_invitation SET {column} = :v WHERE id = :i",
                         {"v": value, "i": iid})
            assert err.sqlstate == "P0001", column
    # One issued before 0055 has none, and never gets one later.
    old_tenant, _, old, _ = _setup(admin_engine, engines["shri_app"], sent_to=False)
    with engines["shri_app"].connect() as c:
        with_clinic(c, old_tenant)
        err = _fails(c, "UPDATE admin.portal_invitation SET sent_to_hash = :h, "
                     "sent_to_masked = :m WHERE id = :i",
                     {"h": token_hash(), "m": MASKED, "i": old})
        assert err.sqlstate == "P0001"


def test_the_stored_address_is_a_hash_and_a_masked_form(admin_engine: Engine,
                                                         engines: dict[str, Engine]) -> None:
    tenant = make_tenant(admin_engine)
    user, patient = make_user(admin_engine, tenant), _patient(admin_engine, tenant)
    insert = ("INSERT INTO admin.portal_invitation (id, tenant_id, patient_id, code_hmac, "
              "issued_by_user_id, expires_at, sent_to_hash, sent_to_masked) VALUES "
              "(gen_random_uuid(), :t, :p, :c, :u, now() + interval '1 day', :s, :m)")
    base = {"t": tenant, "p": patient, "u": user}
    with engines["shri_app"].connect() as c:
        for sent, masked, constraint in (
                (ADDRESS, MASKED, "ck_portal_invitation_sent_to_hash_format"),
                (token_hash(), None, "ck_portal_invitation_sent_to_together")):
            with_clinic(c, tenant)
            err = _fails(c, insert, {**base, "c": token_hash(), "s": sent, "m": masked})
            assert err.diag.constraint_name == constraint


# ============================================================ the worker's two columns
def test_shri_app_never_writes_the_emailed_links_columns(admin_engine: Engine,
                                                          engines: dict[str, Engine]) -> None:
    with admin_engine.connect() as c:
        columns = set(c.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'admin' "
            "AND table_name = 'portal_invitation'")).scalars())
        for privilege in ("INSERT", "UPDATE"):
            allowed = {col for col in columns if c.execute(text(
                "SELECT has_column_privilege('shri_app', 'admin.portal_invitation', :c, :p)"),
                {"c": col, "p": privilege}).scalar_one()}
            assert allowed == columns - WORKER_COLUMNS, privilege
            assert not c.execute(text("SELECT has_table_privilege('shri_app', "
                                      "'admin.portal_invitation', :p)"),
                                 {"p": privilege}).scalar_one()
        for role in SERVICE_ROLES:
            if role != "shri_app":
                assert not c.execute(text("SELECT has_any_column_privilege(:r, "
                                          "'admin.portal_invitation', 'SELECT')"),
                                     {"r": role}).scalar_one(), role
    tenant, _, iid, _ = _setup(admin_engine, engines["shri_app"])
    with engines["shri_app"].connect() as c:
        with_clinic(c, tenant)
        err = _fails(c, "UPDATE admin.portal_invitation SET email_token_hmac = :h, "
                     "email_prepared_at = now() WHERE id = :i", {"h": token_hash(), "i": iid})
        assert err.sqlstate == "42501"
        with_clinic(c, tenant)
        err = _fails(c, "INSERT INTO admin.portal_invitation (id, tenant_id, patient_id, "
                     "code_hmac, issued_by_user_id, expires_at, email_token_hmac, "
                     "email_prepared_at) SELECT gen_random_uuid(), tenant_id, patient_id, :c, "
                     "issued_by_user_id, expires_at, :h, now() FROM admin.portal_invitation "
                     "WHERE id = :i", {"c": token_hash(), "h": token_hash(), "i": iid})
        assert err.sqlstate == "42501"
        # Its own columns still work: revoking, as the API does before a new issue.
        with_clinic(c, tenant)
        c.execute(text("UPDATE admin.portal_invitation SET revoked_at = now(), "
                       "updated_at = now() WHERE id = :i"), {"i": iid})
        c.commit()


def test_the_link_changes_only_while_unused_and_its_time_only_moves_forward(
        admin_engine: Engine, engines: dict[str, Engine]) -> None:
    """As the owner (no privilege check), the guard still holds."""
    _, _, iid, _ = _setup(admin_engine, engines["shri_app"])
    assert _prepare(engines["shri_integration"], iid, token_hash()) is not None
    with admin_engine.connect() as c:
        err = _fails(c, "UPDATE admin.portal_invitation SET email_prepared_at = "
                     "email_prepared_at - interval '1 minute' WHERE id = :i", {"i": iid})
        assert err.diag.constraint_name == "portal_invitation_email_prepared_forward"
        err = _fails(c, "UPDATE admin.portal_invitation SET email_token_hmac = NULL, "
                     "email_prepared_at = NULL WHERE id = :i", {"i": iid})
        assert err.diag.constraint_name == "portal_invitation_email_prepared_forward"
        err = _fails(c, "UPDATE admin.portal_invitation SET email_token_hmac = :h WHERE id = :i",
                     {"h": "not-a-hash", "i": iid})
        assert err.diag.constraint_name == "ck_portal_invitation_email_token_hmac_format"
        c.execute(text("UPDATE admin.portal_invitation SET used_at = now() WHERE id = :i"),
                  {"i": iid})
        c.commit()
        err = _fails(c, "UPDATE admin.portal_invitation SET email_token_hmac = :h, "
                     "email_prepared_at = now() WHERE id = :i", {"h": token_hash(), "i": iid})
        assert err.diag.constraint_name == "portal_invitation_email_unused"


# ================================================================ the worker's prepare
def test_prepare_sets_the_link_and_a_retry_replaces_it_with_one_audit_row(
        admin_engine: Engine, engines: dict[str, Engine]) -> None:
    tenant, patient, iid, _ = _setup(admin_engine, engines["shri_app"])
    first, second = token_hash(), token_hash()
    row = _prepare(engines["shri_integration"], iid, first)
    expires = _row(admin_engine, iid).expires_at
    assert (row.address, row.address_masked, row.clinic_name, row.expires_at) == (
        ADDRESS, MASKED, "Test practice", expires)
    stored = _row(admin_engine, iid)
    assert stored.email_token_hmac == first and stored.email_prepared_at is not None
    audit = text("SELECT * FROM audit.audit_event WHERE entity_type = 'PortalInvitation' "
                 "AND entity_id = :i ORDER BY id")
    with admin_engine.connect() as c:
        assert c.execute(audit, {"i": str(iid)}).all() == []        # the first writes none

    assert _prepare(engines["shri_integration"], iid, second).address == ADDRESS
    again = _row(admin_engine, iid)
    assert again.email_token_hmac == second
    assert again.email_prepared_at >= stored.email_prepared_at
    with admin_engine.connect() as c:
        rows = c.execute(audit, {"i": str(iid)}).all()
    assert len(rows) == 1
    event = rows[0]
    assert (event.tenant_id, event.actor_type, event.actor_user_id, event.action,
            event.category, event.outcome, event.patient_id) == (
        tenant, "system", None, "update", "security", "success", patient)
    assert "prepare 2" in event.reason
    written = " ".join(str(v) for v in event)
    for secret in (first, second, stored.sent_to_hash, ADDRESS, MASKED):
        assert secret not in written

    # A third: one more row, counting on.
    _prepare(engines["shri_integration"], iid, token_hash())
    with admin_engine.connect() as c:
        rows = c.execute(audit, {"i": str(iid)}).all()
    assert len(rows) == 2 and "prepare 3" in rows[1].reason

    # The replaced token no longer redeems, and doesn't count as a try.
    with engines["shri_app"].connect() as c:
        assert c.execute(REDEEM, {"h": second, "d": DOB}).first() is None
        c.commit()
    assert _row(admin_engine, iid).failed_tries == 0


def test_prepare_works_only_on_an_unused_invitation(admin_engine: Engine,
                                                    engines: dict[str, Engine]) -> None:
    worker = engines["shri_integration"]
    tenant, _, used, code = _setup(admin_engine, engines["shri_app"])
    with engines["shri_app"].connect() as c:
        assert c.execute(REDEEM, {"h": code, "d": DOB}).one().invitation_id == used
        c.commit()
    _, _, revoked, _ = _setup(admin_engine, engines["shri_app"])
    with admin_engine.begin() as c:
        c.execute(text("UPDATE admin.portal_invitation SET revoked_at = now() WHERE id = :i"),
                  {"i": revoked})
    _, _, expired, _ = _setup(admin_engine, engines["shri_app"], hours=-1)
    for iid in (used, revoked, expired, uuid.uuid4()):
        assert _prepare(worker, iid, token_hash()) is None, iid
    for iid in (used, revoked, expired):
        assert _row(admin_engine, iid).email_token_hmac is None


def test_only_the_worker_may_prepare(admin_engine: Engine, engines: dict[str, Engine]) -> None:
    function = "admin.prepare_portal_invitation_email(uuid, text)"
    with admin_engine.connect() as c:
        for role in SERVICE_ROLES:
            assert c.execute(text("SELECT has_function_privilege(:r, :f, 'EXECUTE')"),
                             {"r": role, "f": function}).scalar_one() == (
                role == "shri_integration"), role
    tenant, _, iid, _ = _setup(admin_engine, engines["shri_app"])
    with engines["shri_app"].connect() as c:
        with_clinic(c, tenant)
        err = _fails(c, "SELECT * FROM admin.prepare_portal_invitation_email(:i, :h)",
                     {"i": iid, "h": token_hash()})
        assert err.sqlstate == "42501"
    # The worker reaches no table itself, only through the function.
    with engines["shri_integration"].connect() as c:
        with_clinic(c, tenant)
        err = _fails(c, "SELECT count(*) FROM admin.portal_invitation", {})
        assert err.sqlstate == "42501"


def test_prepare_puts_the_callers_clinic_back(admin_engine: Engine,
                                              engines: dict[str, Engine]) -> None:
    _, _, iid, _ = _setup(admin_engine, engines["shri_app"])
    other = make_tenant(admin_engine)
    with engines["shri_integration"].connect() as c:
        with_clinic(c, other)
        assert c.execute(PREPARE, {"i": iid, "h": token_hash()}).one().address == ADDRESS
        assert c.execute(text("SELECT current_setting('app.current_tenant_id', true)")
                         ).scalar_one() == str(other)
        c.rollback()
    with engines["shri_integration"].connect() as c:
        assert c.execute(PREPARE, {"i": iid, "h": token_hash()}).one() is not None
        assert c.execute(text("SELECT current_setting('app.current_tenant_id', true)")
                         ).scalar_one() == ""
        c.rollback()


# ============================================================================= redeem
def test_redeem_takes_the_code_or_the_emailed_link(admin_engine: Engine,
                                                   engines: dict[str, Engine]) -> None:
    tenant, patient, by_code, code = _setup(admin_engine, engines["shri_app"])
    _prepare(engines["shri_integration"], by_code, token_hash())
    other = _patient(admin_engine, tenant, "Mira", "Halvorsen")
    by_link, _ = _issue(engines["shri_app"], tenant, other, make_user(admin_engine, tenant))
    link = token_hash()
    _prepare(engines["shri_integration"], by_link, link)
    with engines["shri_app"].connect() as c:                 # no clinic set, as at enrolment
        row = c.execute(REDEEM, {"h": code, "d": DOB}).one()
        c.commit()
        assert (row.tenant_id, row.patient_id, row.invitation_id) == (tenant, patient, by_code)
        row = c.execute(REDEEM, {"h": link, "d": DOB}).one()
        c.commit()
        assert (row.tenant_id, row.patient_id, row.invitation_id) == (tenant, other, by_link)
        assert c.execute(REDEEM, {"h": link, "d": DOB}).first() is None      # single use
        c.commit()


def test_the_fifth_wrong_date_of_birth_revokes_by_either_value(
        admin_engine: Engine, engines: dict[str, Engine]) -> None:
    _, _, iid, code = _setup(admin_engine, engines["shri_app"])
    link = token_hash()
    _prepare(engines["shri_integration"], iid, link)
    wrong = dt.date(2000, 1, 1)
    with engines["shri_app"].connect() as c:
        for value in (code, link, code, link):
            assert c.execute(REDEEM, {"h": value, "d": wrong}).first() is None
            c.commit()
        assert _row(admin_engine, iid).revoked_at is None
        assert c.execute(REDEEM, {"h": link, "d": wrong}).first() is None   # the fifth
        c.commit()
        for value in (code, link):
            assert c.execute(REDEEM, {"h": value, "d": DOB}).first() is None
    inv = _row(admin_engine, iid)
    assert inv.failed_tries == 5 and inv.revoked_at is not None


# ================================================================ the chart's email
def test_the_charts_email_by_rank_skipping_old_and_ended(admin_engine: Engine,
                                                         engines: dict[str, Engine]) -> None:
    tenant = make_tenant(admin_engine)
    patient = _patient(admin_engine, tenant)
    email = text("SELECT admin.patient_contact_email(:p)")

    def current() -> str | None:
        with engines["shri_app"].connect() as c:
            with_clinic(c, tenant)
            value: str | None = c.execute(email, {"p": patient}).scalar_one()
            return value

    assert current() is None                                   # none at all
    _email(admin_engine, tenant, patient, "kaia.unranked@example.test")
    assert current() == "kaia.unranked@example.test"           # unranked, but the only one
    _email(admin_engine, tenant, patient, "kaia.second@example.test", rank=2)
    assert current() == "kaia.second@example.test"             # any rank before none
    _email(admin_engine, tenant, patient, "kaia.first@example.test", rank=1)
    assert current() == "kaia.first@example.test"
    _email(admin_engine, tenant, patient, "kaia.old@example.test", rank=1, use="old")
    _email(admin_engine, tenant, patient, "kaia.ended@example.test", rank=1, ended=True)
    assert current() == "kaia.first@example.test"
    # Another clinic's session sees no chart, so no email.
    with engines["shri_app"].connect() as c:
        with_clinic(c, make_tenant(admin_engine))
        assert c.execute(email, {"p": patient}).scalar_one() is None
    with admin_engine.connect() as c:
        for role in SERVICE_ROLES:
            assert c.execute(text("SELECT has_function_privilege(:r, "
                                  "'admin.patient_contact_email(uuid)', 'EXECUTE')"),
                             {"r": role}).scalar_one() == (role == "shri_app"), role
        definer, config = c.execute(text(
            "SELECT prosecdef, proconfig FROM pg_proc "
            "WHERE oid = 'admin.patient_contact_email(uuid)'::regprocedure")).one()
    assert not definer and config == ["search_path=pg_catalog, pg_temp"]
