"""Per-role AI switches in the clinic's AI settings (D125, D128; ai.yaml AiFeatureSetting.roles and
AiFeatureSettingUpdate.roles): replaceAiSettings stores ``roles`` for ``history-search`` and
``assistant`` and getAiSettings returns them, the feature's default while none are stored.

The storage is Anand's migration 0035 (#514: the ``roles`` column and ``history-search``). The
refusals run on main today; the storing tests are skipped until 0035 is on main. Fresh clinic per
test; synthetic data only."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.ai import settings as ai_settings
from app.modules.ai.repository import PER_ROLE_STORAGE, FeatureState
from app.modules.scheduling.tests.conftest import Practice
from app.modules.scheduling.tests.test_check_in_live import _sql

from .test_ai01_live import _code, _settings

PATH = "/api/v1/ai-settings"
Client = Callable[[str], TestClient]
HISTORY_READY = PER_ROLE_STORAGE and ai_settings.known("history-search") is not None
needs_0035 = pytest.mark.skipif(not HISTORY_READY, reason=(
    "waits for admin.ai_feature_setting.roles and AIFeature history-search (Anand's migration "
    "0035, #514)"))


def _put(client: Client, features: list[dict[str, Any]]) -> Any:
    return _settings(client, {"clinicEnabled": True, "features": features})


# ======================================================================== no database needed
def test_a_per_role_feature_shows_its_stored_roles_or_the_default() -> None:
    from app.db.models.enums import AIFeature
    chart = FeatureState(AIFeature.CHART_SUMMARY, True, roles=("MD",))
    assert ai_settings.roles_of(chart) is None                 # not set per role
    if HISTORY_READY:
        history = AIFeature("history-search")
        assert ai_settings.roles_of(FeatureState(history, True)) == ["APP", "MA", "MD", "RN"]
        assert ai_settings.roles_of(FeatureState(history, True, roles=("RN", "MD"))) == [
            "MD", "RN"]


# =========================================================================== runs on main today
@pytest.mark.db
@pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database")
def test_roles_are_refused_where_they_dont_belong(client: Client, practice: Practice) -> None:
    bads: list[dict[str, Any]] = [
        {"feature": "chart-summary", "enabled": True, "roles": ["MD"]},       # not per role
        {"feature": "history-search", "enabled": True, "roles": ["MD", "XX"]},  # not a role
        {"feature": "history-search", "enabled": True, "roles": ["MD", "MD"]},  # twice
        {"feature": "history-search", "enabled": True, "roles": ["md"]},        # pattern
        {"feature": "assistant", "enabled": True, "roles": ["MD"] * 13},        # over 12
        {"feature": "history-search", "enabled": True, "roles": []},            # empty (#552)
    ]
    for bad in bads:
        refused = _put(client, [bad])
        assert refused.status_code == 422 and _code(refused) == "validation-failed", bad


@pytest.mark.db
@pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database")
def test_a_feature_the_database_doesnt_know_yet_is_refused_and_not_listed(
        client: Client, practice: Practice) -> None:
    unknown = [name for name in ai_settings.PER_ROLE if ai_settings.known(name) is None]
    if not unknown:
        pytest.skip("every per-role feature is in AIFeature")
    listed = {f["feature"] for f in client("adm").get(PATH).json()["features"]}
    for name in unknown:
        assert name not in listed
        refused = _put(client, [{"feature": name, "enabled": True, "roles": ["MD"]}])
        assert refused.status_code == 422 and _code(refused) == "business-rule-violation", name
        assert refused.json()["errors"][0]["pointer"] == "/features/0/feature"


# ================================================================== waits for migration 0035
@pytest.mark.db
@pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database")
@needs_0035
def test_history_search_roles_are_stored_and_read_back(client: Client,
                                                       practice: Practice) -> None:
    first = client("adm").get(PATH)
    history = next(f for f in first.json()["features"] if f["feature"] == "history-search")
    assert history["roles"] == ["APP", "MA", "MD", "RN"]           # never set: the default
    assert all("roles" not in f for f in first.json()["features"]
               if f["feature"] not in ai_settings.PER_ROLE)
    saved = _put(client, [{"feature": "history-search", "enabled": True,
                           "roles": ["MD", "APP"]}])
    assert saved.status_code == 200, saved.text
    assert saved.headers["ETag"] != first.headers["ETag"]
    stored = next(f for f in saved.json()["features"] if f["feature"] == "history-search")
    assert stored["roles"] == ["APP", "MD"] and stored["enabled"] is True
    # Without roles the stored ones are kept.
    kept = _put(client, [{"feature": "history-search", "enabled": False,
                          "reason": "Paused for the clinical advisors' review."}])
    assert kept.status_code == 200, kept.text
    again = next(f for f in kept.json()["features"] if f["feature"] == "history-search")
    assert again["roles"] == ["APP", "MD"] and again["enabled"] is False
    rows = _sql(practice, "SELECT roles FROM admin.ai_feature_setting WHERE tenant_id = :t "
                "AND feature = 'history-search'", t=practice.clinic)
    assert sorted(rows[0][0]) == ["APP", "MD"]
    # A clinician still can't change them.
    tag = client("adm").get(PATH).headers["ETag"]
    assert client("md").put(PATH, json={"clinicEnabled": True, "features": [
        {"feature": "history-search", "enabled": True, "roles": ["MD"]}]},
        headers={"If-Match": tag}).status_code == 403
