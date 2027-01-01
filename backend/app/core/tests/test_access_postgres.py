"""Restricted charts, per-patient facility access (D138) and the facility filter against the
real schema, as shri_app.

Needs TEST_DATABASE_URL, migrated to head (app/db/tests/conftest.py). Skipped otherwise.
The routes are stand-ins with real contract operationIds, so they get those operations'
permission and audit rules.
"""

import datetime as dt
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import APIRouter, Depends, Request
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.access import ensure_chart_access, facility_scope
from app.core.audit import audit_patients
from app.core.config import Settings
from app.core.deps import CurrentUser, current_user, require, tenant_db
from app.core.routing import API_PREFIX
from app.core.tests.stand_ins import include_first
from app.db.models import systems
from app.db.tests import builders as b
from app.db.tests.conftest import (  # noqa: F401  (fixtures)
    SKIP_WITHOUT_DATABASE,
    TEST_DATABASE_URL,
    admin_engine,
    app_engine,
    db,
    make_tenant,
    open_session,
    switch_to_role,
    tenant,
)
from app.main import create_app

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

DB = Depends(tenant_db)
FACILITY = UUID("fa000000-0000-4000-8000-0000000000f1")
OTHER_FACILITY = UUID("fa000000-0000-4000-8000-0000000000f2")


def _router() -> APIRouter:
    router = APIRouter()

    @router.get("/patients/{patientId}", operation_id="getPatient")
    async def get_patient(patientId: UUID,  # noqa: N803 (contract name)
                          user: CurrentUser = Depends(require("patients:read")),
                          session: AsyncSession = DB) -> dict[str, Any]:
        await session.execute(text("UPDATE clinical.patient SET active = false WHERE id = :p"),
                              {"p": patientId})  # must never be saved by a refusal
        access = await ensure_chart_access(session, user, patientId)
        return {"access": access.value}

    @router.get("/patients/{patientId}/allergies", operation_id="listAllergies")
    async def locked_first(patientId: UUID,  # noqa: N803
                           user: CurrentUser = Depends(require("allergies:read")),
                           session: AsyncSession = DB) -> dict[str, Any]:
        # The wrong order: the patient row is locked before the chart check.
        await session.execute(text("SELECT id FROM clinical.patient WHERE id = :p FOR UPDATE"),
                              {"p": patientId})
        access = await ensure_chart_access(session, user, patientId)
        return {"access": access.value}

    @router.get("/appointments", operation_id="listAppointments")
    async def list_appointments(request: Request, facilityId: UUID | None = None,  # noqa: N803
                                user: CurrentUser = Depends(require("appointments:read")),
                                session: AsyncSession = DB) -> dict[str, Any]:
        await session.execute(text("SELECT 1"))
        audit_patients(request, [])
        return {"facilities": sorted(str(f) for f in facility_scope(user, facilityId))}

    return router


@pytest.fixture
def chart(db: Session, tenant: UUID) -> dict[str, Any]:  # noqa: F811
    staff = b.practitioner(db, "Rivera", "Elena")
    colleague = b.practitioner(db, "Okafor", "Ade")
    patient = b.patient(db)
    other_patient = b.patient(db, "Lindgren118", "Kaia401")
    db.commit()
    return {"tenant": tenant, "user_id": staff["user"].id,
            "practitioner_id": staff["practitioner"].id, "patient": patient.id,
            "colleague_user_id": colleague["user"].id,
            "colleague_practitioner_id": colleague["practitioner"].id,
            "other_patient": other_patient.id}


@pytest.fixture
def signed_in(chart: dict[str, Any]) -> dict[str, CurrentUser]:
    return {"user": CurrentUser(id=chart["user_id"], organization_id=chart["tenant"],
                                roles=frozenset({"FD", "MD"}), facility_ids=frozenset({FACILITY}),
                                display_name="Elena Rivera")}


def _client(signed_in: dict[str, CurrentUser], **settings: Any) -> Iterator[TestClient]:
    app = create_app(Settings(environment="test", auth_mode="dev_header",
                              database_url=TEST_DATABASE_URL, **settings))
    switch_to_role(app.state.db.engine.sync_engine, "shri_app")
    include_first(app, _router(), prefix=API_PREFIX)  # ahead of the real module routes
    app.dependency_overrides[current_user] = lambda: signed_in["user"]
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
        assert c.portal is not None
        c.portal.call(app.state.db.dispose)


@pytest.fixture
def client(signed_in: dict[str, CurrentUser]) -> Iterator[TestClient]:
    """CHART_ACCESS_BY_FACILITY off, the default."""
    yield from _client(signed_in)


@pytest.fixture
def on_client(signed_in: dict[str, CurrentUser]) -> Iterator[TestClient]:
    """CHART_ACCESS_BY_FACILITY on (D138 (1))."""
    yield from _client(signed_in, chart_access_by_facility=True)


def _restrict(admin: Engine, patient_id: UUID, label: str = "R") -> None:
    with admin.begin() as c:
        c.execute(text("UPDATE clinical.patient SET meta_security = ARRAY[:l]::varchar[] "
                       "WHERE id = :p"), {"p": patient_id, "l": label})


def _grant(admin: Engine, chart: dict[str, Any], *, expired: bool = False, future: bool = False,
           user: UUID | None = None, patient: UUID | None = None) -> None:
    """A break-glass grant, written as the grant endpoint will (columns differ before and after
    migration 0005, D53): by default for the signed-in user on the chart's patient."""
    now = dt.datetime.now(dt.UTC)
    start = (now - dt.timedelta(hours=5) if expired else
             now + dt.timedelta(hours=1) if future else now - dt.timedelta(minutes=1))
    with admin.begin() as c:
        has_code = c.execute(text(
            "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'audit' "
            "AND table_name = 'break_glass_access' AND column_name = 'reason_code')")).scalar_one()
        reason = ("reason_code, reason_text", "'emergency-care', NULL") if has_code else (
            "reason", "'emergency care, patient unconscious'")
        c.execute(text(
            f"INSERT INTO audit.break_glass_access (id, tenant_id, patient_id, user_id, "  # noqa: S608
            f"{reason[0]}, granted_at, expires_at) VALUES (:i, :t, :p, :u, {reason[1]}, :g, :e)"),
            {"i": uuid4(), "t": chart["tenant"], "p": patient or chart["patient"],
             "u": user or chart["user_id"], "g": start, "e": start + dt.timedelta(hours=4)})


def _db_today(admin: Engine) -> dt.date:
    """The database's date, which the care-team check compares with (the host's may differ)."""
    with admin.connect() as c:
        today: dt.date = c.execute(text("SELECT current_date")).scalar_one()
    return today


def _care_team(admin: Engine, chart: dict[str, Any], **member: Any) -> None:
    today = _db_today(admin)
    with admin.begin() as c:
        c.execute(text(
            "INSERT INTO admin.care_team_member (id, tenant_id, patient_id, practitioner_id, "
            "user_id, role_code, period_start, period_end) "
            "VALUES (:i, :t, :p, :pr, :u, 'PCP', :start, :end)"),
            {"i": uuid4(), "t": chart["tenant"], "p": member.get("patient", chart["patient"]),
             "pr": member.get("practitioner_id"), "u": member.get("user_id"),
             "start": member.get("start", today - dt.timedelta(days=30)),
             "end": member.get("end")})


def _audit(admin: Engine, tenant_id: UUID) -> list[Any]:
    with admin.connect() as c:
        return list(c.execute(text(
            "SELECT action, outcome, patient_id, purpose_of_use, reason FROM audit.audit_event "
            "WHERE tenant_id = :t ORDER BY id"), {"t": tenant_id}))


def _active(admin: Engine, patient_id: UUID) -> bool:
    with admin.connect() as c:
        return bool(c.execute(text("SELECT active FROM clinical.patient WHERE id = :p"),
                              {"p": patient_id}).scalar_one())


def test_an_open_chart_is_read_and_audited(client: TestClient, chart: dict[str, Any],
                                           admin_engine: Engine) -> None:  # noqa: F811
    r = client.get(f"{API_PREFIX}/patients/{chart['patient']}")
    assert (r.status_code, r.json()) == (200, {"access": "open"})
    (row,) = _audit(admin_engine, chart["tenant"])
    assert (row.action, row.purpose_of_use) == ("read", None)


def test_a_restricted_chart_needs_break_glass_and_the_refusal_is_kept(
        client: TestClient, chart: dict[str, Any], admin_engine: Engine) -> None:  # noqa: F811
    _restrict(admin_engine, chart["patient"])
    r = client.get(f"{API_PREFIX}/patients/{chart['patient']}")
    assert r.status_code == 403 and r.json()["code"] == "break-glass-required"
    (row,) = _audit(admin_engine, chart["tenant"])
    assert (row.action, row.outcome, row.patient_id) == ("access-denied", "denied",
                                                         chart["patient"])
    assert row.reason == "break-glass-required: restricted chart"
    assert _active(admin_engine, chart["patient"])  # the endpoint's own change was not saved


def test_a_current_grant_opens_it_and_marks_emergency_access(
        client: TestClient, chart: dict[str, Any], admin_engine: Engine) -> None:  # noqa: F811
    _restrict(admin_engine, chart["patient"])
    _grant(admin_engine, chart)
    r = client.get(f"{API_PREFIX}/patients/{chart['patient']}")
    assert (r.status_code, r.json()) == (200, {"access": "break-glass"})
    (row,) = _audit(admin_engine, chart["tenant"])
    assert (row.action, row.patient_id, row.purpose_of_use) == ("read", chart["patient"], "ETREAT")


def test_an_expired_grant_does_not(client: TestClient, chart: dict[str, Any],
                                   admin_engine: Engine) -> None:  # noqa: F811
    _restrict(admin_engine, chart["patient"])
    _grant(admin_engine, chart, expired=True)
    assert client.get(f"{API_PREFIX}/patients/{chart['patient']}").status_code == 403


@pytest.mark.parametrize("by", ["user", "practitioner"])
def test_the_care_team_opens_it_without_break_glass(
        client: TestClient, chart: dict[str, Any], admin_engine: Engine, by: str) -> None:  # noqa: F811
    _restrict(admin_engine, chart["patient"])
    _care_team(admin_engine, chart, **{f"{by}_id": chart[f"{by}_id"]})
    r = client.get(f"{API_PREFIX}/patients/{chart['patient']}")
    assert (r.status_code, r.json()) == (200, {"access": "care-team"})


def test_a_past_care_team_member_needs_break_glass(
        client: TestClient, chart: dict[str, Any], admin_engine: Engine) -> None:  # noqa: F811
    _restrict(admin_engine, chart["patient"])
    today = _db_today(admin_engine)
    _care_team(admin_engine, chart, user_id=chart["user_id"],
               start=today - dt.timedelta(days=60), end=today - dt.timedelta(days=1))
    assert client.get(f"{API_PREFIX}/patients/{chart['patient']}").status_code == 403


def test_an_unknown_patient_is_not_found_and_not_audited_as_a_chart(
        client: TestClient, chart: dict[str, Any], admin_engine: Engine) -> None:  # noqa: F811
    assert client.get(f"{API_PREFIX}/patients/{uuid4()}").status_code == 404
    assert _audit(admin_engine, chart["tenant"]) == []


def test_a_facility_filter_the_user_is_not_assigned_to_is_not_found(
        client: TestClient) -> None:
    ok = client.get(f"{API_PREFIX}/appointments", params={"facilityId": str(FACILITY)})
    assert (ok.status_code, ok.json()) == (200, {"facilities": [str(FACILITY)]})
    assert client.get(f"{API_PREFIX}/appointments").json() == {"facilities": [str(FACILITY)]}
    other = client.get(f"{API_PREFIX}/appointments", params={"facilityId": str(OTHER_FACILITY)})
    assert other.status_code == 404


def test_a_missing_permission_is_reported_before_the_facility(
        client: TestClient, chart: dict[str, Any], signed_in: dict[str, CurrentUser]) -> None:
    signed_in["user"] = CurrentUser(id=chart["user_id"], organization_id=chart["tenant"],
                                    roles=frozenset({"DSP"}), facility_ids=frozenset({FACILITY}))
    r = client.get(f"{API_PREFIX}/appointments", params={"facilityId": str(OTHER_FACILITY)})
    assert r.status_code == 403 and r.json()["code"] == "permission-denied"


# Whose grant, and which patient (SECURITY_MODEL §5.2 rule 3: "for that user and that patient
# only"). Each must still be refused, so the check can't lose user_id or patient_id unnoticed.
@pytest.mark.parametrize("case", ["grant-other-user", "grant-other-patient", "grant-in-future",
                                  "team-other-patient", "team-other-user",
                                  "team-other-practitioner", "team-starts-tomorrow"])
def test_access_belongs_to_this_user_and_this_patient_only(
        client: TestClient, chart: dict[str, Any], admin_engine: Engine,  # noqa: F811
        case: str) -> None:
    _restrict(admin_engine, chart["patient"])
    if case == "grant-other-user":
        _grant(admin_engine, chart, user=chart["colleague_user_id"])
    elif case == "grant-other-patient":
        _grant(admin_engine, chart, patient=chart["other_patient"])
    elif case == "grant-in-future":
        _grant(admin_engine, chart, future=True)
    elif case == "team-other-patient":
        _care_team(admin_engine, chart, user_id=chart["user_id"], patient=chart["other_patient"])
    elif case == "team-other-user":
        _care_team(admin_engine, chart, user_id=chart["colleague_user_id"])
    elif case == "team-other-practitioner":
        _care_team(admin_engine, chart, practitioner_id=chart["colleague_practitioner_id"])
    elif case == "team-starts-tomorrow":
        _care_team(admin_engine, chart, user_id=chart["user_id"],
                   start=_db_today(admin_engine) + dt.timedelta(days=1))
    r = client.get(f"{API_PREFIX}/patients/{chart['patient']}")
    assert r.status_code == 403 and r.json()["code"] == "break-glass-required", case


def test_a_very_restricted_chart_is_refused_too(
        client: TestClient, chart: dict[str, Any], admin_engine: Engine) -> None:  # noqa: F811
    _restrict(admin_engine, chart["patient"], "V")
    r = client.get(f"{API_PREFIX}/patients/{chart['patient']}")
    assert r.status_code == 403 and r.json()["code"] == "break-glass-required"


def test_another_clinics_patient_is_not_found(
        client: TestClient, chart: dict[str, Any], admin_engine: Engine,  # noqa: F811
        app_engine: Engine) -> None:  # noqa: F811
    other = open_session(app_engine, make_tenant(admin_engine))
    try:
        theirs = b.patient(other)
        other.commit()
        _restrict(admin_engine, theirs.id)  # restricted there, still only 404 here
        r = client.get(f"{API_PREFIX}/patients/{theirs.id}")
    finally:
        other.close()
    assert r.status_code == 404
    assert _audit(admin_engine, chart["tenant"]) == []


def test_a_lock_taken_before_the_check_fails_closed_instead_of_hanging(
        client: TestClient, chart: dict[str, Any], admin_engine: Engine) -> None:  # noqa: F811
    _restrict(admin_engine, chart["patient"])
    started = dt.datetime.now(dt.UTC)
    r = client.get(f"{API_PREFIX}/patients/{chart['patient']}/allergies")
    waited = (dt.datetime.now(dt.UTC) - started).total_seconds()
    assert r.status_code == 500 and r.json()["code"] == "internal-error"
    assert waited < 10, waited  # the refusal row gave up after its lock timeout


# ============================================================ D138: chart access per patient
@pytest.fixture
def sites(db: Session) -> dict[str, UUID]:  # noqa: F811
    """Two facilities of the clinic, A and B."""
    out = {}
    for code in ("A", "B"):
        site = b.M["location"](name=f"Site {code}", physical_type_code="si",
                               physical_type_system=systems.LOCATION_PHYSICAL_TYPE)
        db.add(site)
        db.flush()
        fac = b.M["facility"](location_id=site.id, code=f"SITE{code}", name=f"Site {code}",
                              timezone="America/New_York")
        db.add(fac)
        db.flush()
        out[code] = fac.id
    db.commit()
    return out


def _at(signed_in: dict[str, CurrentUser], chart: dict[str, Any], *facilities: UUID) -> None:
    signed_in["user"] = CurrentUser(id=chart["user_id"], organization_id=chart["tenant"],
                                    roles=frozenset({"FD", "MD"}),
                                    facility_ids=frozenset(facilities), display_name="Elena Rivera")


def _appointment(admin: Engine, chart: dict[str, Any], facility: UUID | None,
                 status: str = "booked", patient: UUID | None = None) -> None:
    start = dt.datetime.now(dt.UTC).replace(microsecond=0) + dt.timedelta(days=2)
    with admin.begin() as c:
        c.execute(text(
            "INSERT INTO clinical.appointment (id, tenant_id, status, subject_patient_id, start, "
            "\"end\", ext_facility_id, meta_security, extension) "
            "VALUES (:a, :t, :s, :p, :start, :end, :f, '{}', '[]')"),
            {"a": uuid4(), "t": chart["tenant"], "s": status, "p": patient or chart["patient"],
             "start": start, "end": start + dt.timedelta(minutes=20), "f": facility})


def _visit(db: Session, chart: dict[str, Any], facility: UUID,  # noqa: F811
           status: str = "finished") -> None:
    db.add(b.M["encounter"](status=status, class_="AMB", subject_patient_id=chart["patient"],
                            period_start=b.NOW, period_end=b.NOW + dt.timedelta(minutes=20),
                            ext_facility_id=facility))
    db.commit()


def test_d138_a_patient_seen_only_at_another_facility_needs_break_glass(
        on_client: TestClient, chart: dict[str, Any], sites: dict[str, UUID],
        signed_in: dict[str, CurrentUser], admin_engine: Engine) -> None:  # noqa: F811
    _at(signed_in, chart, sites["A"])
    _appointment(admin_engine, chart, sites["B"])
    r = on_client.get(f"{API_PREFIX}/patients/{chart['patient']}")
    assert r.status_code == 403 and r.json()["code"] == "break-glass-required"
    (row,) = _audit(admin_engine, chart["tenant"])
    assert (row.action, row.outcome, row.patient_id, row.reason) == (
        "access-denied", "denied", chart["patient"],
        "break-glass-required: not at the user's facilities")
    assert _active(admin_engine, chart["patient"])  # the endpoint's own change was not saved


def test_d138_break_glass_opens_it_and_both_the_grant_and_the_access_are_audited(
        on_client: TestClient, chart: dict[str, Any], sites: dict[str, UUID],
        signed_in: dict[str, CurrentUser], admin_engine: Engine) -> None:  # noqa: F811
    _at(signed_in, chart, sites["A"])
    _appointment(admin_engine, chart, sites["B"])
    granted = on_client.post(f"{API_PREFIX}/patients/{chart['patient']}/break-glass",
                          json={"reasonCode": "continuity-of-care"})
    assert granted.status_code in (200, 201), granted.text
    r = on_client.get(f"{API_PREFIX}/patients/{chart['patient']}")
    assert (r.status_code, r.json()) == (200, {"access": "break-glass"})
    grant, read = _audit(admin_engine, chart["tenant"])
    assert (grant.action, grant.patient_id) == ("break-glass", chart["patient"])
    assert (read.action, read.patient_id, read.purpose_of_use) == (
        "read", chart["patient"], "ETREAT")


@pytest.mark.parametrize("placed_by", ["appointment", "visit"])
def test_d138_an_appointment_or_a_visit_at_the_users_facility_opens_it(
        on_client: TestClient, chart: dict[str, Any], sites: dict[str, UUID], db: Session,  # noqa: F811
        signed_in: dict[str, CurrentUser], admin_engine: Engine, placed_by: str) -> None:  # noqa: F811
    _at(signed_in, chart, sites["A"])
    _appointment(admin_engine, chart, sites["B"])
    if placed_by == "appointment":  # booking at A makes the patient at A
        _appointment(admin_engine, chart, sites["A"])
    else:
        _visit(db, chart, sites["A"])
    r = on_client.get(f"{API_PREFIX}/patients/{chart['patient']}")
    assert (r.status_code, r.json()) == (200, {"access": "open"})


def test_d138_a_user_at_both_facilities_opens_a_shared_patient(
        on_client: TestClient, chart: dict[str, Any], sites: dict[str, UUID],
        signed_in: dict[str, CurrentUser], admin_engine: Engine) -> None:  # noqa: F811
    _at(signed_in, chart, sites["A"], sites["B"])
    _appointment(admin_engine, chart, sites["B"])
    assert on_client.get(f"{API_PREFIX}/patients/{chart['patient']}").json() == {"access": "open"}


def test_d138_entered_in_error_and_facility_less_bookings_place_no_one(
        on_client: TestClient, chart: dict[str, Any], sites: dict[str, UUID],
        signed_in: dict[str, CurrentUser], admin_engine: Engine) -> None:  # noqa: F811
    _at(signed_in, chart, sites["A"])
    _appointment(admin_engine, chart, sites["B"])
    _appointment(admin_engine, chart, sites["A"], status="entered-in-error")
    _appointment(admin_engine, chart, None)
    assert on_client.get(f"{API_PREFIX}/patients/{chart['patient']}").status_code == 403


def test_d138_stand_in_a_patient_with_no_appointment_or_visit_opens_at_every_facility(
        on_client: TestClient, chart: dict[str, Any], sites: dict[str, UUID],
        signed_in: dict[str, CurrentUser]) -> None:
    """Until the home facility is stored (#704): then only at the registering facility."""
    for site in ("A", "B"):
        _at(signed_in, chart, sites[site])
        assert on_client.get(f"{API_PREFIX}/patients/{chart['patient']}").json() == {
            "access": "open"}


def test_d138_a_user_with_no_facility_opens_no_placed_patient(
        on_client: TestClient, chart: dict[str, Any], sites: dict[str, UUID],
        signed_in: dict[str, CurrentUser], admin_engine: Engine) -> None:  # noqa: F811
    _at(signed_in, chart)
    _appointment(admin_engine, chart, sites["A"])
    assert on_client.get(f"{API_PREFIX}/patients/{chart['patient']}").status_code == 403


def test_d138_the_care_team_of_a_restricted_chart_still_needs_the_patient_at_its_facility(
        on_client: TestClient, chart: dict[str, Any], sites: dict[str, UUID],
        signed_in: dict[str, CurrentUser], admin_engine: Engine) -> None:  # noqa: F811
    _at(signed_in, chart, sites["A"])
    _restrict(admin_engine, chart["patient"])
    _care_team(admin_engine, chart, user_id=chart["user_id"])
    _appointment(admin_engine, chart, sites["B"])
    r = on_client.get(f"{API_PREFIX}/patients/{chart['patient']}")
    assert r.status_code == 403
    assert _audit(admin_engine, chart["tenant"])[-1].reason == (
        "break-glass-required: not at the user's facilities")
    _appointment(admin_engine, chart, sites["A"])
    assert on_client.get(f"{API_PREFIX}/patients/{chart['patient']}").json() == {
        "access": "care-team"}


def test_d138_a_restricted_chart_at_the_users_facility_still_needs_break_glass(
        on_client: TestClient, chart: dict[str, Any], sites: dict[str, UUID],
        signed_in: dict[str, CurrentUser], admin_engine: Engine) -> None:  # noqa: F811
    _at(signed_in, chart, sites["A"])
    _restrict(admin_engine, chart["patient"])
    _appointment(admin_engine, chart, sites["A"])
    r = on_client.get(f"{API_PREFIX}/patients/{chart['patient']}")
    assert r.status_code == 403
    assert _audit(admin_engine, chart["tenant"])[-1].reason == (
        "break-glass-required: restricted chart")


def test_d138_off_by_default_a_patient_seen_elsewhere_still_opens(
        client: TestClient, chart: dict[str, Any], sites: dict[str, UUID],
        signed_in: dict[str, CurrentUser], admin_engine: Engine) -> None:  # noqa: F811
    """Until the front desk can book at any facility (Vimal's change), nothing is blocked."""
    _at(signed_in, chart, sites["A"])
    _appointment(admin_engine, chart, sites["B"])
    assert client.get(f"{API_PREFIX}/patients/{chart['patient']}").json() == {"access": "open"}
    assert Settings().chart_access_by_facility is False
