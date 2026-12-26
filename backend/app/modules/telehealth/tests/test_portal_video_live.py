"""joinMyVideoVisit against a live database (D134, D84, D93; #635 W1): the real app, portal_db as
shri_portal with 0048's own-chart policies, core's patient development sign-in, and a
test-only video configuration. Synthetic data only; the secret is generated per run."""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.deps import DEV_PATIENT_CLINIC_HEADER, DEV_PATIENT_HEADER
from app.db.tests.conftest import TEST_DATABASE_URL, switch_to_role, sync_url
from app.main import create_app
from app.modules.scheduling.tests.portal_live import PortalChart
from app.modules.scheduling.tests.portal_live import portal_chart as portal_chart  # noqa: F401

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"
SECRET = secrets.token_hex(32)


def _app(**video: Any) -> Iterator[TestClient]:
    app = create_app(Settings(environment="test", auth_mode="dev_header",
                              patient_auth_mode="dev_header", database_url=TEST_DATABASE_URL,
                              portal_database_url=TEST_DATABASE_URL, **video))
    switch_to_role(app.state.db.engine.sync_engine, "shri_app")
    switch_to_role(app.state.portal_db.engine.sync_engine, "shri_portal")
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client
        assert client.portal is not None
        client.portal.call(app.state.db.dispose)
        client.portal.call(app.state.portal_db.dispose)


@pytest.fixture
def video_app() -> Iterator[TestClient]:
    yield from _app(video_domain="video.example.test", video_app_id="shri-health",
                    video_app_secret=SecretStr(SECRET))


@pytest.fixture
def plain_app() -> Iterator[TestClient]:
    yield from _app()


def _sql(sql: str, **params: Any) -> Any:
    """As the test database's owner, for setup and checks only."""
    admin = create_engine(sync_url(), poolclass=NullPool)
    try:
        with admin.begin() as c:
            result = c.execute(text(sql), params)
            return result.all() if result.returns_rows else None
    finally:
        admin.dispose()


def _visit(chart: PortalChart, status: str = "waiting") -> tuple[UUID, UUID]:
    """A video visit on one of patient A's appointments that has an encounter."""
    clinic = chart.practice.clinic
    appointment, encounter = _sql("""
        SELECT a.id, e.id FROM clinical.appointment a
        JOIN clinical.encounter e ON e.appointment_id = a.id
        WHERE a.subject_patient_id = :p
          AND NOT EXISTS (SELECT 1 FROM admin.video_visit v WHERE v.appointment_id = a.id)
        ORDER BY a.start LIMIT 1""", p=chart.a)[0]
    _sql("UPDATE admin.appointment_type SET is_telehealth = true WHERE id = "
         "(SELECT ext_appointment_type_id FROM clinical.appointment WHERE id = :a)", a=appointment)
    staff = _sql("SELECT id FROM admin.app_user WHERE tenant_id = :t LIMIT 1", t=clinic)[0][0]
    visit = uuid.uuid4()
    ended = status == "ended"
    _sql("""
        INSERT INTO admin.video_visit (id, tenant_id, appointment_id, encounter_id, patient_id,
            room_name, status, started_at, started_by_user_id, ended_at, ended_by_user_id)
        VALUES (:id, :t, :a, :e, :p, :room, :status, now() - interval '1 minute', :u,
                CASE WHEN :ended THEN now() END, CASE WHEN :ended THEN CAST(:u AS uuid) END)
    """, id=visit, t=clinic, a=appointment, e=encounter, p=chart.a, room=secrets.token_hex(16),
         status=status, u=staff, ended=ended)
    return visit, appointment


def _join(client: TestClient, chart: PortalChart, patient: UUID, appointment: UUID) -> Any:
    return client.post(f"{API}/portal/me/appointments/{appointment}/video-visit/join",
                       headers={DEV_PATIENT_HEADER: str(patient),
                                DEV_PATIENT_CLINIC_HEADER: str(chart.practice.clinic)})


def test_the_patient_joins_their_own_started_visit(
        video_app: TestClient, portal_chart: PortalChart) -> None:  # noqa: F811
    visit, appointment = _visit(portal_chart)
    joined = _join(video_app, portal_chart, portal_chart.a, appointment)
    assert joined.status_code == 200, joined.text
    assert joined.headers["Cache-Control"] == "no-store"
    answer = joined.json()
    assert answer["role"] == "participant"
    claims = jwt.decode(answer["token"], SECRET, algorithms=["HS256"], audience="jitsi")
    assert claims["room"] == answer["roomName"]
    assert claims["context"]["user"] == {"name": "Patient", "moderator": False}  # no name
    status, first, version = _sql("SELECT status, patient_joined_at, version FROM "
                                  "admin.video_visit WHERE id = :v", v=visit)[0]
    assert status == "in-progress" and first is not None
    again = _join(video_app, portal_chart, portal_chart.a, appointment)
    assert again.status_code == 200  # rejoining keeps the first join's time and version
    assert _sql("SELECT patient_joined_at, version FROM admin.video_visit WHERE id = :v",
                v=visit)[0] == (first, version)


def test_another_patient_never_learns_the_visit_exists(
        video_app: TestClient, portal_chart: PortalChart) -> None:  # noqa: F811
    _, appointment = _visit(portal_chart)
    refused = _join(video_app, portal_chart, portal_chart.b, appointment)
    assert refused.status_code == 404
    assert _join(video_app, portal_chart, portal_chart.a, uuid.uuid4()).status_code == 404
    _sql("UPDATE admin.appointment_type SET is_telehealth = false WHERE id = "
         "(SELECT ext_appointment_type_id FROM clinical.appointment WHERE id = :a)", a=appointment)
    office = _join(video_app, portal_chart, portal_chart.a, appointment)
    assert office.status_code == 404  # not a telehealth appointment: nothing to join


def test_no_session_no_visit_an_ended_visit_and_no_configuration_are_refused(
        video_app: TestClient, plain_app: TestClient, portal_chart: PortalChart) -> None:  # noqa: F811
    _, appointment = _visit(portal_chart, status="ended")
    assert _join(video_app, portal_chart, portal_chart.a, appointment).status_code == 409
    no_session = video_app.post(f"{API}/portal/me/appointments/{appointment}/video-visit/join")
    assert no_session.status_code == 401
    assert video_app.post(f"{API}/portal/me/appointments/not-a-uuid/video-visit/join", headers={
        DEV_PATIENT_HEADER: str(portal_chart.a),
        DEV_PATIENT_CLINIC_HEADER: str(portal_chart.practice.clinic)}).status_code == 422
    _, waiting = _visit(portal_chart)
    assert _join(plain_app, portal_chart, portal_chart.a, waiting).status_code == 503
