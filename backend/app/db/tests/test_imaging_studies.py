"""Imaging studies (D132, migration 0042) against a live database: the helpers in
``app.db.imaging_studies`` and the table's own rules, as shri_app through the core's tenant
session.

What it proves: an import writes the study, its source files, its first version and a CREATE
Provenance; the same original UID can't be imported twice while a live copy exists, but can
after entered-in-error; entered-in-error is final, with its NULLIFY Provenance and a new
version; nothing else of a study changes after its import, and nothing is deleted; the report
must be the same patient's imaging report; the source files must be clean files of the clinic;
shri_portal reads nothing; /fhir hides a restricted patient's studies; and one clinic never
sees another's. Every UID and file is synthetic.
"""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.core.db import Database
from app.db import fhir_store as fs
from app.db import imaging_studies as im
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE, make_tenant
from app.db.tests.test_fhir_store import _create, _rows, clinic, database, session

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["clinic", "database"]   # fixtures, used by name

STARTED = dt.datetime(2026, 11, 3, 14, 5, tzinfo=dt.UTC)


def _uid() -> str:
    """A synthetic DICOM UID under the 2.25 (UUID-derived) root."""
    return f"2.25.{uuid.uuid4().int}"


def _file(admin_engine: Engine, tenant: uuid.UUID, state: str = "clean") -> uuid.UUID:
    file_id = uuid.uuid4()
    with admin_engine.begin() as c:
        c.execute(text(
            "INSERT INTO admin.binary_object (id, tenant_id, bucket, storage_key, content_type, "
            "size_bytes, sha256, purpose, state, scan_status, scanned_at, wrapped_data_key) "
            "VALUES (:i, :t, :b, :k, 'application/dicom', 4096, :h, 'dicom-import', :s, :scan, "
            "CAST(:at AS timestamptz), :w)"),
            {"i": file_id, "t": tenant, "b": "clean" if state == "clean" else "quarantine",
             "k": f"{tenant}/{file_id}", "h": "c" * 64, "s": state,
             "scan": "clean" if state == "clean" else "pending",
             "at": "2026-11-03T00:00:00Z" if state == "clean" else None,
             "w": "vault:v1:test-wrapped-key" if state == "clean" else None})
    return file_id


@pytest.fixture
def chart(clinic: dict[str, Any], admin_engine: Engine) -> dict[str, Any]:
    clinic["facility"] = _rows(admin_engine, "SELECT id FROM admin.facility WHERE tenant_id = :t",
                               t=clinic["tenant"])[0][0]
    return clinic


def _study(chart: dict[str, Any], patient: uuid.UUID, files: list[uuid.UUID],
           **kw: Any) -> im.ImagingStudyIn:
    return im.ImagingStudyIn(**{
        "patient_id": patient, "facility_id": chart["facility"], "store_study_uid": _uid(),
        "original_study_uid": _uid(), "source_file_ids": files, "modalities": ("CT",),
        "description": "CT head without contrast", "started_at": STARTED, "series_count": 2,
        "instance_count": 64, "attribution": {"text": "Synthetic test study"}, **kw})


async def _import(database: Database, chart: dict[str, Any], data: im.ImagingStudyIn
                  ) -> fs.Written:
    async with session(database, chart) as s:
        written = await im.create_imaging_study(s, data)
        await s.commit()
    return written


async def test_an_import_writes_the_study_its_files_and_a_create_provenance(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, chart)
    files = [_file(admin_engine, chart["tenant"]) for _ in range(2)]
    data = _study(chart, patient.id, files)
    w = await _import(database, chart, data)
    row = _rows(admin_engine, "SELECT status, subject_patient_id, facility_id, "
                "store_study_instance_uid, original_study_instance_uid, modalities, "
                "number_of_series, number_of_instances, imported_by_user_id, imported_at, "
                "attribution, meta_version_id FROM clinical.imaging_study WHERE id = :i",
                i=w.id)[0]
    assert (row.status, row.subject_patient_id, row.facility_id) == (
        "available", patient.id, chart["facility"])
    assert (row.store_study_instance_uid, row.original_study_instance_uid) == (
        data.store_study_uid, data.original_study_uid)
    assert (row.modalities, row.number_of_series, row.number_of_instances) == (["CT"], 2, 64)
    assert row.imported_by_user_id == chart["user"] and row.imported_at is not None
    assert row.attribution == {"text": "Synthetic test study"}
    assert row.meta_version_id == w.version == 1
    linked = {r[0] for r in _rows(admin_engine, "SELECT binary_object_id FROM "
                                  "clinical.imaging_study_source_file WHERE imaging_study_id = :i",
                                  i=w.id)}
    assert linked == set(files)
    prov = _rows(admin_engine, "SELECT activity_code, target_version_id FROM clinical.provenance "
                 "WHERE target_resource_type = 'ImagingStudy' AND target_id = :i", i=w.id)
    assert [tuple(p) for p in prov] == [("CREATE", 1)]
    history = _rows(admin_engine, "SELECT version_id FROM clinical.fhir_resource_history "
                    "WHERE resource_type = 'ImagingStudy' AND resource_id = :i", i=w.id)
    assert [h[0] for h in history] == [1]


async def test_an_import_without_an_attribution_stores_none(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    """A study from a lab or another facility has no attribution: stored as SQL NULL (#630)."""
    patient = await _create(database, chart)
    w = await _import(database, chart, _study(chart, patient.id, [_file(admin_engine,
                                                                        chart["tenant"])],
                                              attribution=None))
    row = _rows(admin_engine, "SELECT attribution IS NULL AS absent FROM clinical.imaging_study "
                "WHERE id = :i", i=w.id)[0]
    assert row.absent


async def test_a_live_original_uid_is_refused_until_its_study_is_entered_in_error(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, chart)
    first = _study(chart, patient.id, [_file(admin_engine, chart["tenant"])])
    w = await _import(database, chart, first)
    again = _study(chart, patient.id, [_file(admin_engine, chart["tenant"])],
                   original_study_uid=first.original_study_uid)
    with pytest.raises(im.DuplicateImagingStudy) as refused:
        await _import(database, chart, again)
    assert refused.value.existing_id == w.id
    async with session(database, chart) as s:
        gone = await im.imaging_study_entered_in_error(
            s, w.id, fs.Reason("Imported for the wrong visit"), if_version=w.version)
        await s.commit()
    assert gone.version == w.version + 1
    assert (await _import(database, chart, again)).id != w.id      # a new live copy now
    prov = _rows(admin_engine, "SELECT activity_code, reason_text, target_version_id FROM "
                 "clinical.provenance WHERE target_id = :i ORDER BY recorded, activity_code",
                 i=w.id)
    assert [tuple(p) for p in prov] == [("CREATE", None, 1),
                                        ("NULLIFY", "Imported for the wrong visit", 2)]


async def test_entered_in_error_is_final_and_a_stale_version_is_refused(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, chart)
    w = await _import(database, chart, _study(chart, patient.id,
                                              [_file(admin_engine, chart["tenant"])]))
    async with session(database, chart) as s:
        with pytest.raises(fs.StaleVersion):
            await im.imaging_study_entered_in_error(s, w.id, fs.Reason("Wrong patient"),
                                                    if_version=w.version + 1)
    async with session(database, chart) as s:
        with pytest.raises(fs.InvalidInput):
            await im.imaging_study_entered_in_error(s, w.id, fs.Reason("   "))
    async with session(database, chart) as s:
        await im.imaging_study_entered_in_error(s, w.id, fs.Reason("Wrong patient"))
        await s.commit()
    async with session(database, chart) as s:
        with pytest.raises(fs.InvalidTransition):
            await im.imaging_study_entered_in_error(s, w.id, fs.Reason("Again"))
    for sql in ("UPDATE clinical.imaging_study SET status = 'available' WHERE id = :i",):
        async with session(database, chart) as s:
            with pytest.raises(DBAPIError, match="imaging study is final"):
                await s.execute(text(sql), {"i": w.id})


async def test_nothing_else_changes_after_the_import_and_nothing_is_deleted(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, chart)
    w = await _import(database, chart, _study(chart, patient.id,
                                              [_file(admin_engine, chart["tenant"])]))
    for sql in ("UPDATE clinical.imaging_study SET description = 'Changed' WHERE id = :i",
                "UPDATE clinical.imaging_study SET status = 'cancelled' WHERE id = :i",
                "DELETE FROM clinical.imaging_study WHERE id = :i",
                "DELETE FROM clinical.imaging_study_source_file WHERE imaging_study_id = :i",
                "UPDATE clinical.imaging_study_source_file SET binary_object_id = "
                "binary_object_id WHERE imaging_study_id = :i"):
        async with session(database, chart) as s:
            with pytest.raises((ProgrammingError, DBAPIError)):     # no privilege, or a guard
                await s.execute(text(sql), {"i": w.id})
    with admin_engine.begin() as c, pytest.raises(DBAPIError, match="not changed after its import"):
        c.execute(text("UPDATE clinical.imaging_study SET description = 'Changed' "
                       "WHERE id = :i"), {"i": w.id})


async def test_bad_input_and_another_patients_report_or_an_unclean_file_are_refused(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, chart)
    other = await _create(database, chart)
    clean = _file(admin_engine, chart["tenant"])
    report = uuid.uuid4()
    with admin_engine.begin() as c:              # another patient's imaging report (RAD)
        c.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
        c.execute(text("INSERT INTO clinical.diagnostic_report (id, tenant_id, status, "
                       "code_system, code_code, subject_patient_id, issued) VALUES (:i, :t, "
                       "'final', 'http://loinc.org', '30799-1', :p, now())"),
                  {"i": report, "t": chart["tenant"], "p": other.id})
        c.execute(text("INSERT INTO clinical.diagnostic_report_category (id, tenant_id, "
                       "diagnostic_report_id, category_system, category_code) VALUES (:i, :t, "
                       ":r, 'http://terminology.hl7.org/CodeSystem/v2-0074', 'RAD')"),
                  {"i": uuid.uuid4(), "t": chart["tenant"], "r": report})
    cases: list[tuple[dict[str, Any], str]] = [
        ({"store_study_uid": "1.2.abc"}, "studyInstanceUid"),
        ({"original_study_uid": "1." + "2" * 70}, "originalStudyInstanceUid"),
        ({"modalities": ("ct",)}, "modalities"),
        ({"series_count": -1}, "numberOfSeries"),
        ({"mismatch_reason": "  "}, "mismatchReason"),
        ({"source_file_ids": []}, "fileIds"),
        ({"source_file_ids": [clean, clean]}, "fileIds"),
        ({"source_file_ids": [_file(admin_engine, chart["tenant"], "quarantined")]}, "fileIds"),
        ({"report_id": report}, "reportId"),
    ]
    for change, where in cases:
        data = _study(chart, patient.id, [clean], **change)
        with pytest.raises(fs.InvalidInput) as refused:
            await _import(database, chart, data)
        assert refused.value.field == where, change
    assert _rows(admin_engine, "SELECT count(*) FROM clinical.imaging_study WHERE "
                 "subject_patient_id = :p", p=patient.id)[0][0] == 0


async def test_the_portal_reads_nothing_and_fhir_hides_a_restricted_chart(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, chart)
    w = await _import(database, chart, _study(chart, patient.id,
                                              [_file(admin_engine, chart["tenant"])]))
    with admin_engine.connect() as c:
        for table in ("imaging_study", "imaging_study_source_file"):
            assert not c.execute(text(
                "SELECT has_table_privilege('shri_portal', :t, 'SELECT')"),
                {"t": f"clinical.{table}"}).scalar_one()
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
        c.execute(text("UPDATE clinical.patient SET meta_security = ARRAY['R'] WHERE id = :p"),
                  {"p": patient.id})

    def seen() -> list[Any]:
        with admin_engine.connect() as c:
            c.execute(text("SET ROLE shri_fhir_reader"))
            c.execute(text("SELECT set_config('app.current_tenant_id', :t, false)"),
                      {"t": str(chart["tenant"])})
            found = c.execute(text("SELECT id FROM clinical.imaging_study WHERE id = :i"),
                              {"i": w.id}).scalars().all()
            c.execute(text("RESET ROLE"))
        return list(found)

    assert seen() == []


async def test_one_clinic_never_sees_anothers_studies(
        database: Database, chart: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, chart)
    w = await _import(database, chart, _study(chart, patient.id,
                                              [_file(admin_engine, chart["tenant"])]))
    other = make_tenant(admin_engine)
    async with database.tenant_session(other, chart["user"]) as s:
        found = (await s.execute(text("SELECT id FROM clinical.imaging_study WHERE id = :i"),
                                 {"i": w.id})).scalars().all()
    assert found == []


def test_a_dicom_import_file_is_clean_only_after_a_clean_scan(admin_engine: Engine,
                                                              chart: dict[str, Any]) -> None:
    """`dicom-import` (0045, #629) is an upload like any other: never clean without a scan."""
    _file(admin_engine, chart["tenant"])                          # clean, scanned clean
    _file(admin_engine, chart["tenant"], state="quarantined")
    with pytest.raises(DBAPIError) as caught, admin_engine.begin() as c:
        c.execute(text(
            "INSERT INTO admin.binary_object (id, tenant_id, bucket, storage_key, content_type, "
            "size_bytes, sha256, purpose, state, scan_status, wrapped_data_key) VALUES "
            "(:i, :t, 'clean', :k, 'application/dicom', 4096, :h, 'dicom-import', 'clean', "
            "'pending', 'vault:v1:test-wrapped-key')"),
            {"i": uuid.uuid4(), "t": chart["tenant"], "k": f"{chart['tenant']}/x", "h": "d" * 64})
    assert caught.value.orig.__cause__.constraint_name == (  # type: ignore[union-attr]
        "ck_binary_object_clean_when_scanned")
