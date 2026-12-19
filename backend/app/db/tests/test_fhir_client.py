"""Migration 0041: /fhir's machine clients (#554). A token resolves to its client, clinic and
scopes only while the client is neither revoked nor expired, through admin.lookup_fhir_client
as shri_fhir_reader with no clinic set, as core's token check runs; no service role reads the
table itself. Every token here is random test data."""
from __future__ import annotations

import datetime as dt
import hashlib
import secrets
import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.pool import NullPool

from app.db.tests.conftest import (
    SERVICE_ROLES,
    SKIP_WITHOUT_DATABASE,
    make_tenant,
    switch_to_role,
    sync_url,
)

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

LOOKUP = text("SELECT * FROM admin.lookup_fhir_client(:h)")
FUNCTION = "admin.lookup_fhir_client(text)"


@pytest.fixture(scope="module")
def reader() -> Iterator[Engine]:
    engine = create_engine(sync_url(), poolclass=NullPool)
    switch_to_role(engine, "shri_fhir_reader", require_search_path=False)
    yield engine
    engine.dispose()


def _client(admin: Engine, tenant: uuid.UUID, *, scopes: tuple[str, ...] = ("system/*.read",),
            expires: dt.timedelta | None = None, revoked: bool = False) -> tuple[uuid.UUID, str]:
    """A client with a fresh random token; returns its ID and the token's hash."""
    client, token_hash = uuid.uuid4(), hashlib.sha256(secrets.token_bytes(32)).hexdigest()
    with admin.begin() as c:
        c.execute(text(
            "INSERT INTO admin.fhir_client (id, tenant_id, name, token_hash, scopes, expires_at, "
            "revoked_at) VALUES (:i, :t, 'Test exchange partner', :h, :s, now() + :e, "
            "CASE WHEN :r THEN now() END)"),
            {"i": client, "t": tenant, "h": token_hash, "s": list(scopes), "e": expires,
             "r": revoked})
    return client, token_hash


def test_a_live_token_gives_its_client_clinic_and_scopes(admin_engine: Engine,
                                                          reader: Engine) -> None:
    tenant = make_tenant(admin_engine)
    client, live = _client(admin_engine, tenant, scopes=("system/Patient.read",
                                                         "system/Observation.read"))
    _, no_end = _client(admin_engine, tenant, expires=None)
    with reader.connect() as c:                          # no clinic set, as at the token check
        found = c.execute(LOOKUP, {"h": live}).one()
        assert (found.client_id, found.tenant_id) == (client, tenant)
        assert found.scopes == ["system/Patient.read", "system/Observation.read"]
        assert c.execute(LOOKUP, {"h": no_end}).one().tenant_id == tenant


def test_a_revoked_expired_or_unknown_token_gives_nothing(admin_engine: Engine,
                                                          reader: Engine) -> None:
    tenant = make_tenant(admin_engine)
    _, revoked = _client(admin_engine, tenant, revoked=True)
    _, expired = _client(admin_engine, tenant, expires=dt.timedelta(seconds=-1))
    _, later = _client(admin_engine, tenant, expires=dt.timedelta(days=30))
    with reader.connect() as c:
        for token_hash in (revoked, expired, hashlib.sha256(b"unknown").hexdigest(), ""):
            assert c.execute(LOOKUP, {"h": token_hash}).first() is None
        assert c.execute(LOOKUP, {"h": later}).first() is not None


@pytest.mark.parametrize("role", SERVICE_ROLES)
def test_no_service_role_reads_the_table(role: str) -> None:
    engine = create_engine(sync_url(), poolclass=NullPool)
    switch_to_role(engine, role, require_search_path=False)
    try:
        with engine.connect() as c, pytest.raises((ProgrammingError, DBAPIError)):
            c.execute(text("SELECT count(*) FROM admin.fhir_client")).scalar_one()
    finally:
        engine.dispose()


def test_the_lookup_runs_as_its_owner_for_shri_fhir_reader_only(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        definer, config, owner, volatility = c.execute(text(
            "SELECT p.prosecdef, p.proconfig, pg_get_userbyid(p.proowner), p.provolatile "
            "FROM pg_proc p WHERE p.oid = CAST(:f AS regprocedure)"), {"f": FUNCTION}).one()
        assert definer and owner == "shri_migrator" and volatility == "s"
        assert config == ["search_path=pg_catalog, pg_temp"]
        for role in SERVICE_ROLES:
            assert c.execute(text("SELECT has_function_privilege(:r, :f, 'EXECUTE')"),
                             {"r": role, "f": FUNCTION}).scalar_one() == (
                role == "shri_fhir_reader")
        assert c.execute(text("SELECT has_function_privilege('public', :f, 'EXECUTE')"),
                         {"f": FUNCTION}).scalar_one() is False
        # USAGE on admin resolves the name; it opens no admin table to the /fhir role.
        assert c.execute(text(
            "SELECT count(*) FROM information_schema.role_table_grants WHERE grantee = "
            "'shri_fhir_reader' AND table_schema = 'admin'")).scalar_one() == 0


def test_the_clinic_policy_and_the_migrators_live_client_read_only(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        policies = c.execute(text(
            "SELECT policyname, cmd, roles::text[] FROM pg_policies WHERE schemaname = 'admin' "
            "AND tablename = 'fhir_client' ORDER BY policyname")).all()
        assert [tuple(p) for p in policies] == [
            ("migrator_fhir_client_lookup", "SELECT", ["shri_migrator"]),
            ("tenant_isolation", "ALL", ["public"])]
        forced = c.execute(text("SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
                                "WHERE oid = 'admin.fhir_client'::regclass")).scalar_one()
        assert forced


@pytest.mark.parametrize(("column", "value", "constraint"), [
    ("token_hash", "not-a-hash", "ck_fhir_client_token_hash_format"),
    ("name", "   ", "ck_fhir_client_name_given"),
    ("scopes", [], "ck_fhir_client_scopes_given"),
])
def test_the_table_refuses_a_bad_row(admin_engine: Engine, column: str, value: object,
                                     constraint: str) -> None:
    row = {"id": uuid.uuid4(), "tenant_id": make_tenant(admin_engine), "name": "Test partner",
           "token_hash": hashlib.sha256(secrets.token_bytes(32)).hexdigest(),
           "scopes": ["system/*.read"], column: value}
    with admin_engine.begin() as c, pytest.raises(DBAPIError, match=constraint):
        c.execute(text("INSERT INTO admin.fhir_client (id, tenant_id, name, token_hash, scopes) "
                       "VALUES (:id, :tenant_id, :name, :token_hash, :scopes)"), row)
