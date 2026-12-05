"""History-search translation through the real API on a live database (D125), with a local
stand-in for the Claude API: codes only from our code tables, the model sent the typed text alone,
the translation readable by its requester only, the text never logged or stored, and the
refusals (permission, the per-role switch, the clinic's switch).

The routes (history_api.py) are not mounted on the app yet: core's ``patients:history-search``
permission is stood in for here, as the pre-registration tests stand in for theirs, and the tests
that store a translation wait for AIFeature ``history-search`` (Anand's migration 0037, #514).
Fresh clinic per test, in San Jose's time zone; no patient is read or created. Synthetic data
only."""

from __future__ import annotations

import datetime as dt
import importlib
import json
import logging
import re
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core import permissions, role_features
from app.core.operations import route_problems
from app.core.routing import API_PREFIX
from app.db.models.enums import AIFeature
from app.db.tests.conftest import TEST_DATABASE_URL
from app.db.tests.test_code_search import app_db, loaded  # noqa: F401
from app.modules.ai import history_translation as ht
from app.modules.scheduling.tests.conftest import Practice
from app.modules.scheduling.tests.test_check_in_live import _sql

from .stub_claude_server import StubClaudeServer
from .test_ai01_live import _code, _settings

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"
TRANSLATE = f"{API}/ai/history-search-translations"
PERMISSION = "patients:history-search"
#: D125's roles for the permission, standing in for core's rows until they land.
CLINICAL = ("MD", "APP", "RN", "MA")
TYPED = "patients with type 2 diabetes on amoxicillin seen by Dr. Quillfeather401"
Client = Callable[[str], TestClient]

FEATURE_READY = ht.FEATURE_CODE in {f.value for f in AIFeature}
needs_feature = pytest.mark.skipif(
    not FEATURE_READY,
    reason="AIFeature has no history-search yet (Anand's migration 0037, #514)")


@pytest.fixture
def mounted(ai_app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    """The router on the app, with core's permission row stood in for when it is missing."""
    if not permissions.is_known_permission(PERMISSION):
        monkeypatch.setattr(permissions, "CATALOGUE", permissions.CATALOGUE | {PERMISSION})
        for role in CLINICAL:
            monkeypatch.setitem(permissions.ROLE_PERMISSIONS, role,
                                permissions.ROLE_PERMISSIONS[role] | {PERMISSION})
    role_features.reset_limits()
    module = importlib.import_module("app.modules.ai.history_api")
    ai_app.include_router(module.router, prefix=API_PREFIX)
    yield ai_app
    role_features.reset_limits()


@pytest.fixture
def hs_client(mounted: FastAPI, client: Client) -> Client:
    return client


def _translate(client: Client, user: str, text: str = TYPED) -> Any:
    return client(user).post(TRANSLATE, json={"text": text})


# ======================================================================= runs on main today
def test_the_routes_match_the_contract(mounted: FastAPI) -> None:
    problems = [p for p in route_problems(mounted) if "HistorySearchTranslation" in p]
    assert problems == []


def test_roles_without_the_permission_or_the_switch_are_refused(
        hs_client: Client, monkeypatch: pytest.MonkeyPatch) -> None:
    for user in ("fd", "bil", "adm", "none"):
        denied = _translate(hs_client, user)
        assert denied.status_code == 403 and _code(denied) == "permission-denied", user
        got = hs_client(user).get(f"{TRANSLATE}/{uuid.uuid4()}")
        assert got.status_code == 403 and _code(got) == "permission-denied", user
    # A role that holds the permission but whose switch is off (FD is off by default, D125).
    monkeypatch.setitem(permissions.ROLE_PERMISSIONS, "FD",
                        permissions.ROLE_PERMISSIONS["FD"] | {PERMISSION})
    switched_off = _translate(hs_client, "fd")
    assert switched_off.status_code == 403 and _code(switched_off) == "permission-denied"


def test_the_text_is_checked_before_anything_runs(hs_client: Client) -> None:
    for body in ({"text": "ab"}, {"text": "x" * 301}, {"text": "diabetics", "extra": 1}, {}):
        assert hs_client("md").post(TRANSLATE, json=body).status_code == 422, body


async def test_terms_map_only_to_codes_in_our_tables(loaded: None,  # noqa: F811
                                                     app_db: Any) -> None:  # noqa: F811
    lookup = ht.code_tables(app_db)
    condition = await lookup("icd-10-cm", "type 2 diabetes")
    assert condition is not None and condition.code.startswith("E11")
    # A medication is the ingredient of a prescribable product, never the product.
    assert await lookup("rxnorm-ingredient", "amoxicillin") == ht.CodeHit(
        "723", "amoxicillin")
    assert await lookup("rxnorm-ingredient", "zzzz not a drug") is None
    assert await lookup("icd-10-cm", "zzzz not a condition") is None


# ======================================================= waits for AIFeature history-search
@needs_feature
def test_a_translation_carries_our_codes_and_only_its_requester_reads_it(
        hs_client: Client, practice: Practice, claude_server: StubClaudeServer,
        loaded: None, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
        caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setenv("SHRI_AI_ON_BY_DEFAULT", "true")         # a demo server (D118)
    assert _settings(hs_client, {"clinicEnabled": True}).status_code == 200
    claude_server.reply = json.dumps({
        "conditions": [{"term": "type 2 diabetes", "code": "Z99.89"}],
        "medications": [{"term": "amoxicillin"}],
        "other": ["seen by Dr. Quillfeather401"]})
    with caplog.at_level(logging.DEBUG):
        made = _translate(hs_client, "md")
    assert made.status_code == 202 and made.json()["status"] == "succeeded", made.text
    assert made.json()["kind"] == "ai.history-search-translation"
    # The model was sent the typed text and today's date, nothing else.
    sent = claude_server.requests[-1]
    user_text = json.dumps(sent["messages"])
    assert TYPED in user_text and "Today: " in user_text
    assert str(practice.clinic) not in user_text
    translation_id = made.json()["result"]["id"]
    got = hs_client("md").get(f"{TRANSLATE}/{translation_id}")
    assert got.status_code == 200, got.text
    body = got.json()
    # The model's code is never used: E11 comes from our ICD-10-CM table.
    assert body["filter"]["conditions"][0]["code"].startswith("E11")
    assert body["filter"]["medications"] == [
        {"code": "723", "display": "amoxicillin", "activeOnly": False}]
    assert body["unmapped"] == [{"term": "seen by Dr. Quillfeather401", "kind": "other"}]
    assert body["aiGenerated"] is True and body["generatedBy"]["modelName"]
    # Requester only: a colleague, another clinic, an unknown ID.
    for other in ("rn", "ma", "md-b"):
        assert hs_client(other).get(f"{TRANSLATE}/{translation_id}").status_code == 404, other
    assert hs_client("md").get(f"{TRANSLATE}/{uuid.uuid4()}").status_code == 404
    # The typed text is never logged or stored, not even as a hash.
    assert TYPED not in caplog.text
    rows = _sql(practice, "SELECT r.input_sha256, r.error_message, r.patient_id, s.content::text "
                "FROM admin.ai_request r JOIN admin.ai_suggestion s ON s.ai_request_id = r.id "
                "WHERE s.id = :id", id=translation_id)
    (digest, error, patient, content), = rows
    assert error is None and patient is None and TYPED not in content
    today = re.search(r"Today: ([0-9-]{10})", user_text)
    assert today is not None
    assert digest == ht._record_digest(dt.date.fromisoformat(today.group(1)))


@needs_feature
def test_the_clinics_switch_off_is_feature_disabled(
        hs_client: Client, claude_server: StubClaudeServer,
        monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHRI_AI_ON_BY_DEFAULT", "true")
    assert _settings(hs_client, {"clinicEnabled": False}).status_code == 200
    off = _translate(hs_client, "md")
    assert off.status_code == 409 and _code(off) == "feature-disabled"
    assert off.json()["feature"] == "history-search"
    assert claude_server.requests == []
