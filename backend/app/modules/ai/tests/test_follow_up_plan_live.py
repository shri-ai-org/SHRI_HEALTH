"""The follow-up plan end to end on Robert Miller, the demo seed's Copilot patient (D98, D127),
through the real API, for the chart question and the bubble's patient mode:

- the model gets the plan's lines: his care gaps with their next due dates, his metformin's
  90-day supply and when it runs out, his HbA1c values and his upcoming appointments, each cited;
- the answer carries one ``follow-up`` draft, timed by the fixed rule (the first booked revisit
  after the visit), citing it; the doctor may confirm it, the MA sees it without the button;
- nothing is created: the visit's follow-up request is unchanged until the doctor confirms it.

A local stand-in answers for the Claude API. Synthetic data only (Anand's seed)."""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Iterator
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI

from app.core.deps import CLINIC_A, DEV_USERS, FACILITY_A, CurrentUser
from app.db.seed import demo
from app.db.seed.starter import sid
from app.db.tests.conftest import TEST_DATABASE_URL
from app.db.tests.test_seed import migrator_engine  # noqa: F401

from .. import api as ai_api
from .stub_claude_server import StubClaudeServer
from .test_rule_lines_live import (  # noqa: F401
    API,
    NOTHING_SAID,
    ROBERT,
    Client,
    _ask,
    _sent,
    ai_on,
    seeded,
)

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

@pytest.fixture
def users() -> dict[str, CurrentUser]:
    """The seed's demo doctor, an MA of the same clinic and facility, and the dev administrator."""
    def staff(role: str, n: int) -> CurrentUser:
        return CurrentUser(id=sid(demo.DEMO_USER, n), organization_id=CLINIC_A,
                           roles=frozenset({role}), facility_ids=frozenset({FACILITY_A}),
                           display_name=f"Test {role}")
    return {"doctor": staff("MD", 3), "ma": staff("MA", 2), "adm": DEV_USERS["adm"]}


@pytest.fixture
def on_the_day(ai_app: FastAPI, client: Client,
               seeded: None) -> Iterator[dt.datetime]:  # noqa: F811
    """"Today" is the seed's demo day, an hour before Robert's seeded visit, whatever day the
    tests run (as test_assistant_live pins it): that visit is his booked revisit."""
    seeded_visit = client("doctor").get(f"{API}/appointments/{sid(demo.APPOINTMENT, 2)}")
    assert seeded_visit.status_code == 200, seeded_visit.text
    start = dt.datetime.fromisoformat(seeded_visit.json()["startAt"])

    def clock() -> Callable[[], dt.datetime]:
        return lambda: start - dt.timedelta(hours=1)
    ai_app.dependency_overrides[ai_api.plan_clock] = clock
    yield start - dt.timedelta(hours=1)
    ai_app.dependency_overrides.pop(ai_api.plan_clock, None)


def _visit_and_revisit(client: Client, now: dt.datetime
                       ) -> tuple[UUID, dt.date, UUID, dt.date]:
    """Robert's latest visit (its day in its facility's time zone) and his first booked
    appointment after it, from today on, read through the API as the doctor."""
    doctor = client("doctor")
    visits = doctor.get(f"{API}/patients/{ROBERT}/encounters", params={"limit": 1})
    assert visits.status_code == 200, visits.text
    encounter = visits.json()["items"][0]["id"]
    visit = doctor.get(f"{API}/encounters/{encounter}").json()
    day = dt.datetime.fromisoformat(visit["startedAt"]).astimezone(
        ZoneInfo(visit["timeZone"])).date()
    found = doctor.get(f"{API}/patients/{ROBERT}/appointments", params={"limit": 50})
    assert found.status_code == 200, found.text
    zone = ZoneInfo(found.json().get("timeZone") or "America/Los_Angeles")
    today = now.astimezone(zone).date()
    booked = sorted((dt.datetime.fromisoformat(a["startAt"]).astimezone(zone).date(), a["id"])
                    for a in found.json()["items"]
                    if a["status"] in ("booked", "arrived", "checked-in"))
    ahead = [(d, a) for d, a in booked if d > day and d >= today]
    assert ahead, (day, today)
    revisit, appointment = ahead[0]
    return UUID(encounter), day, UUID(appointment), revisit


def _plan(client: Client, user: str, encounter: UUID | None) -> dict[str, Any]:
    return _ask(client, user, f"{API}/ai/chart-questions", f"{API}/ai/chart-answers", {
        "question": "What should the follow-up plan be?", "intent": "follow-up-plan",
        "pageType": "chart", "patientId": str(ROBERT),
        **({"encounterId": str(encounter)} if encounter else {})})


def test_robert_millers_plan_is_one_cited_draft_timed_by_his_booked_revisit(
        client: Client, claude_server: StubClaudeServer,
        on_the_day: dt.datetime) -> None:
    encounter, day, appointment, revisit = _visit_and_revisit(client, on_the_day)
    before = client("doctor").get(f"{API}/encounters/{encounter}").json().get("followUp")
    claude_server.reply = NOTHING_SAID
    answer = _plan(client, "doctor", encounter)
    chart = _sent(claude_server)
    assert "next due" in chart.lower(), chart               # care gaps with their due dates
    # Robert's 90-day metformin order arrives with the seed's data pack 2 (#517); before it, his
    # medications are all reported, so there is no supply to count.
    prescribed = [m for m in client("doctor").get(
        f"{API}/patients/{ROBERT}/medications", params={"status": "active"}).json()["items"]
        if m["source"] == "prescription"]
    assert ("Prescription supply: " in chart) == bool(prescribed), chart
    assert "Lab value: " in chart and "Upcoming appointment: " in chart, chart
    [action] = answer["suggestedActions"]
    assert action["kind"] == "follow-up" and action["canCreateDraft"] is True
    assert action["followUpWeeks"] == max(1, round((revisit - day).days / 7))
    assert action["sources"][0] == {"resourceType": "Appointment",
                                    "resourceId": str(appointment),
                                    "label": f"Appointment of {revisit.isoformat()}"}
    assert client("doctor").get(f"{API}/encounters/{encounter}").json().get("followUp") == before


def test_the_ma_sees_the_draft_without_the_confirm_button(
        client: Client, claude_server: StubClaudeServer,
        on_the_day: dt.datetime) -> None:
    encounter, *_ = _visit_and_revisit(client, on_the_day)
    claude_server.reply = NOTHING_SAID
    [action] = _plan(client, "ma", encounter)["suggestedActions"]
    assert action["canCreateDraft"] is False


def test_without_a_visit_there_is_no_draft(
        client: Client, claude_server: StubClaudeServer,
        on_the_day: dt.datetime) -> None:
    claude_server.reply = NOTHING_SAID
    assert "suggestedActions" not in _plan(client, "doctor", None)


def test_the_bubble_shows_the_draft_as_an_actions_block(
        client: Client, claude_server: StubClaudeServer,
        on_the_day: dt.datetime) -> None:
    encounter, *_ = _visit_and_revisit(client, on_the_day)
    claude_server.reply = NOTHING_SAID
    answer = _ask(client, "doctor", f"{API}/ai/assistant-questions",
                  f"{API}/ai/assistant-answers", {
                      "question": "What should the follow-up plan be?",
                      "intent": "follow-up-plan", "patientId": str(ROBERT),
                      "encounterId": str(encounter)})
    [block] = [b for b in answer["blocks"] if b["type"] == "actions"]
    assert [a["kind"] for a in block["actions"]] == ["follow-up"]
