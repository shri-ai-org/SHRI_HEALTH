"""The assistant bubble's dashboard mode through the real API on the demo seed's clinic (D128):
the demo doctor's day with Robert Miller on it, pending for them, past and upcoming
consultations, the parts not built yet named in ``unavailable``, the narrative written from counts
only, and the refusals. A local stand-in answers for the Claude API. Synthetic data only: Robert
Miller and Linda Thompson are the demo seed's fictional patients (Anand's seed)."""

from __future__ import annotations

import datetime as dt
import json
import uuid
from collections.abc import Callable, Iterator
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.core.deps import CLINIC_A, DEV_USERS, FACILITY_A, CurrentUser
from app.db.seed import demo
from app.db.seed.starter import sid
from app.db.tests.conftest import TEST_DATABASE_URL
from app.db.tests.test_seed import migrator_engine  # noqa: F401
from app.db.tests.test_seed_demo import RESET_AT
from app.modules.ai import api as ai_api
from app.modules.ai import assistant

from .stub_claude_server import StubClaudeServer
from .test_ai01_live import _code, _settings
from .test_ai02_live import _summary_on

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"
ASK = f"{API}/ai/assistant-questions"
ANSWERS = f"{API}/ai/assistant-answers"
SAN_JOSE = ZoneInfo("America/Los_Angeles")
Client = Callable[[str], TestClient]
ROBERT, LINDA = sid(demo.PATIENT, 2), sid(demo.PATIENT, 3)  # Linda: never sent to the model
NOT_BUILT = {"results to acknowledge (not available yet)", "messages (not available yet)",
             "to-do notes (not available yet)"}


#: A facility of the demo clinic where none of the seed's appointments are.
ELSEWHERE = uuid.uuid4()


def _demo_user(n: int, role: str, name: str, facility: uuid.UUID = FACILITY_A) -> CurrentUser:
    return CurrentUser(id=sid(demo.DEMO_USER, n), organization_id=CLINIC_A,
                       roles=frozenset({role}), facility_ids=frozenset({facility}),
                       display_name=name)


@pytest.fixture
def users() -> dict[str, CurrentUser]:
    """The seed's demo doctor (linked to Robert Miller's provider), the same doctor working only
    at another facility of the clinic, and the MA, plus dev users for the switch and the
    refusals."""
    return {"doctor": _demo_user(3, "MD", "Rowan318 Halvorsen64"),
            "elsewhere": _demo_user(3, "MD", "Rowan318 Halvorsen64", ELSEWHERE),
            "ma": _demo_user(2, "MA", "Tobias289 Lindqvist45"),
            "adm": DEV_USERS["adm"], "md": DEV_USERS["md"], "dsp": DEV_USERS["dsp"]}


@pytest.fixture
def robert_visit(migrator_engine: Engine,  # noqa: F811
                 monkeypatch: pytest.MonkeyPatch) -> dt.datetime:
    """Loads the demo seed (idempotent) at the seed tests' own reset time, so a visit booked here
    is where they expect it, and returns Robert Miller's visit start, in San Jose."""
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db, RESET_AT)
        start: dt.datetime = db.execute(
            text("SELECT start FROM clinical.appointment WHERE id = :id"),
            {"id": sid(demo.APPOINTMENT, 2)}).scalar_one()
    return start.astimezone(SAN_JOSE)


@pytest.fixture
def on_the_day(ai_app: FastAPI, robert_visit: dt.datetime) -> Iterator[dt.datetime]:
    """"Today" is the seeded visit's day, an hour before it, whatever day the tests run."""
    now = robert_visit - dt.timedelta(hours=1)

    def today() -> assistant.Today:
        async def read(db: Any, user: Any) -> dt.datetime:
            return now
        return read

    ai_app.dependency_overrides[ai_api.assistant_today] = today
    yield now
    ai_app.dependency_overrides.pop(ai_api.assistant_today, None)


def _ask(client: Client, user: str, body: dict[str, Any]) -> dict[str, Any]:
    made = client(user).post(ASK, json=body)
    assert made.status_code == 202 and made.json()["status"] == "succeeded", made.text
    got = client(user).get(f"{ANSWERS}/{made.json()['result']['id']}")
    assert got.status_code == 200, got.text
    answer: dict[str, Any] = got.json()
    return answer


def _block(answer: dict[str, Any], title: str) -> dict[str, Any]:
    blocks = answer["blocks"]
    assert isinstance(blocks, list)
    found: dict[str, Any] = next(b for b in blocks if b.get("title") == title)
    return found


def test_summarize_my_day_shows_robert_miller_and_names_what_is_not_built(
        client: Client, on_the_day: dt.datetime, claude_server: StubClaudeServer) -> None:
    _summary_on(client)
    claude_server.reply = json.dumps({"text": "Two visits today; nothing is overdue."})
    answer = _ask(client, "doctor", {"question": "Summarize my day",
                                     "intent": "summarize-my-day"})
    assert answer["mode"] == "dashboard" and answer["intent"] == "summarize-my-day"
    assert answer["aiGenerated"] is True
    blocks = answer["blocks"]
    assert isinstance(blocks, list)
    assert blocks[0] == {"type": "text", "text": "Two visits today; nothing is overdue."}
    schedule = _block(answer, "Today's schedule")
    rows = schedule["rows"]
    assert isinstance(rows, list)
    names = [r["cells"][1] for r in rows]
    assert "Robert Miller" in names
    robert = next(r for r in rows if r["cells"][1] == "Robert Miller")
    assert robert["link"] == {"resourceType": "Appointment",
                              "resourceId": str(sid(demo.APPOINTMENT, 2))}
    assert "_patient" not in robert
    assert _block(answer, "Pending for you")["type"] == "list"
    unavailable = answer["unavailable"]
    assert isinstance(unavailable, list) and NOT_BUILT <= set(unavailable)
    # The model saw counts only: no name, no ID, no visit type.
    sent = claude_server.requests[-1]["messages"][0]["content"][0]["text"]
    for private in ("Robert", "Miller", "Linda", str(ROBERT), str(LINDA)):
        assert private not in sent
    assert "visits: " in sent


def test_pending_for_me_and_consultations(client: Client, on_the_day: dt.datetime,
                                          claude_server: StubClaudeServer) -> None:
    _summary_on(client)
    claude_server.reply = json.dumps({"text": "Nothing is waiting for you yet."})
    pending = _ask(client, "doctor", {"question": "What's pending for me?",
                                      "intent": "pending-for-me"})
    first, block = pending["blocks"]
    assert first["type"] == "text" and block["title"] == "Pending for you"
    for item in block["items"]:
        assert item["link"]["resourceType"] in ("Encounter", "RefillRequest")
    day = on_the_day.date()
    consultations = _ask(client, "doctor", {
        "question": "Past and upcoming consultations", "intent": "consultations",
        "dateFrom": (day - dt.timedelta(days=3)).isoformat(),
        "dateTo": (day + dt.timedelta(days=3)).isoformat()})
    upcoming = _block(consultations, "Upcoming consultations")
    assert "Robert Miller" in [r["cells"][1] for r in upcoming["rows"]]
    assert _block(consultations, "Past consultations")["type"] == "table"


def test_without_an_intent_the_model_classifies_within_the_page(
        client: Client, on_the_day: dt.datetime, claude_server: StubClaudeServer) -> None:
    """The stand-in answers the classification and then the narrative with the same reply; the
    narrative fails its schema and is left out, the blocks stand."""
    _summary_on(client)
    claude_server.reply = json.dumps({"intent": "lab-trend"})  # a patient intent: not here
    answer = _ask(client, "doctor", {"question": "how is my day looking"})
    assert answer["intent"] == "summarize-my-day"
    blocks = answer["blocks"]
    assert isinstance(blocks, list) and blocks[0]["title"] == "Today's schedule"


def test_patient_mode_answers_with_cited_statements_from_the_chart(
        client: Client, on_the_day: dt.datetime, claude_server: StubClaudeServer) -> None:
    """A chart open: the chart question's own pipeline answers (D127), and its cited statements
    become a list block, each item with its sources. A statement citing nothing is dropped."""
    _summary_on(client)
    claude_server.reply = json.dumps({"statements": [
        {"text": "Type 2 diabetes is on the problem list.", "sources": ["S1"]},
        {"text": "Recently hospitalized.", "sources": []}], "insufficientEvidence": False})
    chart = _ask(client, "doctor", {"question": "Summarize this patient's history.",
                                    "intent": "history-summary", "patientId": str(ROBERT)})
    assert chart["mode"] == "patient" and chart["patientId"] == str(ROBERT)
    [answer] = chart["blocks"]
    assert answer["type"] == "list"
    assert [i["text"] for i in answer["items"]] == ["Type 2 diabetes is on the problem list."]
    assert answer["items"][0]["sources"][0]["resourceId"]
    assert chart["insufficientEvidence"] is False
    sent = claude_server.requests[-1]["messages"][0]["content"][0]["text"]
    assert "S1:" in sent                       # the chart's numbered lines were sent


def test_patient_mode_draws_robert_millers_hba1c_trend(
        client: Client, on_the_day: dt.datetime, claude_server: StubClaudeServer) -> None:
    """A chart open, intent lab-trend: the bubble's answer carries the trend block, drawn from
    Robert Miller's own HbA1c observations (db/timeline.lab_series, #485), oldest first."""
    _summary_on(client)
    claude_server.reply = json.dumps({"statements": [], "insufficientEvidence": True})
    chart = _ask(client, "doctor", {"question": "Show the HbA1c trend.",
                                    "intent": "lab-trend", "patientId": str(ROBERT)})
    assert chart["mode"] == "patient" and chart["intent"] == "lab-trend"
    blocks = chart["blocks"]
    assert isinstance(blocks, list)
    [block] = [b for b in blocks if b["type"] == "trend"]
    trend = block["labTrend"]
    assert trend["labCode"] == "4548-4" and trend["display"]
    points = trend["points"]
    assert isinstance(points, list) and points, "Robert Miller's seed has HbA1c results"
    times = [p["effectiveAt"] for p in points]
    assert times == sorted(times)                     # oldest first
    for p in points:
        assert p["value"] and p["unit"] == "%"
        assert uuid.UUID(p["observationId"])


def test_history_search_is_named_not_guessed(
        client: Client, on_the_day: dt.datetime, claude_server: StubClaudeServer) -> None:
    """With `history-search` switched off for the clinic, the bubble says so and reads nothing
    (the demo reset turns it on, D130, so the test switches it off itself and back on after)."""
    _summary_on(client)
    off = _settings(client, {"clinicEnabled": True, "features": [{
        "feature": "history-search", "enabled": False, "reason": "Checking the off state"}]})
    assert off.status_code == 200, off.text
    try:
        search = _ask(client, "doctor", {"question": "diabetics with an HbA1c over 9",
                                         "intent": "history-search"})
        assert search["blocks"] == []
        assert "history search (turned off for the clinic)" in search["unavailable"]
        assert claude_server.requests == []  # nothing to read: no model call
    finally:
        on = _settings(client, {"clinicEnabled": True, "features": [{
            "feature": "history-search", "enabled": True}]})
        assert on.status_code == 200, on.text


def test_todays_care_gaps_list_only_patients_at_the_users_facilities(
        client: Client, on_the_day: dt.datetime, claude_server: StubClaudeServer) -> None:
    """A list across patients (D138): today's care gaps come from the asker's own appointments
    at their facilities. Robert Miller's visit is at the demo facility, so the same doctor
    working only elsewhere is never shown him, by name or by link."""
    _summary_on(client)
    claude_server.reply = json.dumps({"text": "Care gaps of today's patients."})
    here = _ask(client, "doctor", {"question": "Care gaps today", "intent": "care-gaps-today"})
    table = _block(here, "Care gaps of today's patients")
    assert any(r["cells"][0] == "Robert Miller" for r in table["rows"])
    assert {"resourceType": "Patient", "resourceId": str(ROBERT)} in [
        r["link"] for r in table["rows"]]
    there = _ask(client, "elsewhere", {"question": "Care gaps today",
                                       "intent": "care-gaps-today"})
    shown = json.dumps(there["blocks"])
    assert "Robert Miller" not in shown and str(ROBERT) not in shown, shown


def test_refusals(client: Client, on_the_day: dt.datetime,
                  claude_server: StubClaudeServer) -> None:
    # The demo seed switches the Copilot's feature on; the admin turns it off here.
    assert _settings(client, {"clinicEnabled": False, "features": []}).status_code == 200
    off = client("doctor").post(ASK, json={"question": "Summarize my day",
                                           "intent": "summarize-my-day"})
    assert off.status_code == 409 and _code(off) == "feature-disabled"
    _summary_on(client)
    denied = client("dsp").post(ASK, json={"question": "Summarize my day"})
    assert denied.status_code == 403 and _code(denied) == "permission-denied"
    for body, pointer in (
            ({"question": "x", "intent": "lab-trend"}, "/intent"),
            ({"question": "x", "intent": "summarize-my-day", "patientId": str(ROBERT)},
             "/intent"),
            ({"question": "x", "intent": "consultations", "dateFrom": "2026-12-20",
              "dateTo": "2026-12-10"}, "/dateTo"),
            ({"question": "x", "intent": "consultations", "dateFrom": "2026-11-01",
              "dateTo": "2026-12-15"}, "/dateTo")):
        refused = client("doctor").post(ASK, json=body)
        assert refused.status_code == 422 and _code(refused) == "business-rule-violation", body
        assert refused.json()["errors"][0]["pointer"] == pointer
    for bad in ({}, {"question": ""}, {"question": "x", "extra": 1},
                {"question": "x", "intent": "drop-tables"}):
        assert client("doctor").post(ASK, json=bad).status_code == 422, bad
    claude_server.reply = json.dumps({"text": "Two visits today."})
    made = client("doctor").post(ASK, json={"question": "Summarize my day",
                                            "intent": "summarize-my-day"})
    answer_id = made.json()["result"]["id"]
    # Requester only.
    assert client("md").get(f"{ANSWERS}/{answer_id}").status_code == 404
    assert client("doctor").get(f"{ANSWERS}/{uuid.uuid4()}").status_code == 404
