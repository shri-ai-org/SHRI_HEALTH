"""Migration 0061: audit.verify_audit_chains(), the audit chain check across clinics that core's
`python -m app.core.audit_verify` runs as shri_maintenance (Thulasi's ask on #85).

One head row per chain (the platform's, then every clinic's), and one row per problem
public.shri_audit_verify finds; no event content. Events are written as the superuser with the
clinic set, so the chain trigger (SECURITY DEFINER, as shri_migrator) numbers them in that
clinic. A chain is broken as the superuser with triggers off for one transaction
(session_replication_role = replica), since the insert-only trigger refuses every update and
delete. Every value is synthetic.
"""
from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from app.db.tests.conftest import SKIP_WITHOUT_DATABASE, make_tenant, switch_to_role, sync_url

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

FUNCTION = "audit.verify_audit_chains()"
VERIFY = text(f"SELECT tenant_id, head_seq, head_hash, seq, audit_id, problem FROM {FUNCTION}")
#: Synthetic content written into every test event, none of which may come back.
CONTENT = {"actor_display": "Zebra Synthetic Auditor", "reason": "synthetic-reason-marker",
           "user_agent": "synthetic-agent-marker/1.0", "correlation_id": "synthetic-corr-marker",
           "entity_id": "synthetic-entity-marker"}
EDITED = "hash mismatch: event content was altered"
UNLINKED = "prev_hash does not match the previous event"
Row = tuple[Any, ...]


@pytest.fixture(scope="module")
def maintenance_engine() -> Iterator[Engine]:
    engine = create_engine(sync_url(), poolclass=NullPool)
    switch_to_role(engine, "shri_maintenance", require_search_path=False)
    yield engine
    engine.dispose()


def _chain(admin_engine: Engine, tenant: uuid.UUID | None, n: int) -> list[Row]:
    """``n`` events in ``tenant``'s chain (None: the platform's); (chain_seq, id, hash) each."""
    with admin_engine.begin() as c:
        c.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"),
                  {"t": "" if tenant is None else str(tenant)})
        rows = []
        for _ in range(n):       # one statement each: the trigger numbers from the last row
            rows.append(tuple(c.execute(text(
                "INSERT INTO audit.audit_event (tenant_id, actor_type, actor_display, action, "
                "category, outcome, entity_type, entity_id, reason, user_agent, correlation_id) "
                "VALUES (:t, 'system', :actor_display, :action, :category, 'success', "
                "'Patient', :entity_id, :reason, :user_agent, :correlation_id) "
                "RETURNING chain_seq, id, hash"),
                {"t": tenant, **CONTENT,
                 "action": "read" if tenant else "login",
                 "category": "phi-read" if tenant else "security"}).one()))
    return rows


def _tamper(admin_engine: Engine, *statements: tuple[str, dict[str, Any]]) -> None:
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        for sql, params in statements:
            c.execute(text(sql), params)


def _verify(engine: Engine, clinic: uuid.UUID | None = None) -> tuple[list[Row], str | None]:
    """The function's rows, and the clinic setting just after it, in one transaction."""
    with engine.connect() as c:
        if clinic is not None:
            c.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"),
                      {"t": str(clinic)})
        rows = [tuple(r) for r in c.execute(VERIFY)]
        after = c.execute(text("SELECT current_setting('app.current_tenant_id', true)")).scalar()
        c.rollback()
    return rows, after


def _of(rows: list[Row], tenant: uuid.UUID | None) -> list[Row]:
    return [r for r in rows if r[0] == tenant]


def _head(tenant: uuid.UUID, last: Row | None) -> Row:
    return (tenant, None, None, None, None, None) if last is None else \
        (tenant, last[0], last[2], None, None, None)


def _verify_as_admin(admin_engine: Engine, tenant: uuid.UUID) -> list[Row]:
    with admin_engine.connect() as c:
        return [(tenant, None, None, *r) for r in c.execute(text(
            "SELECT seq, audit_id, problem FROM public.shri_audit_verify(:t)"), {"t": tenant})]


# ================================================================================ intact chains
def test_every_clinic_gets_one_head_row_with_its_last_seq_and_hash(
        admin_engine: Engine, maintenance_engine: Engine) -> None:
    t1, t2, empty = (make_tenant(admin_engine) for _ in range(3))
    c1, c2 = _chain(admin_engine, t1, 3), _chain(admin_engine, t2, 2)
    rows, _ = _verify(maintenance_engine)            # no clinic set
    assert _of(rows, t1) == [_head(t1, c1[-1])]
    assert _of(rows, t2) == [_head(t2, c2[-1])]
    assert _of(rows, empty) == [_head(empty, None)]  # a clinic with no events: NULL head
    # Every clinic, once, in id order, after the platform's chain.
    heads = [r[0] for r in rows if r[5] is None]
    with admin_engine.connect() as c:
        clinics = c.execute(text("SELECT id FROM admin.tenant ORDER BY id")).scalars().all()
    assert heads == [None, *clinics]
    assert rows[0][0] is None and rows[0][5] is None


def test_the_platform_chain_has_its_head_row(admin_engine: Engine,
                                             maintenance_engine: Engine) -> None:
    last = _chain(admin_engine, None, 2)[-1]
    rows, _ = _verify(maintenance_engine)
    platform = [r for r in rows if r[0] is None and r[5] is None]
    assert platform == [(None, last[0], last[2], None, None, None)]


# =============================================================================== broken chains
def _edited(rows: list[Row]) -> list[tuple[str, dict[str, Any]]]:
    return [("UPDATE audit.audit_event SET action = 'export' WHERE id = :i", {"i": rows[1][1]})]


def _deleted(rows: list[Row]) -> list[tuple[str, dict[str, Any]]]:
    return [("DELETE FROM audit.audit_event WHERE id = :i", {"i": rows[2][1]})]


def _unlinked(rows: list[Row]) -> list[tuple[str, dict[str, Any]]]:
    """A wrong prev_hash on the second event, its own hash recomputed so only the links break."""
    return [("UPDATE audit.audit_event SET prev_hash = repeat('0', 64) WHERE id = :i",
             {"i": rows[1][1]}),
            ("UPDATE audit.audit_event a SET hash = encode(public.digest("
             "public.shri_audit_payload(a), 'sha256'), 'hex') WHERE a.id = :i",
             {"i": rows[1][1]})]


@pytest.mark.parametrize(("tamper", "expected"), [
    # (index of the event named, problem) for each problem row
    (_edited, [(1, EDITED)]),
    (_deleted, [(3, "gap: expected chain_seq 3"), (3, UNLINKED)]),
    (_unlinked, [(1, UNLINKED), (2, UNLINKED)]),
], ids=["edited-row", "deleted-middle-row", "broken-link"])
def test_a_broken_chain_gives_a_problem_row_naming_seq_and_audit_id(
        admin_engine: Engine, maintenance_engine: Engine, tamper: Any,
        expected: list[tuple[int, str]]) -> None:
    broken, other = make_tenant(admin_engine), make_tenant(admin_engine)
    events = _chain(admin_engine, broken, 5)
    others = _chain(admin_engine, other, 3)
    _tamper(admin_engine, *tamper(events))
    rows, _ = _verify(maintenance_engine)
    problems = [(broken, None, None, events[i][0], events[i][1], p) for i, p in expected]
    assert _of(rows, broken) == [_head(broken, events[-1]), *problems]
    # Exactly what shri_audit_verify finds in that chain.
    assert _of(rows, broken)[1:] == _verify_as_admin(admin_engine, broken)
    # Another clinic's chain is unaffected.
    assert _of(rows, other) == [_head(other, others[-1])]


def test_a_cut_off_tail_moves_the_head_back(admin_engine: Engine,
                                            maintenance_engine: Engine) -> None:
    """No link is broken, so only the head shows it: the job compares it with its anchor."""
    t = make_tenant(admin_engine)
    events = _chain(admin_engine, t, 4)
    assert _of(_verify(maintenance_engine)[0], t) == [_head(t, events[-1])]
    _tamper(admin_engine, ("DELETE FROM audit.audit_event WHERE id = :i", {"i": events[-1][1]}))
    assert _of(_verify(maintenance_engine)[0], t) == [_head(t, events[-2])]


# ================================================================================== the contract
def test_it_returns_no_event_content(admin_engine: Engine, maintenance_engine: Engine) -> None:
    with admin_engine.connect() as c:
        result = c.execute(text("SELECT pg_get_function_result(CAST(:f AS regprocedure))"),
                           {"f": FUNCTION}).scalar_one()
    assert result == ("TABLE(tenant_id uuid, head_seq bigint, head_hash text, seq bigint, "
                      "audit_id bigint, problem text)")
    t = make_tenant(admin_engine)
    events = _chain(admin_engine, t, 3)
    _tamper(admin_engine, *_edited(events))
    rows, _ = _verify(maintenance_engine)
    with admin_engine.connect() as c:
        uuids = {str(u) for u in c.execute(text(
            "SELECT event_uuid FROM audit.audit_event WHERE tenant_id = :t"), {"t": t}).scalars()}
    values = {str(v) for r in rows for v in r if v is not None}
    for marker in (*CONTENT.values(), *uuids):
        assert not any(marker in v for v in values), marker
    texts = {r[5] for r in rows if r[5] is not None}
    assert all(p in (EDITED, UNLINKED) or p.startswith("gap: expected chain_seq ")
               for p in texts), texts


def test_a_caller_s_clinic_setting_changes_nothing_and_comes_back(
        admin_engine: Engine, maintenance_engine: Engine) -> None:
    t1, t2 = make_tenant(admin_engine), make_tenant(admin_engine)
    c1 = _chain(admin_engine, t1, 2)
    unset, after_unset = _verify(maintenance_engine)
    in_t2, after_t2 = _verify(maintenance_engine, clinic=t2)
    assert in_t2 == unset                            # every clinic, whatever the caller's
    assert _of(in_t2, t1) == [_head(t1, c1[-1])]
    assert after_t2 == str(t2)
    assert after_unset in (None, "")


def test_the_maintenance_role_still_reads_no_audit_table(maintenance_engine: Engine) -> None:
    with maintenance_engine.connect() as c, pytest.raises(DBAPIError) as e:
        c.execute(text("SELECT count(*) FROM audit.audit_event"))
    assert getattr(e.value.orig, "sqlstate", None) == "42501"


def test_the_clinic_list_policy_is_the_migrator_s_alone(admin_engine: Engine) -> None:
    """migrator_audit_verify_clinics lets the definer function list the clinics; a service role
    still sees only its own clinic's row, and audit_event gains no policy."""
    with admin_engine.connect() as c:
        policy = c.execute(text(
            "SELECT cmd, roles::text[], permissive FROM pg_policies WHERE schemaname = 'admin' "
            "AND tablename = 'tenant' AND policyname = 'migrator_audit_verify_clinics'")).one()
        audit = c.execute(text(
            "SELECT policyname FROM pg_policies WHERE schemaname = 'audit' "
            "AND tablename = 'audit_event' ORDER BY policyname")).scalars().all()
    assert tuple(policy) == ("SELECT", ["shri_migrator"], "PERMISSIVE")
    assert audit == ["migrator_platform_chain", "platform_security_insert", "tenant_isolation"]
    t = make_tenant(admin_engine)
    make_tenant(admin_engine)
    with admin_engine.connect() as c:
        c.execute(text("SET LOCAL ROLE shri_app"))
        c.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": str(t)})
        assert c.execute(text("SELECT id FROM admin.tenant")).scalars().all() == [t]
        c.rollback()
