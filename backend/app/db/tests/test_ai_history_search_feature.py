"""Migration 0035: the AI feature ``history-search`` and the per-role switch (D125, #504). As
shri_app, a clinic's history-search setting stores and reads its roles, an unknown role is
refused, and a history-search ai_request is accepted; an unknown feature still is not. The role
list is core's ROLE_PERMISSIONS. Synthetic data only."""
from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.permissions import ROLE_PERMISSIONS
from app.db.models.enums import AIFeature
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

FEATURE_CHECKS = ("ck_ai_feature_setting_feature_codes", "ck_ai_request_feature_codes",
                  "ck_prompt_template_feature_codes", "ck_ai_suggestion_feature_codes")
ROLES_CHECK = "ck_ai_feature_setting_roles_codes"
INSERT_SETTING = ("INSERT INTO admin.ai_feature_setting (id, tenant_id, feature, is_enabled, "
                  "roles) VALUES (gen_random_uuid(), :t, :f, true, :r) RETURNING id")


def _refused(db: Session, sql: str, params: dict[str, Any], constraint: str) -> None:
    sp = db.begin_nested()
    with pytest.raises(IntegrityError) as caught:
        db.execute(text(sql), params)
    sp.rollback()
    assert caught.value.orig is not None
    assert caught.value.orig.diag.constraint_name == constraint    # type: ignore[attr-defined]


def _check(admin_engine: Engine, name: str) -> str:
    with admin_engine.connect() as c:
        definition: str = c.execute(text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :n"),
            {"n": name}).scalar_one()
    return definition


def test_every_feature_check_takes_history_search_and_assistant(admin_engine: Engine) -> None:
    assert AIFeature("history-search") is AIFeature.HISTORY_SEARCH
    assert AIFeature("assistant") is AIFeature.ASSISTANT              # D128, #508
    for name in FEATURE_CHECKS:
        definition = _check(admin_engine, name)
        for feature in AIFeature:
            assert f"'{feature.value}'" in definition, (name, feature)


def test_the_roles_check_is_exactly_cores_role_codes(admin_engine: Engine) -> None:
    """A new role in core's ROLE_PERMISSIONS fails here until a migration adds it to the
    check, as tests/test_staff_roles.py does for admin.role."""
    definition = _check(admin_engine, ROLES_CHECK)
    listed = set(definition.split("ARRAY[", 1)[1].split("]", 1)[0].replace(
        "::character varying", "").replace("'", "").replace(" ", "").split(","))
    assert listed == set(ROLE_PERMISSIONS)


def test_the_api_role_sets_and_reads_a_features_roles(db: Session) -> None:
    t = db.info["tenant_id"]
    assert db.execute(text("SELECT current_user")).scalar() == "shri_app"
    setting = db.execute(text(INSERT_SETTING),
                         {"t": t, "f": "history-search", "r": ["MD", "APP", "RN", "MA"]}).scalar()
    assert db.execute(text("SELECT roles FROM admin.ai_feature_setting WHERE id = :i"),
                      {"i": setting}).scalar() == ["MD", "APP", "RN", "MA"]
    db.execute(text("UPDATE admin.ai_feature_setting SET roles = :r WHERE id = :i"),
               {"r": ["MD", "APP"], "i": setting})
    assert db.execute(text("SELECT roles FROM admin.ai_feature_setting WHERE id = :i"),
                      {"i": setting}).scalar() == ["MD", "APP"]
    # The assistant's role switch (D128): the admin may turn it on for FD as well.
    bubble = db.execute(text(INSERT_SETTING),
                        {"t": t, "f": "assistant", "r": ["MD", "APP", "RN", "MA", "FD"]}).scalar()
    assert db.execute(text("SELECT roles FROM admin.ai_feature_setting WHERE id = :i"),
                      {"i": bubble}).scalar() == ["MD", "APP", "RN", "MA", "FD"]
    # A feature not set per role stores an empty list by default.
    db.execute(text("INSERT INTO admin.ai_feature_setting (id, tenant_id, feature, is_enabled) "
                    "VALUES (gen_random_uuid(), :t, 'chart-summary', true)"),
               {"t": t})
    assert db.execute(text("SELECT roles FROM admin.ai_feature_setting "
                           "WHERE feature = 'chart-summary'")).scalar() == []


def test_an_unknown_role_is_refused(db: Session) -> None:
    t = db.info["tenant_id"]
    _refused(db, INSERT_SETTING, {"t": t, "f": "history-search", "r": ["MD", "PAT"]},
             ROLES_CHECK)
    _refused(db, INSERT_SETTING, {"t": t, "f": "history-search", "r": ["md"]}, ROLES_CHECK)
    setting = db.execute(text(INSERT_SETTING), {"t": t, "f": "history-search", "r": []}).scalar()
    _refused(db, "UPDATE admin.ai_feature_setting SET roles = :r WHERE id = :i",
             {"r": ["NURSE"], "i": setting}, ROLES_CHECK)


def test_a_history_search_ai_request_is_accepted(db: Session) -> None:
    insert = ("INSERT INTO admin.ai_request (id, tenant_id, feature, status, pipeline_version) "
              "VALUES (gen_random_uuid(), :t, :f, 'completed', 'test-1') RETURNING feature")
    t = db.info["tenant_id"]
    assert db.execute(text(insert), {"t": t, "f": "history-search"}).scalar() == "history-search"
    assert db.execute(text(insert), {"t": t, "f": "assistant"}).scalar() == "assistant"
    _refused(db, insert, {"t": t, "f": "cohort-search"}, "ck_ai_request_feature_codes")
    _refused(db, INSERT_SETTING, {"t": t, "f": "cohort-search", "r": []},
             "ck_ai_feature_setting_feature_codes")
