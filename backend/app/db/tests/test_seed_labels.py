"""The demo seed and the one sensitivity-label list (app.core.sensitivity), on a database seeded
as a reset seeds it: every demo record carrying a label (PSY aside) is on a chart whose care
team includes the demo clinicians, so the chart reads (lab results, care gaps, history search)
show each of them every demo record but PSY ones; over the 13 days the window books too.
Synthetic data only."""
from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.access import chart_access
from app.core.deps import CLINIC_A, FACILITY_A, CurrentUser
from app.core.sensitivity import SENSITIVE_LABELS
from app.db import care_gaps as cg
from app.db import history_search as hs
from app.db import labelled_records, timeline
from app.db.seed import demo, starter
from app.db.seed.starter import sid
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_demo import RESET_AT
from app.db.tests.test_seed_history import _as_migrator
from app.db.tests.test_seed_stroke import seeded

__all__ = ["migrator_engine", "seeded"]      # fixtures, used by name
pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

#: The eight labels other than PSY. A demo record carrying one needs its clinicians on the care
#: team; one labelled SUD or ETH shows to no one, which the reads check below would catch.
LABELS = [label for label in SENSITIVE_LABELS if label != "PSY"]
#: The demo clinicians: (user n, role).
CLINICIANS = ((3, "MD"), (6, "APP"), (5, "RN"), (2, "MA"))
#: Every demo patient: the shown ones, pack 2's and the stroke patients.
PATIENTS = [sid(demo.PATIENT, n) for n in range(1, 23)]
#: The demo records that carry one of LABELS, as (table, patient n), and so the charts whose care
#: team must hold the demo clinicians. None today: David Nguyen's chart (6) is restricted (R on
#: the patient, D37, opened by break-glass) and none of his records carries a label.
LABELLED: set[tuple[str, int]] = set()
#: The record tables the chart reads look at, each with its patient column.
TABLES = {"condition": "subject_patient_id", "medication_request": "subject_patient_id",
          "observation": "subject_patient_id", "diagnostic_report": "subject_patient_id",
          "encounter": "subject_patient_id", "procedure": "subject_patient_id",
          "immunization": "patient_id", "appointment": "subject_patient_id"}


def _labelled(db: Session) -> set[tuple[str, int]]:
    """(table, patient n) of every demo record carrying one of LABELS (the demo patients only:
    other tests' rows may share the database)."""
    numbers = {p: n for n, p in enumerate(PATIENTS, start=1)}
    found = set()
    for table, column in TABLES.items():
        rows = db.execute(text(
            f"SELECT DISTINCT {column} FROM clinical.{table} "  # noqa: S608 (fixed names)
            f"WHERE meta_security && CAST(:labels AS varchar[]) "
            f"  AND {column} = ANY(CAST(:patients AS uuid[]))"),
            {"labels": LABELS, "patients": PATIENTS})
        found |= {(table, numbers[r[0]]) for r in rows}
    return found


def _care_team(db: Session, patient: uuid.UUID) -> set[uuid.UUID]:
    """The demo users on the patient's current care team, by user or by their practitioner."""
    return set(db.execute(text(
        "SELECT u.id FROM admin.app_user u JOIN admin.care_team_member m "
        "  ON m.user_id = u.id OR m.practitioner_id = u.practitioner_id "
        "WHERE m.patient_id = :p AND m.period_start <= current_date "
        "  AND (m.period_end IS NULL OR m.period_end >= current_date)"), {"p": patient}
        ).scalars())


def _check(db: Session) -> None:
    labelled = _labelled(db)
    assert labelled == LABELLED, sorted(labelled)
    clinicians = {sid(demo.DEMO_USER, n) for n, _ in CLINICIANS}
    for _, n in labelled:
        assert clinicians <= _care_team(db, sid(demo.PATIENT, n)), n


def test_every_labelled_demo_record_is_on_its_clinicians_care_team(
        seeded: None, migrator_engine: Engine) -> None:
    with Session(migrator_engine) as db, db.begin():
        starter._set_clinic(db, CLINIC_A)
        _check(db)
        restricted = db.execute(text(
            "SELECT id FROM clinical.patient WHERE meta_security && CAST(:r AS varchar[]) "
            "  AND id = ANY(CAST(:patients AS uuid[]))"),
            {"r": list(SENSITIVE_LABELS), "patients": PATIENTS}).scalars().all()
        assert sid(demo.PATIENT, 6) in restricted            # David Nguyen's chart
    # The seed restricts his chart only (other tests may restrict a demo chart in this database).
    assert [p.n for p in demo.SHOWN_PATIENTS if p.restricted] == [6]


def test_the_window_adds_no_labelled_record(seeded: None, migrator_engine: Engine) -> None:
    with Session(migrator_engine) as db:
        db.begin()
        starter._set_clinic(db, CLINIC_A)
        demo.book_window(db, RESET_AT)
        _check(db)
        db.rollback()


def test_the_demo_clinicians_see_every_demo_record_but_psy_ones(
        seeded: None, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each demo clinician's lab results, care gaps and history-search matches on every demo
    chart they may open, with the one function (labelled_records.sees_label), equal those with
    every label but PSY shown."""
    searches = [hs.HistoryFilter(conditions=(hs.ConditionCriterion(code),))
                for code in ("E11", "I10", "E78")] + [
        hs.HistoryFilter(medications=(hs.MedicationCriterion("6809"),)),
        hs.HistoryFilter(labs=(hs.LabCriterion("4548-4"),)),
        hs.HistoryFilter(labs=(hs.LabCriterion("4548-4", "ge", Decimal(9), "%",
                                               latest_only=True),))]

    async def reads(user: CurrentUser) -> dict[str, Any]:
        engine = _as_migrator()
        try:
            async with AsyncSession(engine) as db, db.begin():
                await db.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"),
                                 {"t": str(CLINIC_A)})
                out: dict[str, Any] = {}
                for patient in PATIENTS:
                    if not (await chart_access(db, user, patient)).allowed:
                        continue
                    found = await timeline.patient_timeline(db, patient, user=user)
                    out[f"results {patient}"] = sorted(
                        str(i.resource_id) for i in found.items if i.kind == "result")
                    out[f"gaps {patient}"] = await cg.care_gaps(db, patient, user=user)
                for n, f in enumerate(searches):
                    page = await hs.search_by_history(db, f, user=user)
                    out[f"search {n}"] = (page.count, page.items)
                return out
        finally:
            await engine.dispose()

    async def all_but_psy(db: Any, user: Any, patient_id: Any, label: str) -> bool:
        return label != "PSY"

    for n, role in CLINICIANS:
        user = CurrentUser(id=sid(demo.DEMO_USER, n), organization_id=CLINIC_A,
                           roles=frozenset({role}), facility_ids=frozenset({FACILITY_A}),
                           display_name="Demo clinician")
        now = asyncio.run(reads(user))
        with monkeypatch.context() as m:
            m.setattr(labelled_records, "sees_label", all_but_psy)
            every_but_psy = asyncio.run(reads(user))
        assert now == every_but_psy, role
        assert any(k.startswith("results") and v for k, v in now.items()), role
