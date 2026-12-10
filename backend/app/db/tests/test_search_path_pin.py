"""Migration 0038: every trigger function and every SECURITY DEFINER function in clinical,
admin, audit and public runs with search_path pinned to pg_catalog, pg_temp, and names every
table and every one of our functions with its schema (Thulasi's #424 review; Anand's plan).

A function that resolved a bare name through the caller's search_path, or through a pinned path
naming our schemas, could be pointed at another table or function by whoever could create one
there. Pinned to pg_catalog, pg_temp, it finds only built-ins bare.
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.db.tests import builders as b
from app.db.tests.conftest import SERVICE_ROLES, SKIP_WITHOUT_DATABASE
from app.db.tests.test_db_rules import fails
from app.db.tools.server_check import PINNED_SEARCH_PATH

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

#: Functions allowed another search_path, each with the reason. Empty: none is. A function
#: added here must be named with its arguments (regprocedure text) and say why.
EXCEPTIONS: dict[str, str] = {}

_FUNCTIONS = """
SELECT p.oid::regprocedure::text AS name, p.prosecdef AS definer,
       p.prorettype = 'trigger'::regtype AS is_trigger, p.proconfig AS config
  FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
 WHERE n.nspname IN ('clinical', 'admin', 'audit', 'public')
   AND (p.prosecdef OR p.prorettype = 'trigger'::regtype)
"""


def test_every_trigger_and_definer_function_pins_search_path(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        rows = c.execute(text(_FUNCTIONS)).all()
    names = {r.name for r in rows}
    # The query sees what it should: a few of each kind, so it can't pass on an empty list.
    assert {"shri_fhir_touch_parent()", "shri_fhir_history()", "shri_audit_chain()",
            "admin.portal_request_refill(uuid)",
            "audit.record_fhir_lookup_denied(text,uuid)"} <= names, names
    unpinned = {r.name: r.config for r in rows
                if PINNED_SEARCH_PATH not in (r.config or [])}
    assert set(unpinned) - set(EXCEPTIONS) == set(), unpinned
    # No exception outlives its function or its need.
    assert set(EXCEPTIONS) <= set(unpinned), set(EXCEPTIONS) - set(unpinned)
    # The pin is the only search_path setting each one has.
    for r in rows:
        if r.name not in EXCEPTIONS:
            paths = [s for s in r.config if s.startswith("search_path=")]
            assert paths == [PINNED_SEARCH_PATH], (r.name, r.config)


@pytest.mark.parametrize(("table", "qualified"), [
    ("service_request", "clinical.service_request"),
    ("employer", "admin.employer"),
    ("audit_event", "audit.audit_event"),
])
def test_a_bare_trigger_argument_resolves_in_our_schemas(admin_engine: Engine, table: str,
                                                         qualified: str) -> None:
    with admin_engine.connect() as c:
        got = c.execute(text("SELECT public.shri_qualified_table(:t)"), {"t": table}).scalar()
    assert got == qualified


def test_no_table_name_is_in_two_of_our_schemas(admin_engine: Engine) -> None:
    """shri_qualified_table's one assumption: a bare name finds the same table whichever
    order the schemas are searched in."""
    with admin_engine.connect() as c:
        tables = c.execute(text(
            "SELECT c.relname FROM pg_catalog.pg_class c "
            "JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relkind IN ('r', 'p') AND n.nspname IN ('clinical', 'admin', 'audit')"
        )).scalars().all()
        shared = c.execute(text(
            "SELECT c.relname, array_agg(n.nspname::text ORDER BY n.nspname) "
            "FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relkind IN ('r', 'p') AND n.nspname IN ('clinical', 'admin', 'audit') "
            "GROUP BY c.relname HAVING count(*) > 1")).all()
    # The query sees tables in each schema, so it can't pass on an empty list.
    assert {"patient", "employer", "audit_event"} <= set(tables)
    assert shared == []


#: Who may execute shri_qualified_table: the owner and the service roles whose own writes fire
#: a trigger that calls it.
_HELPER = "public.shri_qualified_table(text)"
_EXECUTORS = {"shri_migrator", "shri_app", "shri_integration", "shri_portal"}
_ALL_ROLES = (*SERVICE_ROLES, "shri_migrator")

#: The roles that can insert, update (any column) or delete a table carrying
#: shri_fhir_touch_parent or shri_child_frozen_guard.
_WRITERS = """
SELECT r.rolname FROM pg_catalog.pg_roles r
 WHERE r.rolname = ANY(CAST(:roles AS text[])) AND EXISTS (
   SELECT 1 FROM pg_catalog.pg_trigger t
    WHERE t.tgfoid IN ('public.shri_fhir_touch_parent()'::regprocedure,
                       'public.shri_child_frozen_guard()'::regprocedure)
      AND (has_any_column_privilege(r.oid, t.tgrelid, 'INSERT')
           OR has_any_column_privilege(r.oid, t.tgrelid, 'UPDATE')
           OR has_table_privilege(r.oid, t.tgrelid, 'DELETE')))
"""


def test_only_the_roles_whose_writes_need_the_helper_may_execute_it(
        admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT has_function_privilege('public', :f, 'EXECUTE')"),
                         {"f": _HELPER}).scalar_one() is False
        may = {role for role in _ALL_ROLES
               if c.execute(text("SELECT has_function_privilege(:r, :f, 'EXECUTE')"),
                            {"r": role, "f": _HELPER}).scalar_one()}
        writers = set(c.execute(text(_WRITERS), {"roles": list(_ALL_ROLES)}).scalars())
    assert may == _EXECUTORS
    # Every role that can write a child table may execute it (or its writes would fail), and
    # no other role may.
    assert writers == _EXECUTORS


@pytest.mark.parametrize("role", sorted(_EXECUTORS))
def test_each_granted_role_runs_the_helper(admin_engine: Engine, role: str) -> None:
    with admin_engine.connect() as c:
        try:
            c.execute(text(f"SET LOCAL ROLE {role}"))
            got = c.execute(text("SELECT public.shri_qualified_table('employer')")).scalar()
        finally:
            c.rollback()
    assert got == "admin.employer"


@pytest.mark.parametrize("role", sorted(set(SERVICE_ROLES) - _EXECUTORS))
def test_the_other_service_roles_cannot_run_the_helper(admin_engine: Engine,
                                                       role: str) -> None:
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT has_function_privilege(:r, :f, 'EXECUTE')"),
                         {"r": role, "f": _HELPER}).scalar_one() is False
        # The same transaction (autobegun above); SET LOCAL ends with the rollback.
        try:
            c.execute(text(f"SET LOCAL ROLE {role}"))
            with pytest.raises(DBAPIError) as e:
                c.execute(text("SELECT public.shri_qualified_table('employer')"))
        finally:
            c.rollback()
    # Refused, whether for the function or (where public's USAGE is revoked) the schema.
    assert getattr(e.value.orig, "sqlstate", None) == "42501", e.value


def test_a_table_in_none_of_our_schemas_is_refused(db: Session) -> None:
    for missing in ("pg_class", "no_such_table"):
        with fails(db, "42P01", message="does not exist in clinical, admin or audit"):
            db.execute(text("SELECT public.shri_qualified_table(:t)"), {"t": missing})


def test_the_triggers_need_nothing_on_the_callers_search_path(db: Session) -> None:
    """As shri_app with an empty search_path: an admin row touches its clinical parent
    (shri_fhir_touch_parent across schemas, then shri_fhir_version, and at commit
    shri_fhir_history with the snapshot); before 0038 this failed ("relation does not
    exist")."""
    pt = b.patient(db)
    db.commit()
    assert pt.meta_version_id == 1
    tenant = db.info["tenant_id"]
    db.execute(text("SELECT set_config('search_path', '', false)"))
    db.execute(text(
        "INSERT INTO admin.employer (id, tenant_id, patient_id, name) "
        "VALUES (CAST(:i AS uuid), CAST(:t AS uuid), CAST(:p AS uuid), 'Acme Tools')"),
        {"i": str(uuid.uuid4()), "t": str(tenant), "p": str(pt.id)})
    db.commit()
    version, history = db.execute(text(
        "SELECT p.meta_version_id, (SELECT count(*) FROM clinical.fhir_resource_history h "
        "WHERE h.resource_type = 'Patient' AND h.resource_id = p.id) "
        "FROM clinical.patient p WHERE p.id = CAST(:p AS uuid)"), {"p": str(pt.id)}).one()
    assert (version, history) == (2, 2)
