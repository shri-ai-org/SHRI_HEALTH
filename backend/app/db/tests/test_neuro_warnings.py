"""Deterioration warnings on NIHSS and GCS scores (#635 W8, contract #670) through
``app.db.neuro_warnings`` against a live database: a warning implicates the visit's best total
and the one that raised it, from the platform rule; what it refuses; an acknowledgement once,
with who and when; a withdrawal that keeps it in the list. Every score is synthetic."""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.db import Database
from app.db import fhir_store as fs
from app.db.neuro_warnings import (
    acknowledge_neuro_warning,
    neuro_warnings,
    raise_neuro_warning,
    withdraw_neuro_warning,
)
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_fhir_store import _rows, clinic, database, session
from app.db.tests.test_fhir_store_assessments import GCS, GCS_ITEMS
from app.db.tests.test_fhir_store_visits import NOW, STORE, WHY, _facility, _visit

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["_facility", "clinic", "database"]   # fixtures, used by name

MIN = dt.timedelta(minutes=1)


def _nihss(total: int) -> fs.ScoreIn:
    return fs.ScoreIn("72089-6", "NIH Stroke Scale total", total)


async def _scores(database: Database, clinic: dict[str, Any], patient: uuid.UUID,
                  visit: uuid.UUID, *totals: int, verified: bool = True) -> list[fs.Written]:
    async with session(database, clinic) as s:
        out = [await STORE.record_assessment(s, patient, visit, _nihss(t),
                                             effective_at=NOW - (len(totals) - i) * 20 * MIN,
                                             verified=verified)
               for i, t in enumerate(totals)]
        await s.commit()
    return out


async def test_a_warning_implicates_the_best_and_the_latest_score(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, visit = await _visit(database, clinic)
    best, latest = await _scores(database, clinic, patient.id, visit.id, 6, 10, verified=False)
    async with session(database, clinic) as s:
        w = await raise_neuro_warning(s, "nihss-rise", best.id, latest.id,
                                      "NIHSS rose 4 points from the visit's best (6 to 10)")
        await s.commit()
    row = _rows(admin_engine, "SELECT d.status, d.severity, d.code_text, d.patient_id, "
                "d.ext_rule_source, r.code AS rule, r.tenant_id FROM clinical.detected_issue d "
                "JOIN admin.cds_rule r ON r.id = d.ext_cds_rule_id WHERE d.id = :d", d=w.id)[0]
    assert (row.status, row.severity, row.ext_rule_source, row.rule, row.tenant_id) == (
        "final", "high", "deterministic", "nihss-rise", None)
    assert (row.code_text, row.patient_id) == ("Possible neurological deterioration", patient.id)
    async with session(database, clinic) as s:
        [read] = await neuro_warnings(s, visit.id)
    assert (read.id, read.rule, read.best_id, read.latest_id, read.version) == (
        w.id, "nihss-rise", best.id, latest.id, w.version)
    assert (read.acknowledged_by_user_id, read.withdrawn_at) == (None, None)


async def test_warnings_that_cannot_be_raised(database: Database,
                                              clinic: dict[str, Any]) -> None:
    patient, visit = await _visit(database, clinic)
    other, other_visit = await _visit(database, clinic)
    best, latest = await _scores(database, clinic, patient.id, visit.id, 6, 10)
    [elsewhere] = await _scores(database, clinic, other.id, other_visit.id, 12)
    async with session(database, clinic) as s:
        gcs = await STORE.record_assessment(s, patient.id, visit.id, GCS, GCS_ITEMS,
                                            verified=True, effective_at=NOW)
        await s.commit()
    detail = "NIHSS rose"
    refused = (
        ("nihss-fall", best.id, latest.id, detail),             # no such rule
        ("nihss-rise", best.id, latest.id, "  "),               # no detail
        ("nihss-rise", latest.id, best.id, detail),             # best after latest
        ("nihss-rise", best.id, best.id, detail),               # one score
        ("nihss-rise", best.id, elsewhere.id, detail),          # another visit
        ("gcs-fall", best.id, gcs.id, detail),                  # the wrong scale
        ("nihss-rise", best.id, uuid.uuid4(), detail),          # unknown
    )
    for rule, a, b, text in refused:
        async with session(database, clinic) as s:
            with pytest.raises(fs.InvalidInput):
                await raise_neuro_warning(s, rule, a, b, text)
    async with session(database, clinic) as s:                  # a corrected-away score
        await STORE.vital_entered_in_error(s, latest.id, WHY, if_version=latest.version)
        with pytest.raises(fs.InvalidInput):
            await raise_neuro_warning(s, "nihss-rise", best.id, latest.id, detail)


async def test_a_warning_is_acknowledged_once_and_withdrawn_but_kept(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, visit = await _visit(database, clinic)
    best, latest, later = await _scores(database, clinic, patient.id, visit.id, 6, 10, 12)
    async with session(database, clinic) as s:
        first = await raise_neuro_warning(s, "nihss-rise", best.id, latest.id, "NIHSS 6 to 10")
        second = await raise_neuro_warning(s, "nihss-rise", best.id, later.id, "NIHSS 6 to 12")
        await s.commit()
    async with session(database, clinic) as s:
        seen = await acknowledge_neuro_warning(s, first.id)
        await s.commit()
    async with session(database, clinic) as s:
        with pytest.raises(fs.InvalidTransition) as twice:
            await acknowledge_neuro_warning(s, first.id)
    assert twice.value.current_state == "acknowledged"
    mitigation = _rows(admin_engine, "SELECT action_text, ext_reason, author_practitioner_id, "
                       "date FROM clinical.detected_issue_mitigation WHERE "
                       "detected_issue_id = :d", d=first.id)
    assert [(m.action_text, m.author_practitioner_id) for m in mitigation] == [
        ("Acknowledged", clinic["practitioner"])]
    async with session(database, clinic) as s:
        gone = await withdraw_neuro_warning(s, first.id)            # acknowledged, then withdrawn
        await withdraw_neuro_warning(s, second.id)
        await s.commit()
    assert gone.version > seen.version
    for w in (first, second):
        async with session(database, clinic) as s:
            with pytest.raises(fs.InvalidTransition) as again:
                await withdraw_neuro_warning(s, w.id)
        assert again.value.current_state == "withdrawn"
    async with session(database, clinic) as s:
        with pytest.raises(fs.InvalidTransition) as late:
            await acknowledge_neuro_warning(s, second.id)
    assert late.value.current_state == "withdrawn"
    async with session(database, clinic) as s:
        listed = await neuro_warnings(s, visit.id)
    assert {w.id for w in listed} == {first.id, second.id}         # both stay in the list
    by_id = {w.id: w for w in listed}
    assert by_id[first.id].acknowledged_by_user_id == clinic["user"]
    assert by_id[first.id].acknowledged_at is not None
    assert by_id[first.id].withdrawn_by_user_id == clinic["user"]
    assert by_id[second.id].acknowledged_at is None and by_id[second.id].withdrawn_at is not None


async def test_only_deterioration_warnings_are_handled_here(
        database: Database, clinic: dict[str, Any]) -> None:
    async with session(database, clinic) as s:
        with pytest.raises(fs.ResourceNotFound):
            await acknowledge_neuro_warning(s, uuid.uuid4())
