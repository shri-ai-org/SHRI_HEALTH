"""The read helpers show the whole chart once a patient may be opened (D138 (2)), against a live
database as shri_app: one clinic with two facilities, a clinician at only one of them, and a
patient seen at both whose diabetes, HbA1c, medication, allergy, vaccine and vital signs were
recorded on the visit at the other facility. The clinician reads all of it; a clinician at both
facilities, or with no facility limit, reads exactly the same. Restricted charts behave as
before (break-glass, D37). Whether a patient may be opened at all is core's chart check (D138
(1)), never these helpers: they only ask it. Lists across patients (history search) still keep
to patients at the user's facilities (D138 (4)). Synthetic data only."""
from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import Database
from app.core.deps import CurrentUser
from app.core.errors import Forbidden
from app.db import fhir_store as fs
from app.db import history_search as hs
from app.db import timeline as tl
from app.db.care_gaps import care_gaps
from app.db.models import systems
from app.db.models.fhir.clinical import Immunization
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_fhir_store import _create, clinic, database, session
from app.db.tests.test_fhir_store_visits import _facility
from app.db.tests.test_history_search import _lab, _second_facility

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["_facility", "clinic", "database"]   # fixtures, used by name

STORE = fs.SqlFhirStore()
NOW = dt.datetime.now(dt.UTC).replace(microsecond=0)
DIABETES = fs.Coded(systems.ICD10CM, "E11.9", "Type 2 diabetes mellitus without complications")
METFORMIN = fs.Coded(systems.RXNORM, "861007", "metformin hydrochloride 500 MG Oral Tablet")
PENICILLIN = fs.Coded(systems.RXNORM, "7980", "Penicillin G")
E11 = hs.HistoryFilter(conditions=(hs.ConditionCriterion("E11", True),))
FILTERS = {
    "condition": E11,
    "lab": hs.HistoryFilter(labs=(hs.LabCriterion("4548-4", comparator="gt", value=Decimal(8),
                                                  unit="%"),)),
    "medication": hs.HistoryFilter(medications=(hs.MedicationCriterion("861007"),)),
    "visit reason": hs.HistoryFilter(visit_reasons=("diabetes",)),
}


def _user(clinic: dict[str, Any], facilities: frozenset[uuid.UUID]) -> CurrentUser:
    return CurrentUser(id=clinic["user"], organization_id=clinic["tenant"],
                       roles=frozenset({"MD"}), facility_ids=facilities,
                       display_name="Priya Raman")


async def _visit(s: Any, clinic: dict[str, Any], patient: uuid.UUID, facility: uuid.UUID,
                 reason: str, days_ago: int) -> uuid.UUID:
    """A finished visit at the facility, ``days_ago`` days ago."""
    start = NOW - dt.timedelta(days=days_ago)
    enc = await STORE.create_encounter(s, fs.EncounterIn(
        patient_id=patient, facility_id=facility, started_at=start,
        participants=(fs.ParticipantIn(practitioner_id=clinic["practitioner"]),),
        reasons=(fs.Coded(text=reason),)))
    await STORE.set_encounter_status(s, enc.id, "in-progress", at=start)
    await STORE.set_encounter_status(s, enc.id, "finished", at=start + dt.timedelta(minutes=30))
    return enc.id


@pytest.fixture
async def chart(database: Database, clinic: dict[str, Any], app_engine: Engine,
                admin_engine: Engine) -> dict[str, Any]:
    """Margaret Ellison: a knee visit at the user's facility (here) and a diabetes visit at the
    other one (there), where everything diabetic about her was recorded. Nora Whitfield: seen
    only there."""
    here, there = clinic["facility"], _second_facility(app_engine, clinic)
    patient = (await _create(database, clinic, birth_date=dt.date(1958, 3, 14),
                             names=(fs.Name(use="official", family="Ellison",
                                            given=("Margaret",)),))).id
    elsewhere = (await _create(database, clinic, birth_date=dt.date(1961, 7, 2),
                               names=(fs.Name(use="official", family="Whitfield",
                                              given=("Nora",)),))).id
    async with session(database, clinic) as s:
        knee = await _visit(s, clinic, patient, here, "Knee pain", 20)
        sugar = await _visit(s, clinic, patient, there, "Diabetes follow-up", 40)
        nora = await _visit(s, clinic, elsewhere, there, "Diabetes follow-up", 30)
        diagnosis = await STORE.add_encounter_diagnosis(s, sugar, fs.DiagnosisIn(DIABETES))
        await STORE.add_encounter_diagnosis(s, nora, fs.DiagnosisIn(DIABETES))
        medication = (await STORE.record_medication(s, fs.MedicationIn(
            patient_id=patient, medication=METFORMIN, dosage_text="1 tablet twice daily",
            encounter_id=sugar))).id
        allergy = (await STORE.create_allergy(s, fs.AllergyIn(
            patient_id=patient, code=PENICILLIN, categories=("medication",),
            encounter_id=sugar))).id
        vitals = await STORE.record_vitals(s, patient, sugar, (
            fs.VitalIn("blood-pressure", systolic=fs.Measured(Decimal(142), "mm[Hg]"),
                       diastolic=fs.Measured(Decimal(88), "mm[Hg]")),),
            effective_at=NOW - dt.timedelta(days=40, minutes=-5))
        shot = Immunization(status="completed", vaccine_code_system=systems.CVX,
                            vaccine_code_code="140", vaccine_code_display="Influenza, seasonal",
                            patient_id=patient, encounter_id=sugar, primary_source=True,
                            occurrence_date_time=NOW - dt.timedelta(days=40))
        s.add(shot)
        await s.commit()
    a1c = await _lab(database, clinic, admin_engine, patient, sugar,
                     NOW - dt.timedelta(days=40), "8.4")
    condition = diagnosis.condition.id
    return {"patient": patient, "elsewhere": elsewhere, "here": here, "there": there,
            "knee": knee, "sugar": sugar, "a1c": a1c, "diagnosis": condition,
            "there_records": {sugar, medication, allergy, shot.id, a1c, vitals[0].id}}


def _users(clinic: dict[str, Any], chart: dict[str, Any]) -> dict[str, CurrentUser]:
    """A clinician at one facility, at both, and one whose role has no facility, which core's
    sign-in reads as every facility of the clinic (core.session)."""
    both = frozenset({chart["here"], chart["there"]})
    return {"one facility": _user(clinic, frozenset({chart["here"]})),
            "both facilities": _user(clinic, both),
            "no facility limit": _user(clinic, both)}


async def _whole_chart(database: Database, clinic: dict[str, Any], patient: uuid.UUID,
                       user: CurrentUser) -> dict[str, Any]:
    async with session(database, clinic) as s:
        found = await tl.patient_timeline(s, patient, user=user)
        series = await tl.lab_series(s, patient, "4548-4", user=user)
        gaps = await care_gaps(s, patient)
    return {"items": {i.resource_id: i.kind for i in found.items},
            "series": [p.observation_id for p in series.points],
            "gaps": {g.rule_code: {r.resource_id for r in (*g.evidence, *g.population_evidence)}
                     for g in gaps}}


async def _found_by(database: Database, clinic: dict[str, Any], patient: uuid.UUID,
                    user: CurrentUser) -> dict[str, list[uuid.UUID]]:
    """For each history criterion, the records of the patient it matched (absent: not found)."""
    found = {}
    async with session(database, clinic) as s:
        for name, f in FILTERS.items():
            page = await hs.search_by_history(s, f, user=user)
            for hit in page.items:
                if hit.patient_id == patient:
                    found[name] = [r for m in hit.matches for r in m.resource_ids]
    return found


# ====================================================================== D138 (2): the whole chart
async def test_a_one_facility_clinician_reads_the_whole_chart(
        database: Database, clinic: dict[str, Any], chart: dict[str, Any]) -> None:
    user = _users(clinic, chart)["one facility"]
    seen = await _whole_chart(database, clinic, chart["patient"], user)
    assert {chart["knee"], *chart["there_records"]} <= set(seen["items"])
    assert seen["items"][chart["sugar"]] == "encounter"
    assert seen["series"] == [chart["a1c"]]
    assert chart["diagnosis"] in seen["gaps"]["diabetes-hba1c"]    # her diabetes, from there
    assert chart["a1c"] in seen["gaps"]["diabetes-hba1c"]
    found = await _found_by(database, clinic, chart["patient"], user)
    assert set(found) == set(FILTERS)
    assert chart["diagnosis"] in found["condition"] and chart["a1c"] in found["lab"]
    assert chart["sugar"] in found["visit reason"]


async def test_every_facility_set_reads_the_same_chart(
        database: Database, clinic: dict[str, Any], chart: dict[str, Any]) -> None:
    """One facility, both, or no facility limit: the same items, series, gaps and matches."""
    seen = {name: (await _whole_chart(database, clinic, chart["patient"], user),
                   await _found_by(database, clinic, chart["patient"], user))
            for name, user in _users(clinic, chart).items()}
    first, *rest = seen.values()
    assert all(other == first for other in rest), seen.keys()


# ====================================================================== D138 (3): restricted
async def test_a_restricted_chart_still_needs_break_glass(
        database: Database, clinic: dict[str, Any], chart: dict[str, Any],
        admin_engine: Engine) -> None:
    patient = chart["patient"]
    with admin_engine.begin() as c:
        c.execute(text("UPDATE clinical.patient SET meta_security = ARRAY['R']::varchar[] "
                       "WHERE id = :p"), {"p": patient})
    for user in _users(clinic, chart).values():
        for read in (tl.patient_timeline, tl.lab_series):
            async with session(database, clinic) as s:
                with pytest.raises(Forbidden) as refused:
                    if read is tl.lab_series:
                        await tl.lab_series(s, patient, "4548-4", user=user)
                    else:
                        await tl.patient_timeline(s, patient, user=user)
            assert refused.value.code == "break-glass-required"
        assert await _found_by(database, clinic, patient, user) == {}    # page and count
    now = dt.datetime.now(dt.UTC)
    with admin_engine.begin() as c:
        c.execute(text("INSERT INTO audit.break_glass_access (id, tenant_id, patient_id, "
                       "user_id, reason_code, granted_at, expires_at) VALUES (:i, :t, :p, :u, "
                       "'emergency-care', :g, :e)"),
                  {"i": uuid.uuid4(), "t": clinic["tenant"], "p": patient,
                   "u": clinic["user"], "g": now - dt.timedelta(minutes=1),
                   "e": now + dt.timedelta(hours=4)})
    user = _users(clinic, chart)["one facility"]
    seen = await _whole_chart(database, clinic, patient, user)
    assert chart["there_records"] <= set(seen["items"])                # the grant: all of it
    assert await _found_by(database, clinic, patient, user) == {}      # lists: never, D125


async def test_a_psy_labelled_record_stays_hidden_from_every_facility_set(
        database: Database, clinic: dict[str, Any], chart: dict[str, Any],
        admin_engine: Engine) -> None:
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE clinical.observation SET meta_security = ARRAY['PSY']::varchar[] "
                       "WHERE id = :o"), {"o": chart["a1c"]})
    for user in _users(clinic, chart).values():
        seen = await _whole_chart(database, clinic, chart["patient"], user)
        assert chart["a1c"] not in seen["items"] and seen["series"] == []
        assert "lab" not in await _found_by(database, clinic, chart["patient"], user)


# ====================================================================== D138 (1) and (4)
async def test_opening_a_patient_is_the_chart_checks_alone(
        database: Database, clinic: dict[str, Any], chart: dict[str, Any],
        monkeypatch: pytest.MonkeyPatch) -> None:
    """Nora was never seen at the clinician's facility. Whether she may be opened is core's
    check (D138 (1), Thulasi's): the helpers ask it for her and do whatever it says, and add no
    access of their own. Lists never show her (D138 (4))."""
    user = _users(clinic, chart)["one facility"]
    asked = []

    async def refuses_elsewhere(db: Any, who: CurrentUser, patient: uuid.UUID) -> None:
        asked.append(patient)
        if patient == chart["elsewhere"]:
            raise Forbidden("patient-not-at-your-facilities")

    monkeypatch.setattr(tl, "ensure_chart_access", refuses_elsewhere)
    for read in ("timeline", "series"):
        async with session(database, clinic) as s:
            with pytest.raises(Forbidden):
                if read == "series":
                    await tl.lab_series(s, chart["elsewhere"], "4548-4", user=user)
                else:
                    await tl.patient_timeline(s, chart["elsewhere"], user=user)
    assert asked == [chart["elsewhere"], chart["elsewhere"]]
    seen = await _whole_chart(database, clinic, chart["patient"], user)  # she may be opened
    assert chart["there_records"] <= set(seen["items"])
    assert await _found_by(database, clinic, chart["elsewhere"], user) == {}
    both = _users(clinic, chart)["both facilities"]
    assert set(await _found_by(database, clinic, chart["elsewhere"], both)) == {
        "condition", "visit reason"}


async def test_a_user_with_no_facility_lists_nobody(
        database: Database, clinic: dict[str, Any], chart: dict[str, Any]) -> None:
    nobody = _user(clinic, frozenset())
    assert await _found_by(database, clinic, chart["patient"], nobody) == {}
