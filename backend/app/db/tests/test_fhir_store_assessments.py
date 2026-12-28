"""Scored assessments (NIHSS and GCS, #635 W8) through ``SqlFhirStore.record_assessment``
against a live database: one survey Observation per assessment, the total as its quantity in
`{score}` and the items as components in the order given; what the helper refuses; that a
merged patient is refused; that it is marked entered in error like a vital, with its
Provenance; and that it never appears as a vital sign. Every score is synthetic."""
from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.db import Database
from app.db import fhir_store as fs
from app.db.models.fhir.clinical import Observation
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_fhir_store import _rows, clinic, database, session
from app.db.tests.test_fhir_store_merges import _merge, _pair
from app.db.tests.test_fhir_store_visits import NOW, STORE, WHY, _facility, _visit

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["_facility", "clinic", "database"]   # fixtures, used by name

NIHSS = fs.ScoreIn("72089-6", "NIH Stroke Scale total", 5)
NIHSS_ITEMS = (fs.ScoreIn("70184-7", "Level of consciousness", 0),
               fs.ScoreIn("70190-4", "Motor left arm", 2),
               fs.ScoreIn("70191-2", "Motor left leg", 2),
               fs.ScoreIn("70195-3", "Dysarthria", 1))
GCS = fs.ScoreIn("9269-2", "Glasgow Coma Scale total", 14)
GCS_ITEMS = (fs.ScoreIn("9267-6", "Eye", 4), fs.ScoreIn("9270-0", "Verbal", 4),
             fs.ScoreIn("9268-4", "Motor", 6))


async def test_an_assessment_is_one_survey_observation_with_its_items_in_order(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, enc = await _visit(database, clinic)
    async with session(database, clinic) as s:
        nihss = await STORE.record_assessment(s, patient.id, enc.id, NIHSS, NIHSS_ITEMS,
                                              verified=True, effective_at=NOW)
        gcs = await STORE.record_assessment(s, patient.id, enc.id, GCS, GCS_ITEMS,
                                            verified=True,
                                            effective_at=NOW + dt.timedelta(minutes=5))
        total_only = await STORE.record_assessment(s, patient.id, enc.id,
                                                   fs.ScoreIn("72089-6", "NIH Stroke Scale total",
                                                              3), verified=True, effective_at=NOW)
        await s.commit()
    assert nihss.version == gcs.version == total_only.version == 1
    row = _rows(admin_engine, "SELECT status, code_code, value_quantity_value, "
                "value_quantity_code, value_quantity_system, effective_date_time, "
                "subject_patient_id, encounter_id, created_by_user_id FROM clinical.observation "
                "WHERE id = :o", o=nihss.id)[0]
    assert (row.status, row.code_code, row.value_quantity_value, row.value_quantity_code) == (
        "final", "72089-6", Decimal(5), "{score}")
    assert row.value_quantity_system == "http://unitsofmeasure.org"
    assert (row.effective_date_time, row.subject_patient_id, row.encounter_id) == (
        NOW, patient.id, enc.id)
    assert row.created_by_user_id == clinic["user"]
    category = _rows(admin_engine, "SELECT category_system, category_code FROM "
                     "clinical.observation_category WHERE observation_id = :o", o=nihss.id)
    assert [tuple(c) for c in category] == [
        ("http://terminology.hl7.org/CodeSystem/observation-category", "survey")]
    parts = _rows(admin_engine, "SELECT sequence, code_code, value_quantity_value, "
                  "value_quantity_code FROM clinical.observation_component WHERE "
                  "observation_id = :o ORDER BY sequence", o=gcs.id)
    assert [tuple(p) for p in parts] == [(1, "9267-6", 4, "{score}"), (2, "9270-0", 4, "{score}"),
                                         (3, "9268-4", 6, "{score}")]
    assert _rows(admin_engine, "SELECT count(*) AS n FROM clinical.observation_component "
                 "WHERE observation_id = :o", o=total_only.id)[0].n == 0
    vitals = _rows(admin_engine, "SELECT count(*) AS n FROM clinical.observation_category "
                   "WHERE observation_id IN (:a, :b) AND category_code = 'vital-signs'",
                   a=nihss.id, b=gcs.id)
    assert vitals[0].n == 0                        # never shown among the vital signs


async def test_assessments_that_cannot_be_recorded(database: Database,
                                                   clinic: dict[str, Any]) -> None:
    patient, enc = await _visit(database, clinic)
    later = dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)
    refused = (
        (NIHSS, NIHSS_ITEMS, later, "effectiveAt"),                        # in the future
        (fs.ScoreIn("72089-6", "NIHSS", 6), NIHSS_ITEMS, NOW, "total"),    # items add to 5
        (NIHSS, NIHSS_ITEMS + NIHSS_ITEMS[:1], NOW, "items"),              # an item twice
        (fs.ScoreIn("72089-6", "NIHSS", -1), (), NOW, "total"),
        (GCS, (fs.ScoreIn("9267-6", "Eye", True),), NOW, "items/0"),       # not a number
        (fs.ScoreIn(" ", "NIHSS", 1), (), NOW, "total"),                   # no code
    )
    async with session(database, clinic) as s:
        for total, items, at, field in refused:
            with pytest.raises(fs.InvalidInput) as caught:
                await STORE.record_assessment(s, patient.id, enc.id, total, items,
                                              verified=True, effective_at=at)
            assert caught.value.field == field, (total, items)


async def test_an_assessment_is_entered_in_error_like_a_vital(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, enc = await _visit(database, clinic)
    async with session(database, clinic) as s:
        w = await STORE.record_assessment(s, patient.id, enc.id, GCS, GCS_ITEMS,
                                          verified=True, effective_at=NOW)
        await s.commit()
    async with session(database, clinic) as s:
        w2 = await STORE.vital_entered_in_error(s, w.id, WHY, if_version=w.version)
        await s.commit()
    assert w2.version == w.version + 1
    assert _rows(admin_engine, "SELECT status FROM clinical.observation WHERE id = :o",
                 o=w.id)[0].status == "entered-in-error"
    assert _rows(admin_engine, "SELECT reason_text FROM clinical.provenance WHERE "
                 "target_id = :o AND activity_code = 'NULLIFY'", o=w.id)[0].reason_text == \
        "Wrong patient"


async def test_a_merged_patient_is_refused(database: Database, clinic: dict[str, Any]) -> None:
    keep, gone, dup = await _pair(database, clinic)
    await _merge(database, clinic, dup, keep)
    async with session(database, clinic) as s:
        with pytest.raises(fs.PatientMerged):
            await STORE.record_assessment(s, gone, uuid.uuid4(), NIHSS, NIHSS_ITEMS,
                                          verified=True,
                                          effective_at=NOW)     # refused before the visit


async def test_an_untested_item_is_stored_with_its_reason_and_no_score(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, enc = await _visit(database, clinic)
    intubated = (fs.ScoreIn("9267-6", "Eye", 4),
                 fs.ScoreIn("9270-0", "Verbal", None, not_testable="intubated"),
                 fs.ScoreIn("9268-4", "Motor", 6))
    async with session(database, clinic) as s:
        w = await STORE.record_assessment(s, patient.id, enc.id,
                                          fs.ScoreIn("9269-2", "GCS total", 10), intubated,
                                          verified=True, effective_at=NOW)
        await s.commit()
    parts = _rows(admin_engine, "SELECT code_code, value_quantity_value, data_absent_reason_code, "
                  "data_absent_reason_text FROM clinical.observation_component WHERE "
                  "observation_id = :o ORDER BY sequence", o=w.id)
    assert [tuple(p) for p in parts] == [("9267-6", 4, None, None),
                                         ("9270-0", None, "not-performed", "intubated"),
                                         ("9268-4", 6, None, None)]
    async with session(database, clinic) as s:
        for total, items, field in (
                (fs.ScoreIn("9269-2", "GCS total", None, not_testable="sedated-or-paralyzed"),
                 (), "total"),                                           # a total is a score
                (fs.ScoreIn("9269-2", "GCS total", 14),
                 (fs.ScoreIn("9270-0", "Verbal", 4, not_testable="intubated"),), "items/0"),
                (fs.ScoreIn("9269-2", "GCS total", 14),
                 (fs.ScoreIn("9270-0", "Verbal", None, not_testable=" "),), "items/0")):
            with pytest.raises(fs.InvalidInput) as caught:
                await STORE.record_assessment(s, patient.id, enc.id, total, items,
                                              verified=True, effective_at=NOW)
            assert caught.value.field == field


async def test_a_correction_replaces_the_entry_and_keeps_the_wrong_one(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, enc = await _visit(database, clinic)
    async with session(database, clinic) as s:
        wrong = await STORE.record_assessment(s, patient.id, enc.id, NIHSS, NIHSS_ITEMS,
                                              verified=True, effective_at=NOW)
        await s.commit()
    right_items = NIHSS_ITEMS[:3] + (fs.ScoreIn("70195-3", "Dysarthria", 2),)
    async with session(database, clinic) as s:
        with pytest.raises(fs.StaleVersion):
            await STORE.correct_assessment(s, wrong.id, WHY, fs.ScoreIn(
                "72089-6", "NIH Stroke Scale total", 6), right_items, verified=True,
                effective_at=NOW,
                if_version=wrong.version + 1)
    async with session(database, clinic) as s:
        right = await STORE.correct_assessment(s, wrong.id, WHY, fs.ScoreIn(
            "72089-6", "NIH Stroke Scale total", 6), right_items, verified=True, effective_at=NOW,
            if_version=wrong.version)
        await s.commit()
    rows = {r.id: r for r in _rows(admin_engine, "SELECT id, status, value_quantity_value, "
                                   "encounter_id FROM clinical.observation WHERE id IN (:a, :b)",
                                   a=wrong.id, b=right.id)}
    assert (rows[wrong.id].status, rows[right.id].status) == ("entered-in-error", "final")
    assert rows[right.id].value_quantity_value == 6 and rows[right.id].encounter_id == enc.id
    prov = _rows(admin_engine, "SELECT reason_text FROM clinical.provenance WHERE target_id = :o "
                 "AND activity_code = 'NULLIFY'", o=wrong.id)
    assert [p.reason_text for p in prov] == ["Wrong patient"]
    async with session(database, clinic) as s:       # the right one names the one it replaces
        new = await s.get(Observation, right.id)
        old = await s.get(Observation, wrong.id)
        assert new is not None and old is not None
        assert (fs.replaced_entry_id(new), fs.replaced_entry_id(old)) == (wrong.id, None)
    ext = _rows(admin_engine, "SELECT extension FROM clinical.observation WHERE id = :o",
                o=right.id)[0].extension
    assert ext == [{"url": "http://hl7.org/fhir/StructureDefinition/observation-replaces",
                    "valueReference": {"reference": f"Observation/{wrong.id}"}}]
    async with session(database, clinic) as s:           # entered in error is final
        with pytest.raises(fs.InvalidTransition):
            await STORE.correct_assessment(s, wrong.id, WHY, NIHSS, NIHSS_ITEMS,
                                           verified=True,
                                           effective_at=NOW, if_version=wrong.version + 1)
        with pytest.raises(fs.InvalidInput):              # another assessment isn't a correction
            await STORE.correct_assessment(s, right.id, WHY, GCS, GCS_ITEMS, verified=True,
            effective_at=NOW,
                                           if_version=right.version)
    vitals = await _vital(database, clinic, patient.id, enc.id)
    async with session(database, clinic) as s:            # a vital sign isn't an assessment
        with pytest.raises(fs.ResourceNotFound):
            await STORE.correct_assessment(s, vitals.id, WHY, NIHSS, NIHSS_ITEMS,
                                           verified=True,
                                           effective_at=NOW, if_version=vitals.version)


async def _vital(database: Database, clinic: dict[str, Any], patient: Any, enc: Any) -> Any:
    async with session(database, clinic) as s:
        [w] = await STORE.record_vitals(s, patient, enc, (
            fs.VitalIn("heart-rate", value=fs.Measured(Decimal(72), "/min")),), effective_at=NOW)
        await s.commit()
    return w


async def test_a_pending_entry_is_preliminary_until_verified_once(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, enc = await _visit(database, clinic)
    async with session(database, clinic) as s:
        pending = await STORE.record_assessment(s, patient.id, enc.id, NIHSS, NIHSS_ITEMS,
                                                effective_at=NOW, verified=False)
        mine = await STORE.record_assessment(s, patient.id, enc.id, GCS, GCS_ITEMS,
                                             verified=True, effective_at=NOW)
        await s.commit()
    query = ("SELECT status, verified_by_user_id, verified_at, value_quantity_value "
             "FROM clinical.observation WHERE id = :o")
    row = _rows(admin_engine, query, o=pending.id)[0]
    assert (row.status, row.verified_by_user_id, row.verified_at) == ("preliminary", None, None)
    row = _rows(admin_engine, query, o=mine.id)[0]           # an RN's, MD's or APP's: verified
    assert (row.status, row.verified_by_user_id) == ("final", clinic["user"])
    assert row.verified_at is not None
    async with session(database, clinic) as s:
        with pytest.raises(fs.StaleVersion):
            await STORE.verify_assessment(s, pending.id, if_version=pending.version + 1)
    async with session(database, clinic) as s:
        verified = await STORE.verify_assessment(s, pending.id, if_version=pending.version)
        await s.commit()
    assert verified.version == pending.version + 1
    row = _rows(admin_engine, query, o=pending.id)[0]
    assert (row.status, row.verified_by_user_id, row.value_quantity_value) == (
        "final", clinic["user"], Decimal(5))
    for entry in (verified, mine):                            # once only
        async with session(database, clinic) as s:
            with pytest.raises(fs.InvalidTransition):
                await STORE.verify_assessment(s, entry.id, if_version=entry.version)
    vitals = await _vital(database, clinic, patient.id, enc.id)
    async with session(database, clinic) as s:                # only an assessment
        with pytest.raises(fs.ResourceNotFound):
            await STORE.verify_assessment(s, vitals.id, if_version=vitals.version)
    history = _rows(admin_engine, "SELECT version_id, snapshot->>'status' AS status FROM "
                    "clinical.fhir_resource_history WHERE resource_id = :o ORDER BY version_id",
                    o=pending.id)
    assert [h.status for h in history] == ["preliminary", "final"]


async def test_the_seeds_verification_follows_its_entry_and_is_never_in_the_future(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    """``_verify_assessment``, the demo seed's backdated verify (stroke_stay.py): at or after the
    entry was taken, never before it (Thulasi's #699 note) and never after the transaction."""
    patient, enc = await _visit(database, clinic)
    async with session(database, clinic) as s:
        pending = await STORE.record_assessment(s, patient.id, enc.id, NIHSS, NIHSS_ITEMS,
                                                effective_at=NOW, verified=False)
        await s.commit()
    for at in (NOW - dt.timedelta(seconds=1), dt.datetime.now(dt.UTC) + dt.timedelta(hours=1)):
        async with session(database, clinic) as s:
            with pytest.raises(fs.InvalidInput):
                await fs._verify_assessment(s, pending.id, pending.version, at)
    async with session(database, clinic) as s:                # the entry's own time is fine
        await fs._verify_assessment(s, pending.id, pending.version, NOW)
        await s.commit()
    row = _rows(admin_engine, "SELECT status, verified_at FROM clinical.observation "
                "WHERE id = :o", o=pending.id)[0]
    assert (row.status, row.verified_at) == ("final", NOW)


async def test_a_pending_entry_is_corrected_into_a_pending_or_verified_one(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, enc = await _visit(database, clinic)
    async with session(database, clinic) as s:
        wrong = await STORE.record_assessment(s, patient.id, enc.id, NIHSS, NIHSS_ITEMS,
                                              effective_at=NOW, verified=False)
        await s.commit()
    right_items = (*NIHSS_ITEMS[:3], fs.ScoreIn("70195-3", "Dysarthria", 0))
    async with session(database, clinic) as s:
        right = await STORE.correct_assessment(
            s, wrong.id, WHY, fs.ScoreIn("72089-6", "NIH Stroke Scale total", 4), right_items,
            effective_at=NOW, if_version=wrong.version, verified=False)
        await s.commit()
    rows = {r.id: r for r in _rows(admin_engine, "SELECT id, status FROM clinical.observation "
                                   "WHERE id IN (:a, :b)", a=wrong.id, b=right.id)}
    assert (rows[wrong.id].status, rows[right.id].status) == ("entered-in-error", "preliminary")
    async with session(database, clinic) as s:
        again = await STORE.correct_assessment(
            s, right.id, WHY, NIHSS, NIHSS_ITEMS, verified=True,
            effective_at=NOW, if_version=right.version)
        await s.commit()
    assert _rows(admin_engine, "SELECT status FROM clinical.observation WHERE id = :o",
                 o=again.id)[0].status == "final"
