"""The Copilot's lab trend through the real API on the demo seed's clinic (D127; Sena's HbA1c
question): the series comes from the observations through Anand's read-only helper
(db/timeline.lab_series, #485), never from the model; a restricted chart is refused before
anything is read; an analyte with no result draws no chart. A local stand-in answers for the
Claude API. Synthetic data only: Robert Miller is the demo seed's fictional patient."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.core.deps import CLINIC_A, DEV_USERS, FACILITY_A, CurrentUser
from app.db.seed import demo
from app.db.seed.starter import sid
from app.db.tests.conftest import TEST_DATABASE_URL
from app.db.tests.test_seed import migrator_engine  # noqa: F401
from app.db.tests.test_seed_demo import RESET_AT

from .stub_claude_server import StubClaudeServer
from .test_ai01_live import _code
from .test_ai02_live import _summary_on

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"
ASK = f"{API}/ai/chart-questions"
ANSWERS = f"{API}/ai/chart-answers"
Client = Callable[[str], TestClient]
ROBERT, RESTRICTED = sid(demo.PATIENT, 2), sid(demo.PATIENT, 6)
NOTHING_SAID = json.dumps({"statements": [], "insufficientEvidence": True})


@pytest.fixture
def users() -> dict[str, CurrentUser]:
    """The seed's demo doctor, and the dev administrator who turns the switch on."""
    doctor = CurrentUser(id=sid(demo.DEMO_USER, 3), organization_id=CLINIC_A,
                         roles=frozenset({"MD"}), facility_ids=frozenset({FACILITY_A}),
                         display_name="Rowan318 Halvorsen64")
    return {"doctor": doctor, "adm": DEV_USERS["adm"]}


@pytest.fixture
def seeded(migrator_engine: Engine,  # noqa: F811
           monkeypatch: pytest.MonkeyPatch) -> None:
    """The demo seed (idempotent), at the seed tests' own reset time."""
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db, RESET_AT)


def _trend(client: Client, patient: uuid.UUID, code: str | None = None) -> dict[str, object]:
    body: dict[str, object] = {"question": "Show the HbA1c trend.", "intent": "lab-trend",
                               "pageType": "chart", "patientId": str(patient)}
    if code is not None:
        body["labCode"] = code
    made = client("doctor").post(ASK, json=body)
    assert made.status_code == 202 and made.json()["status"] == "succeeded", made.text
    got = client("doctor").get(f"{ANSWERS}/{made.json()['result']['id']}")
    assert got.status_code == 200, got.text
    answer: dict[str, object] = got.json()
    return answer


def test_robert_millers_hba1c_trend_comes_from_his_results(
        client: Client, seeded: None, claude_server: StubClaudeServer) -> None:
    _summary_on(client)
    claude_server.reply = NOTHING_SAID
    answer = _trend(client, ROBERT)
    trend = answer["labTrend"]
    assert isinstance(trend, dict)
    assert trend["labCode"] == "4548-4" and trend["display"]
    points = trend["points"]
    assert isinstance(points, list) and points, "Robert Miller's seed has HbA1c results"
    times = [p["effectiveAt"] for p in points]
    assert times == sorted(times)                     # oldest first
    for p in points:
        assert p["value"] and p["unit"] == "%"
        assert uuid.UUID(p["observationId"])
        float(p["value"])                             # a number, as the observation gives it


def test_an_analyte_with_no_result_draws_no_chart(
        client: Client, seeded: None, claude_server: StubClaudeServer) -> None:
    _summary_on(client)
    claude_server.reply = NOTHING_SAID
    answer = _trend(client, ROBERT, "1-8")            # a LOINC code no demo result has
    assert "labTrend" not in answer


def test_a_restricted_chart_is_refused_before_anything_is_read(
        client: Client, seeded: None, claude_server: StubClaudeServer) -> None:
    _summary_on(client)
    refused = client("doctor").post(ASK, json={
        "question": "Show the HbA1c trend.", "intent": "lab-trend", "pageType": "chart",
        "patientId": str(RESTRICTED)})
    assert refused.status_code == 403 and _code(refused) == "break-glass-required"
    assert claude_server.requests == []
