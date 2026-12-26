"""The flowsheet's AI trend summary against a live database, as shri_app, with a stub Claude
server (#635 W8): verified scores only, the server's own numbers, one model call until a verified
entry changes, the switch and who may ask. Synthetic data only."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest

from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.encounters.tests.test_flowsheets_api import fix, nihss
from app.modules.encounters.tests.test_flowsheets_live import _post, _save, _started_an_hour_ago
from app.modules.encounters.tests.test_rooming_live import _visit
from app.modules.scheduling.tests.conftest import Practice

from .stub_claude_server import StubClaudeServer
from .test_ai02_live import _summary_on

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]
API = "/api/v1"


def _ask(client: Any, visit: str, who: str = "md") -> Any:
    return client(who).post(f"{API}/ai/flowsheet-summaries", json={"encounterId": visit})


def test_a_trend_from_verified_scores_only(client: Any, practice: Practice,
                                           claude_server: StubClaudeServer) -> None:
    _summary_on(client)
    visit = _visit(client, practice)
    start = _started_an_hour_ago(practice, visit)
    _save(client, "rn", visit, nihss(14, start))
    second = _save(client, "rn", visit, nihss(9, start + timedelta(minutes=20)))
    _save(client, "ma", visit, nihss(20, start + timedelta(minutes=30)))  # pending: never sent
    claude_server.reply = json.dumps({"sentences": ["NIHSS improved from {S1} to {S2}."]})
    asked = _ask(client, visit)
    assert asked.status_code == 202 and asked.json()["status"] == "succeeded", asked.text
    sent = json.dumps(claude_server.requests[-1])
    assert "NIHSS 14" in sent and "NIHSS 9" in sent and "NIHSS 20" not in sent
    assert "Lindgren" not in sent and "Kaia" not in sent
    made = client("md").get(f"{API}/ai/flowsheet-summaries/{asked.json()['result']['id']}")
    assert made.status_code == 200, made.text
    body = made.json()
    assert body["label"] == "AI summary — research use only" and body["aiGenerated"] is True
    statement, = body["statements"]
    assert statement["text"].startswith("NIHSS improved from 14 at ")
    assert [(r["total"], r["verification"]) for r in statement["readings"]] == [
        (14, "verified"), (9, "verified")]
    assert statement["readings"][1]["entryId"] == second["id"]

    calls = len(claude_server.requests)
    again = _ask(client, visit)  # nothing verified since: the same summary, no model call
    assert again.json()["result"]["id"] == body["id"] and len(claude_server.requests) == calls
    fixed = _post(client, "rn", f"/flowsheet-entries/{second['id']}/correct",
                  fix(10, start + timedelta(minutes=20)), second["version"])
    assert fixed.status_code == 201, fixed.text
    fresh = _ask(client, visit)
    assert fresh.json()["result"]["id"] != body["id"] and len(claude_server.requests) == calls + 1


def test_what_the_model_must_not_say(client: Any, practice: Practice,
                                     claude_server: StubClaudeServer) -> None:
    _summary_on(client)
    visit = _visit(client, practice)
    start = _started_an_hour_ago(practice, visit)
    _save(client, "rn", visit, nihss(14, start))
    _save(client, "rn", visit, nihss(9, start + timedelta(minutes=20)))
    for said in ("NIHSS improved from {S1} to {S2} after thrombolysis.",
                 "NIHSS worsened from {S1} to {S2}.", "NIHSS improved from 14 to 9."):
        claude_server.reply = json.dumps({"sentences": [said]})
        asked = _ask(client, visit).json()
        assert asked["status"] == "failed", said
        assert "ai-output-rejected" in json.dumps(asked["error"])


def test_the_switch_and_who_may_ask(client: Any, practice: Practice,
                                    claude_server: StubClaudeServer) -> None:
    visit = _visit(client, practice)
    off = _ask(client, visit)
    assert off.status_code == 409 and off.json()["code"] == "feature-disabled"
    _summary_on(client)
    for who in ("ma", "rn", "fd", "bil", "adm"):
        assert _ask(client, visit, who).status_code == 403, who
    assert claude_server.requests == []
