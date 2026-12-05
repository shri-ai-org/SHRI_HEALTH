"""James Wilson's signed notes quote only readings recorded before they were signed: each of his
three peak flows (410, 500 and 530 L/min) is measured in the room at its visit and recorded
before the note that quotes it is signed (the note is signed 40 minutes after the visit starts,
``history._past_visit``). In the table and in the seeded rows. Synthetic data only."""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.db.seed import demo, history, results
from app.db.seed.starter import sid
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_results import _load

__all__ = ["migrator_engine"]       # a fixture, used by name
JAMES = 4
PEAK_FLOW = "19935-6"
SIGNED_AFTER_START = dt.timedelta(minutes=40)    # history._past_visit signs the note then
QUOTED = re.compile(r"Peak flow (\d+) L/min")


def _quotes() -> list[tuple[history.PastVisit, Decimal]]:
    found = []
    for v in history.HISTORY[JAMES].visits:
        text_ = " ".join((v.subjective, v.objective, v.assessment, v.plan, v.instructions))
        found += [(v, Decimal(q)) for q in QUOTED.findall(text_)]
    return found


def test_each_quoted_peak_flow_is_recorded_before_its_note_is_signed() -> None:
    quotes = _quotes()
    assert [q for _, q in quotes] == [410, 500, 530]
    for visit, quoted in quotes:
        signed = visit.start + SIGNED_AFTER_START
        reading = [s for s in results.STUDIES if s.patient == JAMES and s.code == PEAK_FLOW
                   and s.done[0] == visit.day and Decimal(dict(s.values)[PEAK_FLOW]) == quoted]
        assert len(reading) == 1, visit.day
        assert results.performed(reading[0]) < results.issued(reading[0]) < signed, visit.day


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_the_seeded_notes_are_signed_after_their_peak_flows(
        migrator_engine: Engine, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db)
    _load()
    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT o.value_quantity_value, o.effective_date_time, o.issued, n.date "
            "FROM clinical.observation o JOIN clinical.composition n "
            "ON n.encounter_id = o.encounter_id AND n.status = 'final' "
            "WHERE o.subject_patient_id = :p AND o.code_code = :c "
            "ORDER BY o.effective_date_time"),
            {"p": sid(demo.PATIENT, JAMES), "c": PEAK_FLOW}).all()
    assert [r[0] for r in rows] == [410, 500, 530]
    for value, effective, issued, signed in rows:
        assert effective < issued < signed, value
