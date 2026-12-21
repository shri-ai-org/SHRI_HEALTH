"""Video visit rules (D134; #635 W1) with an in-memory repository: who may start, join and end,
what each refusal is, and that tokens open one room. Synthetic IDs and names only."""

from __future__ import annotations

import asyncio
import dataclasses
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import jwt
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.deps import CurrentUser
from app.core.errors import (
    AppError,
    Conflict,
    Forbidden,
    NotFound,
    PreconditionFailed,
    PreconditionRequired,
    ServiceUnavailable,
)

from .. import service
from ..repository import Appointment, VideoVisitRow

KEY = "synthetic-test-key-" + "z" * 24
CLINIC, HERE, ELSEWHERE = uuid4(), uuid4(), uuid4()
NOW = datetime(2025, 12, 18, 17, 0, tzinfo=UTC)
SETTINGS = Settings(environment="test", video_domain="meet.example.invalid",
                    video_app_id="shri-health", video_app_secret=SecretStr(KEY))


def _user(*roles: str, facility: UUID = HERE, name: str = "Avery401 Lindqvist58") -> CurrentUser:
    return CurrentUser(id=uuid4(), organization_id=CLINIC, roles=frozenset(roles),
                       facility_ids=frozenset({facility}), display_name=name)


class Fake:
    def __init__(self) -> None:
        self.appointments: dict[UUID, Appointment] = {}
        self.visits: dict[UUID, VideoVisitRow] = {}
        self.checked_in: list[UUID] = []
        self.started: list[UUID] = []
        self.blocked: set[UUID] = set()

    def appointment_(self, *, telehealth: bool = True, status: str = "booked",
                     facility: UUID = HERE) -> Appointment:
        a = Appointment(uuid4(), uuid4(), facility, status, telehealth, None)
        self.appointments[a.id] = a
        return a

    async def appointment(self, db: Any, appointment_id: UUID) -> Appointment | None:
        return self.appointments.get(appointment_id)

    async def by_appointment(self, db: Any, appointment_id: UUID, *,
                             lock: bool = False) -> VideoVisitRow | None:
        return next((v for v in self.visits.values() if v.appointment_id == appointment_id), None)

    async def get(self, db: Any, video_visit_id: UUID, *, lock: bool = False
                  ) -> VideoVisitRow | None:
        return self.visits.get(video_visit_id)

    async def create(self, db: Any, appointment: Appointment, encounter_id: UUID,
                     room_name: str, user_id: UUID) -> VideoVisitRow:
        row = VideoVisitRow(uuid4(), appointment.id, encounter_id, appointment.patient_id,
                            appointment.facility_id, room_name, "waiting", NOW, user_id, "Dr")
        self.visits[row.id] = row
        return row

    async def patient_joined(self, db: Any, video_visit_id: UUID) -> VideoVisitRow:
        row = self.visits[video_visit_id]
        row = dataclasses.replace(row, status="in-progress",
                                  patient_joined_at=row.patient_joined_at or NOW)
        self.visits[row.id] = row
        return row

    async def end(self, db: Any, video_visit_id: UUID, user_id: UUID) -> VideoVisitRow:
        row = dataclasses.replace(self.visits[video_visit_id], status="ended", ended_at=NOW,
                                  ended_by=user_id)
        self.visits[row.id] = row
        return row

    async def check(self, db: Any, user: CurrentUser, patient_id: UUID) -> None:
        if patient_id in self.blocked:
            raise Forbidden(code="break-glass-required")

    async def check_in(self, db: Any, user: CurrentUser, appointment_id: UUID) -> UUID:
        self.checked_in.append(appointment_id)
        return uuid4()

    async def start_consultation(self, db: Any, user: CurrentUser, encounter_id: UUID) -> None:
        self.started.append(encounter_id)


def _start(fake: Fake, user: CurrentUser, appointment_id: UUID) -> VideoVisitRow:
    return asyncio.run(service.start(None, fake, fake.check, user, appointment_id,  # type: ignore[arg-type]
                                     check_in=fake.check_in,
                                     start_consultation=fake.start_consultation))


def _refused(work: Any) -> AppError:
    with pytest.raises(AppError) as caught:
        asyncio.run(work)
    return caught.value


def _claims(token: str) -> dict[str, Any]:
    found: dict[str, Any] = jwt.decode(token, KEY, algorithms=["HS256"], audience="jitsi")
    return found


def test_starting_checks_in_starts_the_consultation_and_opens_a_random_room() -> None:
    fake, md = Fake(), _user("MD")
    appointment = fake.appointment_()
    visit = _start(fake, md, appointment.id)
    assert fake.checked_in == [appointment.id] and fake.started == [visit.encounter_id]
    assert visit.status == "waiting" and visit.started_by == md.id
    assert str(appointment.patient_id) not in visit.room_name and len(visit.room_name) == 32
    assert _start(fake, md, appointment.id) == visit  # started again: the same visit
    assert fake.checked_in == [appointment.id]


def test_a_checked_in_appointment_is_not_checked_in_again() -> None:
    fake, md = Fake(), _user("MD")
    encounter = uuid4()
    appointment = dataclasses.replace(fake.appointment_(status="checked-in"),
                                      encounter_id=encounter)
    fake.appointments[appointment.id] = appointment
    _start(fake, md, appointment.id)
    assert fake.checked_in == [] and fake.started == [encounter]


@pytest.mark.parametrize("telehealth,status", [(False, "booked"), (True, "cancelled"),
                                               (True, "checked-out"), (True, "fulfilled"),
                                               (True, "noshow"), (True, "entered-in-error")])
def test_only_an_open_telehealth_appointment_starts(telehealth: bool, status: str) -> None:
    fake = Fake()
    appointment = fake.appointment_(telehealth=telehealth, status=status)
    refused = _refused(service.start(None, fake, fake.check, _user("MD"), appointment.id,  # type: ignore[arg-type]
                                     check_in=fake.check_in,
                                     start_consultation=fake.start_consultation))
    assert isinstance(refused, Conflict) and refused.code == "invalid-state-transition"
    assert fake.visits == {} and fake.checked_in == []  # refused before check-in is tried


def test_starting_refuses_another_facility_an_unknown_appointment_and_a_restricted_chart(
        ) -> None:
    fake = Fake()
    elsewhere = fake.appointment_(facility=ELSEWHERE)
    assert isinstance(_refused(service.start(None, fake, fake.check, _user("MD"), elsewhere.id,  # type: ignore[arg-type]
                                             check_in=fake.check_in,
                                             start_consultation=fake.start_consultation)),
                      NotFound)
    assert isinstance(_refused(service.start(None, fake, fake.check, _user("MD"), uuid4(),  # type: ignore[arg-type]
                                             check_in=fake.check_in,
                                             start_consultation=fake.start_consultation)),
                      NotFound)
    sealed = fake.appointment_()
    fake.blocked.add(sealed.patient_id)
    refused = _refused(service.start(None, fake, fake.check, _user("MD"), sealed.id,  # type: ignore[arg-type]
                                     check_in=fake.check_in,
                                     start_consultation=fake.start_consultation))
    assert isinstance(refused, Forbidden) and refused.code == "break-glass-required"
    assert fake.visits == {}


def test_the_starter_moderates_other_staff_take_part() -> None:
    fake, md, rn = Fake(), _user("MD"), _user("RN", name="Rowan318 Halvorsen64")
    visit = _start(fake, md, fake.appointment_().id)
    _, mine = asyncio.run(service.join_as_staff(None, fake, fake.check, SETTINGS, md, visit.id))  # type: ignore[arg-type]
    _, theirs = asyncio.run(service.join_as_staff(None, fake, fake.check, SETTINGS, rn, visit.id))  # type: ignore[arg-type]
    assert (mine.role, theirs.role) == ("moderator", "participant")
    assert _claims(mine.token)["room"] == visit.room_name
    assert _claims(theirs.token)["context"]["user"]["name"] == "Rowan318 Halvorsen64"


def test_staff_join_refuses_another_facility_and_an_ended_visit() -> None:
    fake, md = Fake(), _user("MD")
    visit = _start(fake, md, fake.appointment_().id)
    other = _user("RN", facility=ELSEWHERE)
    assert isinstance(_refused(service.join_as_staff(None, fake, fake.check, SETTINGS, other,  # type: ignore[arg-type]
                                                     visit.id)), NotFound)
    asyncio.run(service.end(None, fake, fake.check, md, visit.id,  # type: ignore[arg-type]
                            service.etag(visit.version)))
    refused = _refused(service.join_as_staff(None, fake, fake.check, SETTINGS, md, visit.id))  # type: ignore[arg-type]
    assert isinstance(refused, Conflict) and refused.extensions == {"currentState": "ended"}


def test_the_patient_joins_only_their_own_started_visit_as_patient() -> None:
    fake, md = Fake(), _user("MD")
    appointment = fake.appointment_()
    waiting = _refused(service.join_as_patient(None, fake, SETTINGS, appointment.patient_id,  # type: ignore[arg-type]
                                               appointment.id))
    assert isinstance(waiting, Conflict)  # "waiting for your clinician"
    _start(fake, md, appointment.id)
    assert isinstance(_refused(service.join_as_patient(None, fake, SETTINGS, uuid4(),  # type: ignore[arg-type]
                                                       appointment.id)), NotFound)
    row, joined = asyncio.run(service.join_as_patient(None, fake, SETTINGS,  # type: ignore[arg-type]
                                                      appointment.patient_id, appointment.id))
    assert row.status == "in-progress" and row.patient_joined_at == NOW
    assert joined.role == "participant"
    assert _claims(joined.token)["context"] == {"user": {"name": "Patient", "moderator": False}}


def test_reading_works_from_another_facility_and_unconfigured_video_is_503() -> None:
    fake, md = Fake(), _user("MD")
    appointment = fake.appointment_()
    visit = _start(fake, md, appointment.id)
    other = _user("MA", facility=ELSEWHERE)
    assert asyncio.run(service.read(None, fake, fake.check, other, appointment.id)) == visit  # type: ignore[arg-type]
    assert isinstance(_refused(service.read(None, fake, fake.check, md,  # type: ignore[arg-type]
                                            fake.appointment_().id)), NotFound)
    off = Settings(environment="test")
    assert isinstance(_refused(service.join_as_staff(None, fake, fake.check, off, md,  # type: ignore[arg-type]
                                                     visit.id)), ServiceUnavailable)


def test_ending_needs_the_current_version() -> None:
    fake, md = Fake(), _user("MD")
    visit = _start(fake, md, fake.appointment_().id)
    assert isinstance(_refused(service.end(None, fake, fake.check, md, visit.id, None)),  # type: ignore[arg-type]
                      PreconditionRequired)
    stale = _refused(service.end(None, fake, fake.check, md, visit.id, '"99"'))  # type: ignore[arg-type]
    assert isinstance(stale, PreconditionFailed)
    assert stale.headers == {"ETag": service.etag(visit.version)}
    for weak in (f"W/{service.etag(visit.version)}", str(visit.version)):
        assert isinstance(_refused(service.end(None, fake, fake.check, md, visit.id, weak)),  # type: ignore[arg-type]
                          PreconditionFailed)
