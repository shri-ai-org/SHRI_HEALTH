"""Stroke CT analyses (D133, #647 W7, migration 0044) against a live database, as shri_app
through the core's tenant session: an analysis is of one study and that study's patient; it
moves forward only, and a finished one keeps its result; a result carries its model and the
volumes for its kind, a failure its reason; the research-use notice is acknowledged once, with
who and when, on a result only; the study, patient, kind and requester never change; nothing is
deleted; no other role reads the table; one clinic never sees another's; and
`imaging-analysis` is an AI feature a clinic can switch. Every study and result is synthetic.
"""
from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.core.db import Database
from app.db.errors import db_error_detail
from app.db.tests.conftest import SERVICE_ROLES, SKIP_WITHOUT_DATABASE, make_tenant
from app.db.tests.test_fhir_store import _create, _rows, clinic, database, session
from app.db.tests.test_imaging_studies import _file, _import, _study, chart

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["chart", "clinic", "database"]   # fixtures, used by name

CHECK, RAISED, PRIVILEGE, FOREIGN_KEY = "23514", "P0001", "42501", "23503"
BLEED_RESULT = ("status = 'succeeded', completed_at = now(), model_name = 'Synthetic bleed "
                "model', model_version = '1.0', model_license = 'Apache-2.0', "
                "runtime_seconds = 41, bleed_volume_ml = 12.5, overlay_series_uid = '2.25.1'")


async def _sql(database: Database, chart: dict[str, Any], sql: str, **params: Any) -> Any:
    """One statement as shri_app in the chart's clinic and user, committed."""
    async with session(database, chart) as s:
        result = await s.execute(text(sql), params)
        rows = result.all() if result.returns_rows else None  # type: ignore[attr-defined]
        await s.commit()
        return rows


async def _refused(database: Database, chart: dict[str, Any], sql: str, **params: Any
                   ) -> tuple[str | None, str | None]:
    """The SQLSTATE and constraint a statement as shri_app is refused with."""
    with pytest.raises(DBAPIError) as caught:
        await _sql(database, chart, sql, **params)
    detail = db_error_detail(caught.value)
    # asyncpg keeps the constraint on the driver's own exception, under the adapter's.
    cause = getattr(caught.value.orig, "__cause__", None)
    return detail.sqlstate, detail.constraint or getattr(cause, "constraint_name", None)


async def _study_of(database: Database, chart: dict[str, Any], admin_engine: Engine
                    ) -> tuple[uuid.UUID, uuid.UUID]:
    patient = await _create(database, chart)
    study = await _import(database, chart, _study(chart, patient.id,
                                                  [_file(admin_engine, chart["tenant"])]))
    return patient.id, study.id


async def _queue(database: Database, chart: dict[str, Any], patient: uuid.UUID,
                 study: uuid.UUID, kind: str = "bleed") -> uuid.UUID:
    rows = await _sql(database, chart, "INSERT INTO admin.imaging_analysis (id, tenant_id, "
                      "imaging_study_id, patient_id, kind, requested_by_user_id, operation_id) "
                      "VALUES (gen_random_uuid(), :t, :s, :p, :k, :u, gen_random_uuid()) "
                      "RETURNING id",
                      t=chart["tenant"], s=study, p=patient, k=kind, u=chart["user"])
    return rows[0][0]  # type: ignore[no-any-return]


def _update(analysis: uuid.UUID, change: str) -> str:
    return f"UPDATE admin.imaging_analysis SET {change} WHERE id = '{analysis}'"  # noqa: S608


# ====================================================================== the job
async def test_a_bleed_analysis_runs_forward_and_keeps_its_result(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    analysis = await _queue(database, chart, patient, study)
    row = _rows(admin_engine, "SELECT status, precomputed, created_at FROM "
                "admin.imaging_analysis WHERE id = :i", i=analysis)[0]
    assert (row.status, row.precomputed) == ("queued", False) and row.created_at is not None

    await _sql(database, chart, _update(analysis, "status = 'running'"))
    assert await _refused(database, chart, _update(analysis, "status = 'queued'")) == (
        RAISED, "imaging_analysis_forward_only")
    # A result needs its model, its finish time and the bleed volume, and nothing of perfusion.
    for wrong, constraint in (
            ("status = 'succeeded', completed_at = now(), bleed_volume_ml = 1",
             "ck_imaging_analysis_succeeded_has_model"),
            (BLEED_RESULT.replace("bleed_volume_ml = 12.5", "core_volume_ml = 3"),
             "ck_imaging_analysis_findings_by_kind"),
            (BLEED_RESULT.replace("12.5", "5001"), "ck_imaging_analysis_volumes"),
            ("bleed_volume_ml = 4", "ck_imaging_analysis_findings_by_kind")):
        assert await _refused(database, chart, _update(analysis, wrong)) == (CHECK, constraint)
    await _sql(database, chart, _update(analysis, BLEED_RESULT))
    for change in ("status = 'failed', failure_reason = 'Late', model_name = NULL, "
                   "model_version = NULL, model_license = NULL, bleed_volume_ml = NULL, "
                   "overlay_series_uid = NULL, runtime_seconds = NULL",
                   "bleed_volume_ml = 13", "precomputed = true"):
        assert await _refused(database, chart, _update(analysis, change)) == (
            RAISED, "imaging_analysis_final")


async def test_a_perfusion_result_has_both_volumes_and_a_failure_its_reason(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    perfusion = await _queue(database, chart, patient, study, "perfusion")
    result = ("status = 'succeeded', completed_at = now(), model_name = 'Synthetic perfusion', "
              "model_version = '2', model_license = 'MIT', core_volume_ml = 8, "
              "at_risk_volume_ml = 40")
    assert await _refused(database, chart, _update(perfusion, result.replace(
        ", at_risk_volume_ml = 40", ""))) == (CHECK, "ck_imaging_analysis_findings_by_kind")
    await _sql(database, chart, _update(perfusion, result + ", precomputed = true"))

    failed = await _queue(database, chart, patient, study)
    for wrong, constraint in (
            ("status = 'failed', completed_at = now()", "ck_imaging_analysis_failed_has_reason"),
            ("status = 'failed', completed_at = now(), failure_reason = '  '",
             "ck_imaging_analysis_failure_reason_given"),
            ("status = 'failed', failure_reason = 'No model'",
             "ck_imaging_analysis_completed_when_final")):
        assert await _refused(database, chart, _update(failed, wrong)) == (CHECK, constraint)
    await _sql(database, chart, _update(
        failed, "status = 'failed', completed_at = now(), failure_reason = 'The study has no "
                "CT perfusion series'"))
    # Nothing to acknowledge on a failure.
    assert await _refused(database, chart, _update(
        failed, f"acknowledged_at = now(), acknowledged_by_user_id = '{chart['user']}'")) == (
        CHECK, "ck_imaging_analysis_acknowledged_result_only")


async def test_the_research_use_notice_is_acknowledged_once_with_who(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    analysis = await _queue(database, chart, patient, study)
    await _sql(database, chart, _update(analysis, BLEED_RESULT))
    assert await _refused(database, chart, _update(analysis, "acknowledged_at = now()")) == (
        CHECK, "ck_imaging_analysis_acknowledged_with_who")
    acknowledge = f"acknowledged_at = now(), acknowledged_by_user_id = '{chart['user']}'"
    await _sql(database, chart, _update(analysis, acknowledge))
    assert await _refused(database, chart, _update(analysis, acknowledge)) == (
        RAISED, "imaging_analysis_final")


# ====================================================================== what it is about
async def test_an_analysis_is_of_its_studys_patient_and_never_moves(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    other = await _create(database, chart)
    state, _ = await _refused(
        database, chart, "INSERT INTO admin.imaging_analysis (id, tenant_id, imaging_study_id, "
        "patient_id, kind, requested_by_user_id, operation_id) VALUES (gen_random_uuid(), :t, "
        ":s, :p, 'bleed', :u, gen_random_uuid())", t=chart["tenant"], s=study, p=other.id,
        u=chart["user"])
    assert state == FOREIGN_KEY                                  # the same-patient key
    analysis = await _queue(database, chart, patient, study)
    for change in ("kind = 'perfusion'", f"patient_id = '{other.id}'",
                   "requested_by_user_id = NULL", "operation_id = gen_random_uuid()",
                   "created_at = now()"):
        state, _ = await _refused(database, chart, _update(analysis, change))
        assert state == PRIVILEGE, change                         # shri_app can't name them
    state, _ = await _refused(database, chart, "DELETE FROM admin.imaging_analysis "
                              "WHERE id = :i", i=analysis)
    assert state == PRIVILEGE


def test_no_other_role_reads_an_analysis(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        for role in SERVICE_ROLES:
            for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                granted = c.execute(text("SELECT has_table_privilege(:r, "
                                         "'admin.imaging_analysis', :p)"),
                                    {"r": role, "p": priv}).scalar_one()
                if role != "shri_app" or priv == "DELETE":
                    assert granted is False, (role, priv)
                elif priv != "UPDATE":                          # UPDATE is column-limited
                    assert granted is True, (role, priv)


async def test_one_clinic_never_sees_anothers_analyses(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    await _queue(database, chart, patient, study)
    other = {**chart, "tenant": make_tenant(admin_engine)}
    assert await _sql(database, other, "SELECT id FROM admin.imaging_analysis") == []


async def test_imaging_analysis_is_an_ai_feature_a_clinic_can_switch(
        database: Database, chart: dict[str, Any]) -> None:
    await _sql(database, chart, "INSERT INTO admin.ai_feature_setting (id, tenant_id, feature, "
               "is_enabled) VALUES (gen_random_uuid(), :t, 'imaging-analysis', true)",
               t=chart["tenant"])


async def test_a_precomputed_result_is_one_per_study_and_kind_and_read_only(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    """The seed (as the owner) loads it; the API only reads it (D133)."""
    patient, study = await _study_of(database, chart, admin_engine)
    insert = ("INSERT INTO admin.imaging_analysis_precomputed (id, tenant_id, imaging_study_id, "
              "patient_id, kind, model_name, model_version, model_license, bleed_volume_ml) "
              "VALUES (gen_random_uuid(), :t, :s, :p, 'bleed', 'Synthetic bleed model', '1.0', "
              "'Apache-2.0', :v)")
    with admin_engine.begin() as c:
        c.execute(text(insert), {"t": chart["tenant"], "s": study, "p": patient, "v": 12.5})
    with pytest.raises(DBAPIError):                                 # one per study and kind
        with admin_engine.begin() as c:
            c.execute(text(insert), {"t": chart["tenant"], "s": study, "p": patient, "v": 13})
    rows = await _sql(database, chart, "SELECT kind, bleed_volume_ml FROM "
                      "admin.imaging_analysis_precomputed WHERE imaging_study_id = :s", s=study)
    assert [tuple(r) for r in rows] == [("bleed", 12.5)]
    state, _ = await _refused(database, chart, "UPDATE admin.imaging_analysis_precomputed "
                              "SET bleed_volume_ml = 1 WHERE imaging_study_id = :s", s=study)
    assert state == PRIVILEGE
