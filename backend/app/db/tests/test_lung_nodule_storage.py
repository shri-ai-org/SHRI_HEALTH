"""Brain MRI lesion and chest CT lung nodule results (D137, D144; Vimal's #917; migration 0059)
against a live database: `ischemic` and `lung` join the imaging analysis kinds on both tables;
each kind has its own findings and none of the others' (ischemic the lesion volume, lung the
nodule count and the nodules), and a not-succeeded analysis none; the nodules are the
contract's LungNodule array, checked in the database; a lung analysis is always precomputed;
a finished one keeps its new findings; shri_app may write the new result columns of an
analysis and nothing of a precomputed result, and no other role gains anything; the downgrade
refuses while a result of the new kinds exists, and otherwise round-trips. Every study and
result is synthetic.
"""
from __future__ import annotations

import importlib.util
import json
import uuid
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.core.db import Database
from app.db.tests.conftest import SERVICE_ROLES, SKIP_WITHOUT_DATABASE
from app.db.tests.test_fhir_store import clinic, database
from app.db.tests.test_imaging_analyses import (
    CHECK,
    RAISED,
    _queue,
    _refused,
    _sql,
    _study_of,
    _update,
)
from app.db.tests.test_imaging_studies import chart
from app.db.tools.server_check import PINNED_SEARCH_PATH

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["chart", "clinic", "database"]   # fixtures, used by name

MIGRATION = Path(__file__).resolve().parents[1] / "alembic/versions/0059_lung_nodule_storage.py"
NEW_COLUMNS = ("lesion_volume_ml", "nodule_count", "nodules")
MODEL = ("status = 'succeeded', completed_at = now(), model_name = 'Synthetic model', "
         "model_version = '1', model_license = 'Apache-2.0'")


def _nodules(n: int) -> list[dict[str, Any]]:
    """n synthetic nodules, largest first."""
    return [{"number": i + 1, "diameterMm": 30 - i, "volumeMl": round(2 - i * 0.05, 2)}
            for i in range(n)]


def _lung(count: int, nodules: Any) -> str:
    value = "NULL" if nodules is None else "'" + json.dumps(nodules) + "'::jsonb"
    return f"{MODEL}, nodule_count = {count}, nodules = {value}"


async def _queue_lung(database: Database, chart: dict[str, Any], patient: uuid.UUID,
                      study: uuid.UUID) -> uuid.UUID:
    rows = await _sql(database, chart, "INSERT INTO admin.imaging_analysis (id, tenant_id, "
                      "imaging_study_id, patient_id, kind, precomputed, requested_by_user_id, "
                      "operation_id) VALUES (gen_random_uuid(), :t, :s, :p, 'lung', true, :u, "
                      "gen_random_uuid()) RETURNING id",
                      t=chart["tenant"], s=study, p=patient, u=chart["user"])
    return rows[0][0]  # type: ignore[no-any-return]


# ====================================================================== lung
async def test_a_lung_analysis_is_always_precomputed(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    assert await _refused(database, chart, "INSERT INTO admin.imaging_analysis (id, tenant_id, "
                          "imaging_study_id, patient_id, kind, requested_by_user_id, "
                          "operation_id) VALUES (gen_random_uuid(), :t, :s, :p, 'lung', :u, "
                          "gen_random_uuid())", t=chart["tenant"], s=study, p=patient,
                          u=chart["user"]) == (CHECK, "ck_imaging_analysis_lung_precomputed")
    analysis = await _queue_lung(database, chart, patient, study)
    assert await _refused(database, chart, _update(analysis, "precomputed = false")) == (
        CHECK, "ck_imaging_analysis_lung_precomputed")
    # Other kinds may be either, as before (0045).
    other = await _queue(database, chart, patient, study, "ischemic")
    await _sql(database, chart, _update(other, "precomputed = true"))


async def test_a_lung_result_has_its_count_and_nodules_and_nothing_else(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    analysis = await _queue_lung(database, chart, patient, study)
    findings = "ck_imaging_analysis_findings_by_kind"
    # Nothing before it succeeds.
    assert await _refused(database, chart, _update(
        analysis, f"nodule_count = 1, nodules = '{json.dumps(_nodules(1))}'")) == (CHECK, findings)
    # (CHECKs run in name order, so findings_by_kind speaks before nodules_valid.)
    for wrong in (_lung(2, None),                                   # the nodules missing
                  f"{MODEL}, nodules = '[]'::jsonb",                # the count missing
                  _lung(2, _nodules(2)) + ", bleed_volume_ml = 1",
                  _lung(2, _nodules(2)) + ", core_volume_ml = 1, at_risk_volume_ml = 2",
                  _lung(2, _nodules(2)) + ", lesion_volume_ml = 1"):
        assert await _refused(database, chart, _update(analysis, wrong)) == (
            CHECK, findings), wrong
    await _sql(database, chart, _update(analysis, _lung(25, _nodules(20))
                                        + ", overlay_series_uid = '2.25.7'"))
    rows = await _sql(database, chart, "SELECT nodule_count, nodules FROM "
                      "admin.imaging_analysis WHERE id = :i", i=analysis)
    assert rows[0].nodule_count == 25 and rows[0].nodules == _nodules(20)
    # A finished analysis keeps its findings.
    for change in ("nodule_count = 26", f"nodules = '{json.dumps(_nodules(19))}'"):
        assert await _refused(database, chart, _update(analysis, change)) == (
            RAISED, "imaging_analysis_final")


async def test_nothing_outlined_is_a_count_of_zero_and_an_empty_array(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    analysis = await _queue_lung(database, chart, patient, study)
    assert await _refused(database, chart, _update(analysis, _lung(0, _nodules(1)))) == (
        CHECK, "ck_imaging_analysis_nodules_valid")
    await _sql(database, chart, _update(analysis, _lung(0, [])))


# ====================================================================== ischemic
async def test_an_ischemic_result_has_only_its_lesion_volume(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    analysis = await _queue(database, chart, patient, study, "ischemic")
    findings = "ck_imaging_analysis_findings_by_kind"
    for wrong, constraint in (
            ("lesion_volume_ml = 3", findings),                       # not succeeded yet
            (MODEL, findings),                                        # no lesion volume
            (f"{MODEL}, lesion_volume_ml = 5001", "ck_imaging_analysis_lesion_volume"),
            (f"{MODEL}, lesion_volume_ml = -1", "ck_imaging_analysis_lesion_volume"),
            (f"{MODEL}, lesion_volume_ml = 3, bleed_volume_ml = 1", findings),
            (f"{MODEL}, lesion_volume_ml = 3, core_volume_ml = 1, at_risk_volume_ml = 2",
             findings),
            (f"{MODEL}, lesion_volume_ml = 3, nodule_count = 0, nodules = '[]'", findings)):
        assert await _refused(database, chart, _update(analysis, wrong)) == (CHECK, constraint)
    await _sql(database, chart, _update(analysis, f"{MODEL}, lesion_volume_ml = 14.25"))
    assert await _refused(database, chart, _update(analysis, "lesion_volume_ml = 15")) == (
        RAISED, "imaging_analysis_final")


async def test_bleed_and_perfusion_take_none_of_the_new_findings(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    bleed = await _queue(database, chart, patient, study, "bleed")
    perfusion = await _queue(database, chart, patient, study, "perfusion")
    findings = (CHECK, "ck_imaging_analysis_findings_by_kind")
    for extra in (", lesion_volume_ml = 1", ", nodule_count = 0, nodules = '[]'"):
        assert await _refused(database, chart, _update(
            bleed, f"{MODEL}, bleed_volume_ml = 2{extra}")) == findings
        assert await _refused(database, chart, _update(
            perfusion, f"{MODEL}, core_volume_ml = 1, at_risk_volume_ml = 2{extra}")) == findings
    await _sql(database, chart, _update(bleed, f"{MODEL}, bleed_volume_ml = 2"))
    await _sql(database, chart, _update(perfusion,
                                        f"{MODEL}, core_volume_ml = 1, at_risk_volume_ml = 2"))


async def test_a_failed_analysis_has_no_findings_of_any_kind(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    lung = await _queue_lung(database, chart, patient, study)
    ischemic = await _queue(database, chart, patient, study, "ischemic")
    failed = "status = 'failed', completed_at = now(), failure_reason = 'No usable series'"
    findings = (CHECK, "ck_imaging_analysis_findings_by_kind")
    assert await _refused(database, chart, _update(
        lung, f"{failed}, nodule_count = 0, nodules = '[]'")) == findings
    assert await _refused(database, chart, _update(
        ischemic, f"{failed}, lesion_volume_ml = 1")) == findings
    await _sql(database, chart, _update(lung, failed))
    await _sql(database, chart, _update(ischemic, failed))


# ====================================================================== the nodules' shape
def _with(i: int, **change: Any) -> list[dict[str, Any]]:
    nodules = _nodules(3)
    nodules[i] = {**nodules[i], **change}
    return nodules


#: (name, nodule_count, nodules as JSON text): each is refused by ck_*_nodules_valid.
BAD_NODULES = [
    ("a wrong key", 1, json.dumps([{"number": 1, "diameter": 3, "volumeMl": 1}])),
    ("an extra key", 3, json.dumps(_with(0, malignancy="none"))),
    ("a missing key", 1, json.dumps([{"number": 1, "diameterMm": 3}])),
    ("number 0", 3, json.dumps(_with(0, number=0))),
    ("number 21", 25, json.dumps(_nodules(20)[:19] + [{"number": 21, "diameterMm": 1,
                                                        "volumeMl": 0.1}])),
    ("a number that isn't its place", 3, json.dumps(_with(1, number=3))),
    ("a fractional number", 3, json.dumps(_with(0, number=1.5))),
    ("1.0 as the number", 1, '[{"number": 1.0, "diameterMm": 3, "volumeMl": 1}]'),
    ("a number as text", 3, json.dumps(_with(0, number="1"))),
    ("a diameter as text", 3, json.dumps(_with(0, diameterMm="3"))),
    ("a null volume", 3, json.dumps(_with(0, volumeMl=None))),
    ("a diameter over 500", 3, json.dumps(_with(0, diameterMm=500.01))),
    ("a negative diameter", 3, json.dumps(_with(2, diameterMm=-0.1))),
    ("a volume over 5000", 3, json.dumps(_with(0, volumeMl=5000.5))),
    ("a negative volume", 3, json.dumps(_with(1, volumeMl=-1))),
    ("21 nodules", 30, json.dumps(_nodules(20) + [{"number": 21, "diameterMm": 1,
                                                   "volumeMl": 0.1}])),
    ("more nodules than the count", 2, json.dumps(_nodules(3))),
    ("fewer nodules than the count, under 20", 3, json.dumps(_nodules(2))),
    ("fewer than 20 nodules for a count over 20", 25, json.dumps(_nodules(19))),
    ("an object, not an array", 1, json.dumps(_nodules(1)[0])),
    ("a string, not an array", 1, json.dumps("1 nodule")),
    ("a number in the array", 1, "[1]"),
    ("a null in the array", 1, "[null]"),
]


@pytest.mark.parametrize(("name", "count", "nodules"), BAD_NODULES,
                         ids=[c[0] for c in BAD_NODULES])
async def test_an_analysis_refuses_nodules_not_shaped_as_the_contract(
        database: Database, chart: dict[str, Any], admin_engine: Engine, name: str,
        count: int | None, nodules: str) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    analysis = await _queue_lung(database, chart, patient, study)
    assert await _refused(database, chart, _update(analysis, f"{MODEL}, nodule_count = :c, "
                          "nodules = CAST(:n AS jsonb)"), c=count, n=nodules) == (
        CHECK, "ck_imaging_analysis_nodules_valid"), name


def _precomputed(admin_engine: Engine, tenant: uuid.UUID, study: uuid.UUID, patient: uuid.UUID,
                 kind: str, **findings: Any) -> None:
    """The seed's insert, as the owner: no clinic set, the findings as given."""
    columns = "".join(f", {c}" for c in findings)
    values = "".join(f", CAST(:{c} AS jsonb)" if c == "nodules" else f", :{c}" for c in findings)
    with admin_engine.begin() as c:
        c.execute(text(
            "INSERT INTO admin.imaging_analysis_precomputed (id, tenant_id, imaging_study_id, "
            f"patient_id, kind, model_name, model_version, model_license{columns}) VALUES "
            f"(gen_random_uuid(), :t, :s, :p, :k, 'Synthetic model', '1', 'Apache-2.0'"
            f"{values})"), {"t": tenant, "s": study, "p": patient, "k": kind, **findings})


def _precomputed_refused(admin_engine: Engine, chart: dict[str, Any], study: uuid.UUID,
                         patient: uuid.UUID, kind: str, **findings: Any) -> str:
    with pytest.raises(DBAPIError) as caught:
        _precomputed(admin_engine, chart["tenant"], study, patient, kind, **findings)
    assert caught.value.orig.sqlstate == CHECK, caught.value.orig  # type: ignore[union-attr]
    return caught.value.orig.diag.constraint_name  # type: ignore[union-attr,no-any-return]


@pytest.mark.parametrize(("name", "count", "nodules"), BAD_NODULES,
                         ids=[c[0] for c in BAD_NODULES])
async def test_a_precomputed_result_refuses_nodules_not_shaped_as_the_contract(
        database: Database, chart: dict[str, Any], admin_engine: Engine, name: str,
        count: int | None, nodules: str) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    assert _precomputed_refused(admin_engine, chart, study, patient, "lung", nodule_count=count,
                                nodules=nodules) == (
        "ck_imaging_analysis_precomputed_nodules_valid"), name


async def test_precomputed_findings_follow_their_kind(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient, study = await _study_of(database, chart, admin_engine)
    findings = "ck_imaging_analysis_precomputed_findings_by_kind"
    nodules = json.dumps(_nodules(20))
    for kind, wrong, constraint in (
            ("lung", {"nodule_count": 3}, findings),
            ("lung", {"nodules": "[]"}, findings),
            ("lung", {"nodule_count": 0, "nodules": "[]", "bleed_volume_ml": 1}, findings),
            ("lung", {"nodule_count": 0, "nodules": "[]", "lesion_volume_ml": 1}, findings),
            ("lung", {"nodule_count": 201, "nodules": "[]"},
             "ck_imaging_analysis_precomputed_nodule_count"),
            ("ischemic", {}, findings),
            ("ischemic", {"lesion_volume_ml": 5000.01},
             "ck_imaging_analysis_precomputed_lesion_volume"),
            ("ischemic", {"lesion_volume_ml": 3, "core_volume_ml": 1,
                          "at_risk_volume_ml": 2}, findings),
            ("ischemic", {"lesion_volume_ml": 3, "nodule_count": 0, "nodules": "[]"}, findings),
            ("bleed", {"bleed_volume_ml": 1, "lesion_volume_ml": 1}, findings),
            ("perfusion", {"core_volume_ml": 1, "at_risk_volume_ml": 2, "nodule_count": 0,
                           "nodules": "[]"}, findings)):
        assert _precomputed_refused(admin_engine, chart, study, patient, kind, **wrong) == (
            constraint), (kind, wrong)
    _precomputed(admin_engine, chart["tenant"], study, patient, "lung", nodule_count=200,
                 nodules=nodules)
    _precomputed(admin_engine, chart["tenant"], study, patient, "ischemic",
                 lesion_volume_ml=0)
    rows = await _sql(database, chart, "SELECT kind, nodule_count, nodules, lesion_volume_ml "
                      "FROM admin.imaging_analysis_precomputed WHERE imaging_study_id = :s "
                      "ORDER BY kind", s=study)
    assert [tuple(r) for r in rows] == [("ischemic", None, None, 0),
                                        ("lung", 200, _nodules(20), None)]
    # Still read-only for the API.
    state, _ = await _refused(database, chart, "UPDATE admin.imaging_analysis_precomputed "
                              "SET nodule_count = 199 WHERE imaging_study_id = :s", s=study)
    assert state == "42501"


# ====================================================================== privileges
def test_shri_app_writes_the_new_results_and_no_other_role_gains_anything(
        admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        def column(role: str, table: str, col: str, priv: str) -> bool:
            return bool(c.execute(text("SELECT has_column_privilege(:r, :t, :c, :p)"),
                                  {"r": role, "t": f"admin.{table}", "c": col,
                                   "p": priv}).scalar_one())

        def runs(role: str) -> bool:
            return bool(c.execute(text(
                "SELECT has_function_privilege(:r, "
                "'public.shri_lung_nodules_valid(jsonb, integer)', 'EXECUTE')"),
                {"r": role}).scalar_one())

        for col in NEW_COLUMNS:
            for priv in ("SELECT", "INSERT", "UPDATE"):
                assert column("shri_app", "imaging_analysis", col, priv), (col, priv)
            assert column("shri_app", "imaging_analysis_precomputed", col, "SELECT"), col
            for priv in ("INSERT", "UPDATE"):
                assert not column("shri_app", "imaging_analysis_precomputed", col, priv), (
                    col, priv)
        for role in SERVICE_ROLES:
            if role == "shri_app":
                continue
            for table in ("imaging_analysis", "imaging_analysis_precomputed"):
                for col in NEW_COLUMNS:
                    for priv in ("SELECT", "INSERT", "UPDATE"):
                        assert not column(role, table, col, priv), (role, table, col, priv)
        assert runs("shri_app") and runs("shri_migrator")
        assert not runs("public")
        assert [r for r in SERVICE_ROLES if r != "shri_app" and runs(r)] == []
        config = c.execute(text(
            "SELECT p.proconfig, p.provolatile, p.prosecdef FROM pg_catalog.pg_proc p "
            "WHERE p.oid = 'public.shri_lung_nodules_valid(jsonb, integer)'::regprocedure")
        ).one()
    assert config == ([PINNED_SEARCH_PATH], "i", False)


# ====================================================================== the migration
def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migration_0059", MIGRATION)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _columns(c: Any) -> set[str]:
    return set(c.execute(text(
        "SELECT table_name || '.' || column_name FROM information_schema.columns "
        "WHERE table_schema = 'admin' AND column_name = ANY(:cols)"),
        {"cols": list(NEW_COLUMNS)}).scalars())


def _kinds_check(c: Any) -> str:
    return str(c.execute(text(
        "SELECT pg_get_constraintdef(oid) FROM pg_catalog.pg_constraint "
        "WHERE conname = 'ck_imaging_analysis_kind_codes'")).scalar_one())


async def test_the_downgrade_refuses_while_a_lung_result_exists(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    """In one transaction, rolled back: the schema is never left downgraded."""
    patient, study = await _study_of(database, chart, admin_engine)
    module = _migration()
    with admin_engine.connect() as c, c.begin() as tx:
        c.execute(text("INSERT INTO admin.imaging_analysis_precomputed (id, tenant_id, "
                       "imaging_study_id, patient_id, kind, model_name, model_version, "
                       "model_license, nodule_count, nodules) VALUES (gen_random_uuid(), :t, "
                       ":s, :p, 'lung', 'Synthetic model', '1', 'Apache-2.0', 0, '[]')"),
                  {"t": chart["tenant"], "s": study, "p": patient})
        c.execute(text("SET LOCAL ROLE shri_migrator"))
        with pytest.raises(DBAPIError) as caught, Operations.context(
                MigrationContext.configure(c)):
            module.downgrade()
        tx.rollback()
    assert caught.value.orig.sqlstate == RAISED  # type: ignore[union-attr]
    assert "downgrading 0059" in str(caught.value.orig)


def test_the_migration_round_trips(admin_engine: Engine) -> None:
    """Downgrade then upgrade as the owner, in one transaction, rolled back. The other tests'
    committed results of the new kinds are deleted first, inside the same transaction."""
    module = _migration()
    with admin_engine.connect() as c, c.begin() as tx:
        for table in ("imaging_analysis", "imaging_analysis_precomputed"):
            c.execute(text(f"DELETE FROM admin.{table} "  # noqa: S608
                           "WHERE kind IN ('ischemic', 'lung')"))
        c.execute(text("SET LOCAL ROLE shri_migrator"))
        with Operations.context(MigrationContext.configure(c)):
            assert len(_columns(c)) == 6
            module.downgrade()
            assert _columns(c) == set()
            assert "'ischemic'" not in _kinds_check(c)
            assert c.execute(text("SELECT to_regprocedure("
                                  "'public.shri_lung_nodules_valid(jsonb, integer)')")
                             ).scalar() is None
            module.upgrade()
            assert len(_columns(c)) == 6
            assert "'lung'" in _kinds_check(c)
        tx.rollback()
