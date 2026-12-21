"""Migration 0048: video visits (D134, #635 W1). The API writes them as shri_app; the portal
reads the session patient's own and records the patient's first join as shri_portal (SET ROLE
from the superuser URL, as test_portal_access does). Synthetic data only."""
from __future__ import annotations

import datetime as dt
import secrets
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.db.models import MAPPERS
from app.db.tests import builders as b
from app.db.tests.conftest import (
    SKIP_WITHOUT_DATABASE,
    make_tenant,
    open_session,
    switch_to_role,
    sync_url,
)
from app.db.tests.test_db_rules import fails

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

M = MAPPERS
DENIED = "42501"
NOW = dt.datetime.now(dt.UTC).replace(microsecond=0)


@pytest.fixture(scope="module")
def portal_engine() -> Iterator[Engine]:
    engine = create_engine(sync_url(), poolclass=NullPool)
    switch_to_role(engine, "shri_portal")
    yield engine
    engine.dispose()


def _appointment(s: Session, pt: Any, ctx: dict[str, Any]) -> Any:
    a = M["appointment"](status="booked", subject_patient_id=pt.id, start=NOW,
                         end=NOW + dt.timedelta(minutes=20), ext_facility_id=ctx["facility"].id)
    s.add(a)
    s.flush()
    return a


@pytest.fixture
def clinic(app_engine: Engine, admin_engine: Engine) -> Iterator[dict[str, Any]]:
    """Two patients of one practice, each with a telehealth appointment and its visit."""
    tenant = make_tenant(admin_engine)
    s = open_session(app_engine, tenant)
    ctx = b.practice(s)
    out: dict[str, Any] = {"tenant": tenant, "ctx": ctx, "s": s}
    for who, family in (("me", "Okafor"), ("other", "Delgado")):
        pt = b.patient(s, family, "Ada")
        out[who] = {"pt": pt, "appt": _appointment(s, pt, ctx), "enc": b.encounter(s, pt, ctx)}
    s.commit()
    yield out
    conn = s.bind
    s.close()
    conn.close()  # type: ignore[union-attr]


def _start(c: dict[str, Any], who: str = "me", **kw: Any) -> Any:
    s, mine = c["s"], c[who]
    values = {"room_name": secrets.token_hex(16), **kw}
    visit = M["video_visit"](appointment_id=mine["appt"].id, encounter_id=mine["enc"].id,
                             patient_id=mine["pt"].id, started_at=NOW,
                             started_by_user_id=c["ctx"]["user"].id, **values)
    s.add(visit)
    s.flush()
    return visit


def _set(s: Session, visit: Any, sql: str, **params: Any) -> None:
    s.execute(text(f"UPDATE admin.video_visit SET {sql} WHERE id = :v"),  # noqa: S608
              {"v": visit.id, **params})
    s.flush()


def _as_patient(conn: Connection, c: dict[str, Any], who: str = "me") -> Connection:
    conn.execute(text("SELECT set_config('app.current_tenant_id', :t, true), "
                      "set_config('app.current_patient_id', :p, true)"),
                 {"t": str(c["tenant"]), "p": str(c[who]["pt"].id)})
    return conn


def _refused(conn: Connection, sql: str, params: dict[str, Any] | None = None) -> str:
    savepoint = conn.begin_nested()
    with pytest.raises(DBAPIError) as err:
        conn.execute(text(sql), params or {})
    savepoint.rollback()
    return str(getattr(err.value.orig, "sqlstate", ""))


# ====================================================================== the API's writes
def test_a_visit_waits_then_runs_then_ends_and_never_changes_again(
        clinic: dict[str, Any]) -> None:
    s, visit = clinic["s"], _start(clinic)
    s.refresh(visit)
    assert (visit.status, visit.version) == ("waiting", 1)
    _set(s, visit, "status = 'in-progress', patient_joined_at = :t",
         t=NOW + dt.timedelta(minutes=1))
    _set(s, visit, "status = 'ended', ended_at = :t, ended_by_user_id = :u",
         t=NOW + dt.timedelta(minutes=15), u=clinic["ctx"]["user"].id)
    s.refresh(visit)
    assert (visit.status, visit.version) == ("ended", 3)
    with fails(s, "P0001", "video_visit_final"):
        _set(s, visit, "ended_by_user_id = NULL")


def test_a_visit_nobody_joined_can_end_but_never_goes_back(clinic: dict[str, Any]) -> None:
    s, visit = clinic["s"], _start(clinic)
    _set(s, visit, "status = 'in-progress', patient_joined_at = :t",
         t=NOW + dt.timedelta(minutes=1))
    with fails(s, "P0001", "video_visit_forward_only"):
        _set(s, visit, "status = 'waiting'")
    with fails(s, "P0001", "video_visit_joined_once"):
        _set(s, visit, "patient_joined_at = :t", t=NOW + dt.timedelta(minutes=2))
    other = _start(clinic, "other")
    _set(s, other, "status = 'ended', ended_at = :t", t=NOW + dt.timedelta(minutes=30))
    s.refresh(other)
    assert (other.status, other.patient_joined_at, other.ended_by_user_id) == (
        "ended", None, None)


def test_the_room_is_random_and_its_own(clinic: dict[str, Any]) -> None:
    s = clinic["s"]
    for name in ("okafor-ada", "A" * 32, "0" * 31):
        with fails(s, "23514", "ck_video_visit_room_name_random"):
            _start(clinic, room_name=name)
    visit = _start(clinic)
    with fails(s, "23505", "uq_video_visit_appointment_id"):       # one per appointment
        _start(clinic)
    with fails(s, "23505", "uq_video_visit_room_name"):
        _start(clinic, "other", room_name=visit.room_name)
    with fails(s, DENIED):              # not in shri_app's UPDATE columns (shri_fixed_columns
        _set(s, visit, "room_name = :r", r=secrets.token_hex(16))   # backs it for the owner)
    with fails(s, "23514", "ck_video_visit_in_progress_has_joined"):
        _set(s, visit, "status = 'in-progress'")


def test_the_visit_belongs_to_the_appointments_patient(clinic: dict[str, Any]) -> None:
    s, me, other = clinic["s"], clinic["me"], clinic["other"]
    with fails(s, "23503"):                                        # another patient's visit
        s.add(M["video_visit"](appointment_id=me["appt"].id, encounter_id=other["enc"].id,
                               patient_id=me["pt"].id, room_name=secrets.token_hex(16),
                               started_at=NOW, started_by_user_id=clinic["ctx"]["user"].id))
        s.flush()


def test_privileges(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        def has(role: str, privilege: str) -> bool:
            return bool(c.execute(text("SELECT has_table_privilege(:r, 'admin.video_visit', "
                                       ":p)"), {"r": role, "p": privilege}).scalar())
        assert [has("shri_app", p) for p in ("SELECT", "INSERT", "DELETE")] == [
            True, True, False]
        assert [has("shri_portal", p) for p in ("INSERT", "DELETE")] == [False, False]
        for role in ("shri_fhir_reader", "shri_integration", "shri_reporting"):
            assert not any(has(role, p) for p in ("SELECT", "INSERT", "UPDATE", "DELETE"))
        assert not c.execute(text("SELECT has_column_privilege('shri_portal', "
                                  "'admin.video_visit', 'started_by_user_id', 'SELECT')")
                             ).scalar()


# ====================================================================== the portal (D93)
def test_the_portal_sees_and_joins_only_its_own_visit(clinic: dict[str, Any],
                                                      portal_engine: Engine) -> None:
    mine, theirs = _start(clinic), _start(clinic, "other")
    clinic["s"].commit()
    with portal_engine.begin() as conn:
        _as_patient(conn, clinic)
        seen = {r[0] for r in conn.execute(text("SELECT id FROM admin.video_visit"))}
        assert seen == {mine.id}
        assert _refused(conn, "SELECT started_by_user_id FROM admin.video_visit") == DENIED
        joined = conn.execute(text(
            "UPDATE admin.video_visit SET status = 'in-progress', patient_joined_at = :t "
            "WHERE id = ANY(:v)"), {"t": NOW + dt.timedelta(minutes=1),
                                    "v": [mine.id, theirs.id]}).rowcount
        assert joined == 1                                          # theirs is invisible
        assert _refused(conn, "UPDATE admin.video_visit SET status = 'ended', ended_at = :t "
                        "WHERE id = :v", {"t": NOW + dt.timedelta(minutes=9), "v": mine.id}
                        ) == DENIED                                 # only the clinic ends it
        assert _refused(conn, "UPDATE admin.video_visit SET room_name = :r WHERE id = :v",
                        {"r": secrets.token_hex(16), "v": mine.id}) == DENIED
        assert _refused(conn, "DELETE FROM admin.video_visit WHERE id = :v",
                        {"v": mine.id}) == DENIED
    with portal_engine.begin() as conn:                             # no session patient
        conn.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"),
                     {"t": str(clinic["tenant"])})
        assert conn.execute(text("SELECT count(*) FROM admin.video_visit")).scalar() == 0
