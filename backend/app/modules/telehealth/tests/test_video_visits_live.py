"""Video visits against a live database (D134; #635 W1): the real app as shri_app, scheduling's
practice and users, and a test-only video configuration. Synthetic data only; every secret here
is generated per test run."""

from __future__ import annotations

import datetime as dt
import secrets
from collections.abc import Iterator
from typing import Any

import jwt
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.deps import CurrentUser
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.scheduling.tests.conftest import Practice, make_client
from app.modules.scheduling.tests.conftest import practice as practice  # noqa: F401
from app.modules.scheduling.tests.conftest import users as users  # noqa: F401
from app.modules.scheduling.tests.test_check_in_live import _sql, _today_appointment

from .. import api

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"
SECRET = secrets.token_hex(32)
VIDEO = Settings(environment="test", auth_mode="dev_header", database_url=TEST_DATABASE_URL,
                 video_domain="video.example.test", video_app_id="shri-health",
                 video_app_secret=SecretStr(SECRET))


@pytest.fixture
def client(users: dict[str, CurrentUser]) -> Iterator[Any]:  # noqa: F811
    yield from make_client(users, pending=False, overrides={api.settings: lambda: VIDEO})


@pytest.fixture
def unconfigured(users: dict[str, CurrentUser]) -> Iterator[Any]:  # noqa: F811
    yield from make_client(users, pending=False)


def _telehealth(client: Any, practice: Practice, *, consent: bool = True,  # noqa: F811
                patient: str = "kaia") -> str:
    appointment = _today_appointment(practice, patient)
    _sql(practice, "UPDATE admin.appointment_type SET is_telehealth = true WHERE id = "
         "(SELECT ext_appointment_type_id FROM clinical.appointment WHERE id = :a)", a=appointment)
    if consent:
        given = client("fd").post(f"{API}/patients/{practice.patients[patient]}/consents", json={
            "kind": "telehealth", "decision": "permit", "signatureMethod": "verbal",
            "signedAt": dt.datetime.now(dt.UTC).isoformat(), "policyVersion": "2026-10"})
        assert given.status_code == 201, given.text
    return appointment


def _start(client: Any, appointment: str, user: str = "md") -> Any:
    return client(user).post(f"{API}/appointments/{appointment}/video-visit")


def _visits(practice: Practice, appointment: str) -> int:  # noqa: F811
    return int(_sql(practice, "SELECT count(*) FROM clinical.video_visit "
                    "WHERE appointment_id = :a", a=appointment)[0][0])


def test_the_clinician_starts_joins_and_ends_a_video_visit(
        client: Any, practice: Practice) -> None:  # noqa: F811
    appointment = _telehealth(client, practice)
    started = _start(client, appointment)
    assert started.status_code == 200, started.text
    visit = started.json()
    assert visit["status"] == "waiting" and visit["startedBy"]["displayName"]
    assert "roomName" not in visit and started.headers["Cache-Control"] == "no-store"
    shown = client("fd").get(f"{API}/appointments/{appointment}").json()
    assert (shown["status"], shown["encounterId"]) == ("checked-in", visit["encounterId"])
    assert _sql(practice, "SELECT class FROM clinical.encounter WHERE id = :e",
                e=visit["encounterId"])[0][0] == "VR"
    again = _start(client, appointment)  # already started: the same visit, unchanged
    assert again.status_code == 200 and again.json()["id"] == visit["id"]
    assert _visits(practice, appointment) == 1

    read = client("rn").get(f"{API}/appointments/{appointment}/video-visit")
    assert read.status_code == 200 and read.json()["id"] == visit["id"]
    moderator = client("md").post(f"{API}/video-visits/{visit['id']}/join")
    assert moderator.status_code == 200, moderator.text
    assert moderator.headers["Cache-Control"] == "no-store"
    answer = moderator.json()
    assert (answer["role"], answer["domain"]) == ("moderator", "video.example.test")
    claims = jwt.decode(answer["token"], SECRET, algorithms=["HS256"], audience="jitsi")
    assert claims["room"] == answer["roomName"]
    assert client("rn").post(f"{API}/video-visits/{visit['id']}/join").json()["role"] == \
        "participant"

    ended = client("md").post(f"{API}/video-visits/{visit['id']}/end",
                              headers={"If-Match": started.headers["ETag"]})
    assert ended.status_code == 200, ended.text
    assert ended.json()["status"] == "ended" and ended.json()["endedBy"]["displayName"]
    late = client("md").post(f"{API}/video-visits/{visit['id']}/join")
    assert late.status_code == 409


def test_roles_without_the_permission_are_refused(client: Any, practice: Practice) -> None:  # noqa: F811
    appointment = _telehealth(client, practice)
    assert _start(client, appointment, "fd").status_code == 403  # FD books; it doesn't start
    assert _visits(practice, appointment) == 0
    visit = _start(client, appointment).json()
    assert client("bil").post(f"{API}/video-visits/{visit['id']}/join").status_code == 403
    assert client("dsp").get(f"{API}/appointments/{appointment}/video-visit").status_code == 403
    assert client("rn").post(f"{API}/video-visits/{visit['id']}/end",
                             headers={"If-Match": '"1"'}).status_code == 403


def test_bad_input_is_refused(client: Any, practice: Practice) -> None:  # noqa: F811
    assert client("md").post(f"{API}/appointments/not-a-uuid/video-visit").status_code == 422
    appointment = _telehealth(client, practice)
    visit = _start(client, appointment).json()
    missing = client("md").post(f"{API}/video-visits/{visit['id']}/end")
    assert missing.status_code == 428
    stale = client("md").post(f"{API}/video-visits/{visit['id']}/end",
                              headers={"If-Match": '"99"'})
    assert stale.status_code == 412 and stale.headers["ETag"] == '"1"'


def test_nothing_changes_without_consent_or_on_an_office_visit(
        client: Any, practice: Practice) -> None:  # noqa: F811
    no_consent = _telehealth(client, practice, consent=False)
    refused = _start(client, no_consent)
    assert refused.status_code == 409 and refused.json()["code"] == "consent-required"
    assert _visits(practice, no_consent) == 0
    assert _sql(practice, "SELECT status FROM clinical.appointment WHERE id = :a",
                a=no_consent)[0][0] == "booked"  # the check-in rolled back too
    office = _today_appointment(practice, "marcus", hour=13)
    assert _start(client, office).status_code == 409


def test_another_clinic_and_an_unconfigured_server_are_refused(
        client: Any, unconfigured: Any, practice: Practice) -> None:  # noqa: F811
    appointment = _telehealth(client, practice)
    assert _start(client, appointment, "md-b").status_code == 404  # never learns it exists
    assert _start(unconfigured, appointment).status_code == 503
    visit = _start(client, appointment).json()
    assert client("md-b").post(f"{API}/video-visits/{visit['id']}/join").status_code == 404


def test_the_join_token_is_never_written_to_the_audit_trail(
        client: Any, practice: Practice) -> None:  # noqa: F811
    appointment = _telehealth(client, practice)
    visit = _start(client, appointment).json()
    token = client("md").post(f"{API}/video-visits/{visit['id']}/join").json()["token"]
    rows = _sql(practice, "SELECT patient_id, category::text, row_to_json(a)::text "
                "FROM audit.audit_event a WHERE tenant_id = :t "
                "AND recorded_at > now() - interval '5 minutes'", t=practice.clinic)
    assert any(str(r[0]) == str(practice.patients["kaia"]) and r[1] == "phi-read" for r in rows)
    assert not any(token in r[2] or token.split(".")[2] in r[2] for r in rows)


def test_joins_are_limited_per_user(client: Any, practice: Practice) -> None:  # noqa: F811
    appointment = _telehealth(client, practice)
    visit = _start(client, appointment).json()
    codes = [client("rn").post(f"{API}/video-visits/{visit['id']}/join").status_code
             for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429
    assert client("md").post(f"{API}/video-visits/{visit['id']}/join").status_code == 200
