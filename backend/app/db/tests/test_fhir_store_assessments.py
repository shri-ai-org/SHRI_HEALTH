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
                                              effective_at=NOW)
        gcs = await STORE.record_assessment(s, patient.id, enc.id, GCS, GCS_ITEMS,
                                            effective_at=NOW + dt.timedelta(minutes=5))
        total_only = await STORE.record_assessment(s, patient.id, enc.id,
                                                   fs.ScoreIn("72089-6", "NIH Stroke Scale total",
                                                              3), effective_at=NOW)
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
                                              effective_at=at)
            assert caught.value.field == field, (total, items)


async def test_an_assessment_is_entered_in_error_like_a_vital(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, enc = await _visit(database, clinic)
    async with session(database, clinic) as s:
        w = await STORE.record_assessment(s, patient.id, enc.id, GCS, GCS_ITEMS,
                                          effective_at=NOW)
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
                                          effective_at=NOW)     # refused before the visit
