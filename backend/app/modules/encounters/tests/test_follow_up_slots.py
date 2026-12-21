"""listFollowUpSlots (#635 Stage 2) and Sign & finish's prescriptions and orders, with in-memory
readers and a fake scheduling: the target date, the visit type's default, the attending
clinician only (D136), paging, the 60-day search, and the refusals. The route waits for core's
``follow-ups:book``; the test app grants it as D136 proposes (pending_permissions.py). Synthetic
data only."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, cast
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CLINIC_A, FACILITY_A, CurrentUser
from app.core.errors import Conflict, Forbidden, ValidationFailed

from ...scheduling import schemas as booking_schemas
from ...scheduling import service as scheduling
from ...scheduling.reference import FacilityRow, reference
from .. import workspace_api, workspace_service
from .. import workspace_schemas as ws
from ..repository import EncounterHead, FollowUpRow
from .fakes import World

API = "/api/v1"
ZONE = "America/Los_Angeles"
NOW = datetime(2026, 12, 21, 17, 0, tzinfo=UTC)  # Monday 09:00 in San Jose
VISIT_DAY = date(2026, 12, 21)
PROVIDER = uuid.uuid4()
PATIENT = uuid.uuid4()
ENCOUNTER = uuid.uuid4()
VISIT_TYPE = uuid.uuid4()
REVISIT_TYPE = uuid.uuid4()
DB = cast(AsyncSession, None)


def doctor(*roles: str) -> CurrentUser:
    return CurrentUser(id=uuid.uuid4(), organization_id=uuid.uuid4(),
                       roles=frozenset(roles or ("MD",)), facility_ids=frozenset({FACILITY_A}))


def request(status: str = "open", kind: UUID | None = REVISIT_TYPE) -> FollowUpRow:
    return FollowUpRow(id=uuid.uuid4(), status=status, interval_value=2, interval_unit="week",
                       appointment_type_id=kind, practitioner_id=PROVIDER, note=None,
                       requested_by=uuid.uuid4(), requested_at=NOW, booked_appointment_id=None,
                       reason=None)


@dataclass
class Encounters:
    status: str = "in-progress"
    appointment_id: UUID | None = field(default_factory=uuid.uuid4)
    asked: FollowUpRow | None = None

    async def head(self, db: Any, encounter_id: UUID, *, lock: bool = False) -> EncounterHead:
        return EncounterHead(id=encounter_id, patient_id=PATIENT, facility_id=FACILITY_A,
                             status=self.status, version=3, appointment_id=self.appointment_id)

    async def follow_up(self, db: Any, encounter_id: UUID, *, lock: bool = False
                        ) -> FollowUpRow | None:
        return self.asked


@dataclass
class Notes:
    practitioner: UUID | None = PROVIDER

    async def user_practitioner(self, db: Any, user_id: UUID) -> UUID | None:
        return self.practitioner


@dataclass
class Visits:
    attending_id: UUID | None = PROVIDER
    visit_type: UUID | None = VISIT_TYPE
    days: tuple[date, date] = (VISIT_DAY, VISIT_DAY)

    async def attending(self, db: Any, encounter_id: UUID) -> UUID | None:
        return self.attending_id

    async def appointment_type(self, db: Any, appointment_id: UUID) -> UUID | None:
        return self.visit_type

    async def visit_day(self, db: Any, encounter_id: UUID, moment: datetime
                        ) -> tuple[date, date]:
        return self.days


@dataclass
class Ref:
    types: frozenset[UUID] = frozenset({VISIT_TYPE, REVISIT_TYPE})

    async def appointment_types(self, db: Any, ids: Any = None) -> list[UUID]:
        return [i for i in ids or [] if i in self.types]


@dataclass
class Schedule:
    """The provider's free times: weekdays at 09:00, 09:20 and 09:40 San Jose time, plus one
    overbook time that must never be suggested. Records each day asked and its visit type."""
    open_days: Callable[[date], bool] = lambda day: day.weekday() < 5
    asked: list[tuple[date, UUID | None]] = field(default_factory=list)

    async def facility(self, db: Any, ref: Any, user: CurrentUser, facility_id: UUID
                       ) -> FacilityRow:
        return FacilityRow(id=facility_id, code="SJ", name="San Jose", time_zone=ZONE,
                           location_id=uuid.uuid4())

    async def free_times_at(self, db: Any, ref: Any, fac: FacilityRow, day: date,
                            provider_id: UUID | None, appointment_type_id: UUID | None,
                            now: datetime) -> tuple[FacilityRow, list[booking_schemas.Slot]]:
        self.asked.append((day, appointment_type_id))
        if not self.open_days(day):
            return fac, []

        def at(minute: int, overbook: bool = False) -> booking_schemas.Slot:
            start = datetime.combine(day, time(9, minute), ZoneInfo(ZONE)).astimezone(UTC)
            return booking_schemas.Slot(start_at=start, end_at=start + timedelta(minutes=20),
                                        provider_id=PROVIDER, facility_id=fac.id,
                                        overbook=overbook)
        return fac, [at(0), at(0, overbook=True), at(20), at(40)]


@dataclass
class Setup:
    encounters: Encounters = field(default_factory=Encounters)
    notes: Notes = field(default_factory=Notes)
    visits: Visits = field(default_factory=Visits)
    ref: Ref = field(default_factory=Ref)
    schedule: Schedule = field(default_factory=Schedule)

    def parts(self) -> workspace_service.Parts:
        none = cast(Any, None)
        return workspace_service.Parts(
            encounters=cast(Any, self.encounters), notes=cast(Any, self.notes), diagnoses=none,
            visits=cast(Any, self.visits), summary=none, allergies=none, problems=none,
            care_gaps=none)


async def _checked(db: Any, user: CurrentUser, patient_id: UUID) -> None:
    return None


@pytest.fixture
def setup(monkeypatch: pytest.MonkeyPatch) -> Setup:
    made = Setup()
    monkeypatch.setattr(scheduling, "facility", made.schedule.facility)
    monkeypatch.setattr(scheduling, "free_times_at", made.schedule.free_times_at)
    return made


def slots(setup: Setup, user: CurrentUser | None = None, *, value: int = 2, unit: str = "week",
          kind: UUID | None = None, limit: int = 25, cursor: str | None = None
          ) -> ws.FollowUpSlotList:
    return asyncio.run(workspace_service.follow_up_slots(
        DB, setup.parts(), _checked, cast(Any, setup.ref), user or doctor(), ENCOUNTER,
        interval_value=value, interval_unit=cast(ws.IntervalUnit, unit),
        appointment_type_id=kind, limit=limit, cursor=cursor, now=NOW))


# ------------------------------------------------------------------------- listFollowUpSlots
def test_times_start_on_the_visit_day_plus_the_interval(setup: Setup) -> None:
    found = slots(setup)
    assert found.target_date == date(2027, 1, 4)  # two weeks after Monday 21 December
    assert found.time_zone == ZONE and found.provider_id == PROVIDER
    assert found.facility_id == FACILITY_A
    assert [s.start_at for s in found.items[:3]] == [
        datetime(2027, 1, 4, 17, 0, tzinfo=UTC), datetime(2027, 1, 4, 17, 20, tzinfo=UTC),
        datetime(2027, 1, 4, 17, 40, tzinfo=UTC)]
    assert not any(s.overbook for s in found.items)  # overbook times are never suggested
    assert found.items == sorted(found.items, key=lambda s: s.start_at)
    assert len(found.items) == 25 and found.next_cursor is not None
    assert setup.schedule.asked[0] == (date(2027, 1, 4), VISIT_TYPE)  # the visit's own type
    assert len(setup.schedule.asked) < 15  # only the days the page needs


def test_a_month_and_the_later_pages(setup: Setup) -> None:
    first = slots(setup, value=1, unit="month", limit=4)
    assert first.target_date == date(2027, 1, 21)
    later = slots(setup, value=1, unit="month", limit=4, cursor=first.next_cursor)
    assert later.items[0].start_at > first.items[-1].start_at
    assert {s.start_at for s in first.items}.isdisjoint({s.start_at for s in later.items})
    assert later.items[0].start_at == datetime(2027, 1, 22, 17, 20, tzinfo=UTC)


def test_never_before_today(setup: Setup) -> None:
    setup.visits.days = (date(2026, 10, 1), VISIT_DAY)  # a visit long ago, still open
    assert slots(setup, value=1, unit="week").target_date == VISIT_DAY


def test_the_search_stops_after_sixty_days(setup: Setup) -> None:
    setup.schedule.open_days = lambda day: False
    found = slots(setup)
    assert found.items == [] and found.next_cursor is None
    assert len(setup.schedule.asked) == workspace_service.SLOT_SEARCH_DAYS
    assert setup.schedule.asked[-1][0] == date(2027, 1, 4) + timedelta(days=59)


def test_the_visit_type(setup: Setup) -> None:
    slots(setup, kind=REVISIT_TYPE)
    assert setup.schedule.asked[-1][1] == REVISIT_TYPE  # the one asked for
    setup.encounters.asked = request(kind=REVISIT_TYPE)
    slots(setup)
    assert setup.schedule.asked[-1][1] == REVISIT_TYPE  # the open request's
    setup.encounters.asked = None
    setup.encounters.appointment_id = None  # an unscheduled visit has no type of its own
    with pytest.raises(ValidationFailed) as missing:
        slots(setup)
    assert missing.value.extensions["errors"] == [
        {"in": "query", "name": "appointmentTypeId", "code": "required"}]
    with pytest.raises(ValidationFailed) as unknown:
        slots(setup, kind=uuid.uuid4())
    assert unknown.value.code == "business-rule-violation"
    assert unknown.value.extensions["errors"][0]["code"] == "invalid-reference"


def test_only_the_visits_attending_clinician(setup: Setup) -> None:
    for user in (doctor("RN"), doctor("MA"), doctor("FD")):
        with pytest.raises(Forbidden):
            slots(setup, user)
    setup.visits.attending_id = uuid.uuid4()  # another clinician's visit
    with pytest.raises(Forbidden):
        slots(setup)
    assert setup.schedule.asked == []


@pytest.mark.parametrize(("status", "asked"), [
    ("cancelled", None), ("entered-in-error", None), ("in-progress", "booked"),
    ("in-progress", "declined"), ("in-progress", "withdrawn")])
def test_nothing_left_to_book(setup: Setup, status: str, asked: str | None) -> None:
    setup.encounters.status = status
    setup.encounters.asked = request(asked) if asked else None
    with pytest.raises(Conflict) as refused:
        slots(setup)
    assert refused.value.code == "invalid-state-transition"
    assert setup.schedule.asked == []


def test_a_finished_visit_still_gets_times(setup: Setup) -> None:
    setup.encounters.status = "finished"  # the revisit is often booked after signing
    assert slots(setup).items


# ------------------------------------------------------------------------------ the route
@pytest.fixture
def routed(fake_app: FastAPI, world: World, setup: Setup) -> Callable[[str], TestClient]:
    world.patients[PATIENT] = CLINIC_A  # the fake chart check opens it
    fake_app.dependency_overrides[workspace_api.workspace_parts] = setup.parts
    fake_app.dependency_overrides[reference] = lambda: setup.ref

    def make(name: str) -> TestClient:
        c = TestClient(fake_app, raise_server_exceptions=False)
        c.headers["X-Dev-User"] = name
        return c
    return make


def test_the_route_answers_the_attending_clinician(routed: Callable[[str], TestClient]
                                                  ) -> None:
    url = f"{API}/encounters/{ENCOUNTER}/follow-up/slots"
    found = routed("md").get(url, params={"intervalValue": 2, "intervalUnit": "week",
                                          "limit": 2})
    assert found.status_code == 200, found.text
    body = found.json()
    assert body["timeZone"] == ZONE and body["providerId"] == str(PROVIDER)
    assert len(body["items"]) == 2 and "nextCursor" in body
    assert body["items"][0]["overbook"] is False and "targetDate" in body
    assert routed("fd").get(url, params={"intervalValue": 2, "intervalUnit": "week"}
                            ).status_code == 403  # FD lacks follow-ups:book
    bad = routed("md").get(url, params={"intervalValue": 0, "intervalUnit": "fortnight"})
    assert bad.status_code == 422


# ----------------------------------------------------------- Sign & finish: not signed here yet
class NoNotes:
    """Sign & finish must refuse before it reads anything else."""

    async def head(self, db: Any, note_id: UUID) -> Any:
        raise AssertionError("read the note before refusing")


def _never() -> workspace_service.Signers:
    async def reached(*args: Any) -> list[Any]:
        raise AssertionError("the drafts were reached")
    return workspace_service.Signers(prescriptions=reached, orders=reached)


@dataclass(frozen=True)
class Lacking(CurrentUser):
    """An MD without one permission, to show each check on its own."""
    missing: str = ""

    def can(self, permission: str) -> bool:
        return permission != self.missing and super().can(permission)


@pytest.mark.parametrize(("field_name", "permission"), [
    ("prescriptions", "prescriptions:sign-and-send"), ("orders", "orders:sign-and-send")])
def test_each_draft_list_needs_its_own_permission(setup: Setup, field_name: str,
                                                  permission: str) -> None:
    body = ws.SignAndFinish.model_validate({"noteId": str(uuid.uuid4()), field_name: [
        {"id": str(uuid.uuid4()), "version": '"1"'}]})
    user = Lacking(id=uuid.uuid4(), organization_id=uuid.uuid4(), roles=frozenset({"MD"}),
                   facility_ids=frozenset({FACILITY_A}), missing=permission)
    parts = workspace_service.Parts(
        encounters=cast(Any, setup.encounters), notes=cast(Any, NoNotes()),
        diagnoses=cast(Any, None), visits=cast(Any, setup.visits), summary=cast(Any, None),
        allergies=cast(Any, None), problems=cast(Any, None), care_gaps=cast(Any, None))
    with pytest.raises(Forbidden) as refused:
        asyncio.run(workspace_service.sign_and_finish(
            DB, parts, _checked, cast(Any, None), cast(Any, setup.ref), user, ENCOUNTER,
            body, '"3"', NOW, lambda patient: None, signers=_never()))
    assert refused.value.code == "permission-denied"
    assert doctor().can(permission)  # the MD holds it: the refusal above is the missing one


def test_empty_lists_change_nothing() -> None:
    body = ws.SignAndFinish.model_validate({"noteId": str(uuid.uuid4()), "prescriptions": [],
                                            "orders": []})
    assert body.prescriptions == [] and body.orders == []
    with pytest.raises(ValueError):
        ws.SignAndFinish.model_validate({"noteId": str(uuid.uuid4()),
                                         "orders": [{"id": str(uuid.uuid4()), "version": ""}]})
