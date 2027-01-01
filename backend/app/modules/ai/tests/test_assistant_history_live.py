"""History search in the assistant bubble (D125, D128) through the real API on the demo seed's
clinic: the bubble's `history-search` intent runs #505's translation and #549's database search
under the search bar's own rules, and answers with the criteria understood (the editable chips,
with the honest "can't search by ... yet" terms) and the patients found. A role without
`patients:history-search` gets a plain "not for your role" line; nothing searchable searches
nothing. A local stand-in answers for the Claude API. Synthetic data only (Anand's seed)."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core import role_features
from app.core.deps import CLINIC_A, DEV_USERS, FACILITY_A, CurrentUser
from app.db.models import systems
from app.db.models.enums import AIFeature
from app.db.seed import demo
from app.db.seed.starter import sid
from app.db.tests.conftest import TEST_DATABASE_URL
from app.db.tests.test_code_search import app_db, loaded  # noqa: F401
from app.db.tests.test_seed import migrator_engine  # noqa: F401

from .stub_claude_server import StubClaudeServer
from .test_ai01_live import _settings
from .test_rule_lines_live import API, ROBERT, Client, _ask, ai_on, seeded  # noqa: F401

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
    pytest.mark.skipif("history-search" not in {f.value for f in AIFeature},
                       reason="AIFeature has no history-search"),
]

ASK, ANSWERS = f"{API}/ai/assistant-questions", f"{API}/ai/assistant-answers"


@pytest.fixture
def users() -> dict[str, CurrentUser]:
    """The seed's demo doctor, the dev front desk (no history search) and the administrator."""
    return {"doctor": CurrentUser(id=sid(demo.DEMO_USER, 3), organization_id=CLINIC_A,
                                  roles=frozenset({"MD"}), facility_ids=frozenset({FACILITY_A}),
                                  display_name="Test MD"),
            "fd": DEV_USERS["fd"], "adm": DEV_USERS["adm"]}


@pytest.fixture(autouse=True)
def fresh_limits() -> Any:
    role_features.reset_limits()
    yield
    role_features.reset_limits()


@pytest.fixture
def hba1c(migrator_engine: Engine) -> None:  # noqa: F811
    """HbA1c in the code table: nothing else here loads LOINC, so this file passes on its own."""
    with migrator_engine.begin() as db:
        db.execute(text(
            "INSERT INTO admin.concept (id, code_system_id, code, display, is_active) "
            "SELECT gen_random_uuid(), id, '4548-4', "
            "'Hemoglobin A1c/Hemoglobin.total in Blood', true "
            "FROM admin.code_system WHERE uri = :u "
            "ON CONFLICT (code_system_id, code) DO NOTHING"), {"u": systems.LOINC})


def _history(client: Client, user: str, question: str) -> dict[str, Any]:
    return _ask(client, user, ASK, ANSWERS, {"question": question, "intent": "history-search"})


@pytest.mark.usefixtures("seeded", "loaded")
def test_the_doctor_finds_robert_with_chips_and_the_honest_line(
        client: Client, claude_server: StubClaudeServer) -> None:
    claude_server.reply = json.dumps({"conditions": [{"term": "type 2 diabetes"}],
                                      "other": ["seen by Dr. Quillfeather401"]})
    answer = _history(client, "doctor", "diabetics seen by Dr. Quillfeather401")
    kinds = [b["type"] for b in answer["blocks"]]
    assert kinds == ["criteria", "text", "patients"], answer
    criteria = answer["blocks"][0]
    assert [c["code"][:3] for c in criteria["filter"]["conditions"]] == ["E11"]
    assert [u["kind"] for u in criteria["unmapped"]] == ["other"]
    assert criteria["unmapped"][0]["term"].startswith("seen by Dr. Quillfeather401")
    cards = answer["blocks"][2]["patients"]
    assert str(ROBERT) in {c["patientId"] for c in cards}
    assert all("_patient" not in c for c in cards)              # the private key never leaves
    # The text says how many matched, and what could not be applied.
    assert "match" in answer["blocks"][1]["text"]
    assert "Not applied: seen by Dr. Quillfeather401" in answer["blocks"][1]["text"]
    sent = json.dumps(claude_server.requests[-1]["messages"])
    assert "diabetics seen by Dr. Quillfeather401" in sent and str(ROBERT) not in sent


@pytest.mark.usefixtures("seeded", "loaded", "hba1c")
def test_a_question_the_rules_read_fully_needs_no_model(
        client: Client, claude_server: StubClaudeServer) -> None:
    """#635 0.1: typos and shorthand, read by the reviewed rules; nothing goes to the model."""
    before = len(claude_server.requests)
    answer = _history(client, "doctor", "which patients have uncontroled diabeties")
    assert len(claude_server.requests) == before
    criteria = answer["blocks"][0]
    assert criteria["type"] == "criteria" and criteria["unmapped"] == []
    assert [c["code"] for c in criteria["filter"]["conditions"]] == ["E11"]
    assert [(x["code"], x["comparator"], x["value"], x.get("latestOnly"))
            for x in criteria["filter"]["labs"]] == [("4548-4", "ge", "9", True)]
    assert answer["blocks"][1]["type"] == "text"
    assert answer["blocks"][-1]["type"] in ("patients", "list")   # cards, or questions to try


@pytest.mark.usefixtures("seeded", "loaded")
def test_nothing_searchable_says_so_and_offers_questions(
        client: Client, claude_server: StubClaudeServer) -> None:
    claude_server.reply = json.dumps({"other": ["missed appointments"]})
    answer = _history(client, "doctor", "missed appointments")
    # Never an empty criteria block (the screen's dead end): a line and questions that work.
    assert [b["type"] for b in answer["blocks"]] == ["text", "list"]
    assert "missed appointments" in answer["blocks"][0]["text"]
    assert 2 <= len(answer["blocks"][1]["items"]) <= 3


@pytest.mark.usefixtures("seeded")
def test_the_front_desk_has_no_bubble_and_no_search(
        client: Client, claude_server: StubClaudeServer) -> None:
    """The bubble is off for the front desk by default (core's `assistant` switch, D128): 403,
    whatever the intent, and nothing reaches the model."""
    before = len(claude_server.requests)
    for intent in ("history-search", "summarize-my-day"):
        refused = client("fd").post(ASK, json={"question": "diabetics", "intent": intent})
        assert refused.status_code == 403, refused.text
        assert refused.json()["code"] == "permission-denied"
    assert len(claude_server.requests) == before


@pytest.mark.usefixtures("seeded")
def test_a_role_the_clinic_left_out_gets_the_plain_line_and_no_search(
        client: Client, claude_server: StubClaudeServer, users: dict[str, CurrentUser]) -> None:
    """Thulasi's review of #580: the admin saves history search for APP, MA and RN only, so the
    doctor (MD) gets "off for your role", no patients and no translation, through core's stored
    switches (#594). The clinical roles are saved back after (D130)."""
    saved = _settings(client, {"clinicEnabled": True, "features": [
        {"feature": "history-search", "enabled": True, "roles": ["APP", "MA", "RN"]}]})
    assert saved.status_code == 200, saved.text
    try:
        before = len(claude_server.requests)
        answer = _history(client, "doctor", "diabetics")
        assert answer["blocks"] == []
        assert "history search (off for your role)" in answer["unavailable"]
        assert len(claude_server.requests) == before
    finally:
        back = _settings(client, {"clinicEnabled": True, "features": [
            {"feature": "history-search", "enabled": True,
             "roles": ["MD", "APP", "RN", "MA"]}]})
        assert back.status_code == 200, back.text


@pytest.mark.usefixtures("seeded")
def test_the_thirty_first_search_in_an_hour_waits(
        client: Client, claude_server: StubClaudeServer, users: dict[str, CurrentUser]) -> None:
    """Thulasi's review of #580: D125's 30 history searches an hour per user count the bubble's
    too. With the hour's searches used, the next says when it can run again (the clinic's time
    from Retry-After, 11 Dec), with no patients and no translation."""
    doctor = users["doctor"]
    limit = role_features.HOURLY_LIMITS["history-search"]
    for _ in range(limit):
        assert asyncio.run(role_features._limits.hit(
            "feature:history-search", str(doctor.id), limit, role_features.HOUR)) is None
    before = len(claude_server.requests)
    answer = _history(client, "doctor", "diabetics")
    assert answer["blocks"] == []
    waits = [u for u in answer["unavailable"]
             if u.startswith("history search (the hourly limit is reached: try again at ")]
    assert len(waits) == 1 and re.search(r"at \d{1,2}:\d{2} [AP]M\)$", waits[0]), answer
    # The limit itself (30) is never named; the time it names may contain 30 (6:30 AM).
    assert "30" not in re.sub(r"\d{1,2}:\d{2} [AP]M", "", waits[0])
    assert len(claude_server.requests) == before
