"""Migration 0057: the patient's own portal sessions (listMyPortalSessions and
signOutOfPortalEverywhere, contract #859). admin.portal_my_sessions() lists the live sessions of
the session patient's own account, the current one first, without a token, hash or Keycloak
session ID; admin.portal_end_my_sessions() ends every one not yet ended and returns their IDs
and Keycloak session IDs. Both run as shri_portal, which still has no privilege on the session
or account tables. Run as the real roles against the real database. Synthetic data only."""
from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from app.db.tests import builders as b
from app.db.tests.conftest import SERVICE_ROLES, SKIP_WITHOUT_DATABASE, make_tenant, open_session
from app.db.tests.test_core_runtime import token_hash
from app.db.tests.test_portal_access import _as_patient, chart, portal_engine

__all__ = ["chart", "portal_engine"]       # fixtures, used by name
pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

FUNCTIONS = {"admin.portal_my_sessions(uuid)", "admin.portal_end_my_sessions()"}
LIST = "SELECT * FROM admin.portal_my_sessions(:cur)"
END = "SELECT * FROM admin.portal_end_my_sessions()"
ENC = "vault:v1:c2VjcmV0"


def _account(c: Connection, tenant: uuid.UUID, patient: uuid.UUID,
             method: str = "keycloak") -> uuid.UUID:
    aid = uuid.uuid4()
    c.execute(text("INSERT INTO admin.portal_account (id, tenant_id, keycloak_user_id, patient_id, "
                   "status, enrolled_at, sign_in_method) VALUES (:i, :t, :k, :p, 'active', now(), "
                   ":m)"),
              {"i": aid, "t": tenant, "p": patient, "m": method,
               "k": f"kc-{aid}" if method == "keycloak" else None})
    return aid


def _session(c: Connection, tenant: uuid.UUID, account: uuid.UUID, patient: uuid.UUID, *,
             method: str = "keycloak", sid: str | None = None, active_min_ago: int = 1,
             idle_min: int = 14, hours: float = 3, revoked: bool = False) -> uuid.UUID:
    """A session last used ``active_min_ago`` minutes ago, idle-expiring ``idle_min`` minutes
    from now and absolutely expiring ``hours`` from now (negative: in the past)."""
    sid_ = uuid.uuid4()
    enc = ENC if method == "keycloak" else None
    c.execute(text(
        "INSERT INTO admin.portal_session (id, tenant_id, account_id, patient_id, token_hash, "
        "sign_in_method, keycloak_access_token_enc, keycloak_refresh_token_enc, keycloak_sid, "
        "created_at, last_activity_at, idle_expires_at, expires_at, revoked_at) VALUES "
        "(:i, :t, :a, :p, :h, :m, :e, :e, :sid, now() - interval '1 hour', "
        "now() - make_interval(mins => :ago), now() + make_interval(mins => :idle), "
        "now() + make_interval(secs => :x * 3600), "
        "CASE WHEN :rev THEN now() - interval '5 minutes' END)"),
        {"i": sid_, "t": tenant, "a": account, "p": patient, "h": token_hash(), "m": method,
         "e": enc, "sid": sid, "ago": active_min_ago, "idle": idle_min, "x": hours,
         "rev": revoked})
    return sid_


def _refusal(c: Connection, sql: str, params: dict[str, Any] | None = None) -> str:
    savepoint = c.begin_nested()
    with pytest.raises(DBAPIError) as err:
        c.execute(text(sql), params or {})
    savepoint.rollback()
    return str(getattr(err.value.orig, "sqlstate", ""))


def _other_clinic(admin_engine: Engine, app_engine: Engine) -> tuple[uuid.UUID, uuid.UUID]:
    """Another clinic with one patient: (clinic, patient)."""
    tenant = make_tenant(admin_engine)
    s = open_session(app_engine, tenant)
    patient: uuid.UUID = b.patient(s, "Okafor905", "Test").id
    s.commit()
    conn = s.bind
    s.close()
    conn.close()  # type: ignore[union-attr]
    return tenant, patient


@pytest.fixture
def sessions(admin_engine: Engine, app_engine: Engine, chart: dict[str, Any]) -> dict[str, Any]:
    """The chart's patient ("me", Keycloak) with live, ended and expired sessions; the other
    patient of the clinic (a demo-phone account) and a patient of another clinic, one live
    session each."""
    t, me, other = chart["tenant"], chart["me"]["pt"].id, chart["other"]["pt"].id
    t2, far = _other_clinic(admin_engine, app_engine)
    with admin_engine.begin() as c:
        mine = _account(c, t, me)
        out: dict[str, Any] = {
            "current": _session(c, t, mine, me, sid="kc-current", active_min_ago=10),
            "newest": _session(c, t, mine, me, sid="kc-newest", active_min_ago=1),
            "older": _session(c, t, mine, me, sid=None, active_min_ago=5),
            "revoked": _session(c, t, mine, me, sid="kc-revoked", revoked=True),
            "idle": _session(c, t, mine, me, sid="kc-idle", active_min_ago=20, idle_min=-5),
            "expired": _session(c, t, mine, me, sid="kc-expired", active_min_ago=30,
                                idle_min=-20, hours=-0.25),
        }
        demo = _account(c, t, other, "demo-phone")
        out["other"] = _session(c, t, demo, other, method="demo-phone")
        far_account = _account(c, t2, far)
        out["far"] = _session(c, t2, far_account, far, sid="kc-far")
    out["far_clinic"], out["far_patient"] = t2, far
    return out


def _revoked_at(admin_engine: Engine, ids: list[uuid.UUID]) -> dict[uuid.UUID, Any]:
    with admin_engine.connect() as c:
        return {r.id: r.revoked_at for r in c.execute(text(
            "SELECT id, revoked_at FROM admin.portal_session WHERE id = ANY(:ids)"),
            {"ids": ids})}


def test_she_sees_only_her_live_sessions_current_first_then_most_recently_used(
        portal_engine: Engine, chart: dict[str, Any], sessions: dict[str, Any]) -> None:
    with portal_engine.begin() as c:
        _as_patient(c, chart)
        result = c.execute(text(LIST), {"cur": sessions["current"]})
        rows = result.all()
        # Exactly the contract's fields: never a token, its hash, the Keycloak sid or method.
        assert list(result.keys()) == ["id", "current", "created_at", "last_active_at",
                                       "idle_expires_at", "expires_at"]
        assert [(r.id, r.current) for r in rows] == [
            (sessions["current"], True), (sessions["newest"], False), (sessions["older"], False)]
        assert rows[0].last_active_at < rows[2].last_active_at < rows[1].last_active_at
        assert all(r.created_at < r.last_active_at < r.idle_expires_at <= r.expires_at
                   for r in rows)
        # No current session given, or another patient's: none is current, the same three.
        none_current = c.execute(text(LIST), {"cur": None}).all()
        assert [(r.id, r.current) for r in none_current] == [
            (sessions["newest"], False), (sessions["older"], False), (sessions["current"], False)]
        not_hers = c.execute(text(LIST), {"cur": sessions["other"]}).all()
        assert {r.id for r in not_hers} == {sessions["current"], sessions["newest"],
                                            sessions["older"]}
        assert not any(r.current for r in not_hers)
        # The other patient of the clinic sees only hers.
        _as_patient(c, chart, "other")
        assert [(r.id, r.current) for r in c.execute(text(LIST), {"cur": sessions["other"]})] == [
            (sessions["other"], True)]


def test_reading_the_list_never_extends_a_session(
        portal_engine: Engine, admin_engine: Engine, chart: dict[str, Any],
        sessions: dict[str, Any]) -> None:
    query = ("SELECT id, last_activity_at, idle_expires_at, updated_at FROM admin.portal_session "
             "WHERE id = ANY(:ids) ORDER BY id")
    ids = [sessions["current"], sessions["newest"], sessions["older"]]
    with admin_engine.connect() as c:
        before = c.execute(text(query), {"ids": ids}).all()
    with portal_engine.begin() as c:
        _as_patient(c, chart)
        c.execute(text(LIST), {"cur": sessions["current"]}).all()
    with admin_engine.connect() as c:
        assert c.execute(text(query), {"ids": ids}).all() == before


def test_signing_out_everywhere_ends_every_session_of_her_account_and_only_hers(
        portal_engine: Engine, admin_engine: Engine, chart: dict[str, Any],
        sessions: dict[str, Any]) -> None:
    every = [v for k, v in sessions.items() if k not in ("far_clinic", "far_patient")]
    before = _revoked_at(admin_engine, every)
    with portal_engine.begin() as c:
        _as_patient(c, chart)
        result = c.execute(text(END))
        ended = {r.session_id: r.keycloak_sid for r in result}
        assert list(result.keys()) == ["session_id", "keycloak_sid"]
    # Live ones, and the idle-expired and expired ones never revoked (the realm's SSO session
    # may outlive the portal's idle limit); not the one already revoked.
    assert ended == {sessions["current"]: "kc-current", sessions["newest"]: "kc-newest",
                     sessions["older"]: None, sessions["idle"]: "kc-idle",
                     sessions["expired"]: "kc-expired"}
    after = _revoked_at(admin_engine, every)
    assert all(after[i] is not None for i in ended)
    assert after[sessions["revoked"]] == before[sessions["revoked"]]       # kept as it was
    assert after[sessions["other"]] is None and after[sessions["far"]] is None
    with portal_engine.begin() as c:
        _as_patient(c, chart)
        assert c.execute(text(END)).all() == []                            # nothing new to end
        assert c.execute(text(LIST), {"cur": sessions["current"]}).all() == []
    # The core's cookie lookup no longer finds them.
    with admin_engine.connect() as c:
        assert c.execute(text(
            "SELECT count(*) FROM admin.portal_session WHERE id = ANY(:ids) "
            "AND revoked_at IS NULL"), {"ids": list(ended)}).scalar_one() == 0


def test_a_demo_phone_session_ends_with_no_keycloak_session_id(
        portal_engine: Engine, admin_engine: Engine, chart: dict[str, Any],
        sessions: dict[str, Any]) -> None:
    with portal_engine.begin() as c:
        _as_patient(c, chart, "other")
        assert [tuple(r) for r in c.execute(text(END))] == [(sessions["other"], None)]
    after = _revoked_at(admin_engine, [sessions["other"], sessions["current"]])
    assert after[sessions["other"]] is not None and after[sessions["current"]] is None


def test_without_a_session_patient_both_are_refused(
        portal_engine: Engine, admin_engine: Engine, chart: dict[str, Any],
        sessions: dict[str, Any]) -> None:
    with portal_engine.begin() as c:
        for sql in (LIST, END):
            params = {"cur": sessions["current"]} if sql == LIST else {}
            assert _refusal(c, sql, params) == "P0002"                     # nothing set
            c.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"),
                      {"t": str(chart["tenant"])})
            assert _refusal(c, sql, params) == "P0002"                     # a clinic only
            # Another clinic's patient named under this clinic: never hers to reach.
            c.execute(text("SELECT set_config('app.current_patient_id', :p, true)"),
                      {"p": str(sessions["far_patient"])})
            assert _refusal(c, sql, params) == "P0002"
            c.execute(text("SELECT set_config('app.current_tenant_id', '', true), "
                           "set_config('app.current_patient_id', '', true)"))
    live = [sessions["current"], sessions["far"]]
    assert set(_revoked_at(admin_engine, live).values()) == {None}         # nothing was ended


def test_only_shri_portal_runs_them_and_it_reaches_no_session_table(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT p.oid::regprocedure::text AS name, p.prosecdef, p.proconfig, p.proretset, "
            "pg_get_userbyid(p.proowner) AS owner, p.proacl::text AS acl FROM pg_proc p "
            "WHERE p.oid::regprocedure::text = ANY(:names)"), {"names": sorted(FUNCTIONS)}).all()
        assert {r.name for r in rows} == FUNCTIONS
        for r in rows:
            assert r.prosecdef and r.proretset and r.owner == "shri_migrator", r.name
            assert r.proconfig == ["search_path=pg_catalog, pg_temp"], r.name
            assert not any(e.startswith("=") for e in r.acl.strip("{}").split(",")), r.name
            for role in SERVICE_ROLES:
                assert c.execute(text("SELECT has_function_privilege(:r, :f, 'EXECUTE')"),
                                 {"r": role, "f": r.name}).scalar() == (role == "shri_portal"), (
                    role, r.name)
        for table in ("admin.portal_session", "admin.portal_account"):
            assert not c.execute(text(
                "SELECT has_table_privilege('shri_portal', :t, 'SELECT') OR "
                "has_table_privilege('shri_portal', :t, 'INSERT') OR "
                "has_table_privilege('shri_portal', :t, 'UPDATE') OR "
                "has_table_privilege('shri_portal', :t, 'DELETE')"), {"t": table}).scalar(), table
