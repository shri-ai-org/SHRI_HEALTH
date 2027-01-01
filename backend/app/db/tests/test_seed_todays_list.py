"""Today's visits (``demo.TODAYS_VISITS``, Vimal's list on #85, 29 Dec): the order, who is off
the list, and a full chart for everyone on it: problems, allergies or a "no known allergies"
statement, medications, a vitals trend, labs, at least two signed past notes, an imaging report
with an image or a DICOM case (Gerald Whitaker and Leonard Haskins have had cases since 29 Dec,
so ``NO_IMAGE_YET`` is empty), insurance and a reason for today's visit. The tables are
checked without a database; then a seeded database is checked for every patient on the list,
so a patient appended later (another seed module) is checked the same way. The images
themselves are private (D131): only the report and its slot are checked here. Synthetic data
only."""
from __future__ import annotations

import pytest
from sqlalchemy import Engine, text

from app.db.models import systems
from app.db.seed import bleeds, cases, demo, results, stroke
from app.db.seed.starter import sid
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_bleeds import load_bleeds
from app.db.tests.test_seed_stroke import seeded

__all__ = ["migrator_engine", "seeded"]      # fixtures, used by name

LORRAINE, GERALD, LEONARD = 22, 20, 21
ROBERT, PATRICIA, LINDA, MARIA, JAMES = 2, 5, 3, 7, 4
#: The nine brain-bleed patients of #870 (``seed/bleeds.py``), after James.
BLEEDS = tuple(range(23, 32))
#: The three breast cancer patients of #870 (``seed/breast_stroke.py``), not on today's list.
BREAST = (33, 34, 35)
#: The first four lung cancer patients of #870 (``seed/lung.py``), not on today's list.
LUNG = (36, 37, 38, 39)


# ---------------------------------------------------------------------------------- the tables
def test_the_order_is_vimals_and_nobody_else_is_booked_today() -> None:
    assert demo.VISIT_ORDER == (LORRAINE, GERALD, LEONARD, ROBERT, PATRICIA, LINDA, MARIA, JAMES,
                                *BLEEDS)
    today = demo.todays_patients()
    assert set(today) == set(demo.VISIT_ORDER)
    # Off the list, charts kept: no visit today, and no demo-layer patient but the five above.
    off = {1, 6, 8, 9, 10}
    assert off.isdisjoint(demo.VISIT_ORDER)
    assert {p.n for p in demo.PATIENTS if p.visit is not None} == {
        ROBERT, PATRICIA, LINDA, MARIA, JAMES}
    assert {p.n for p in demo.PATIENTS} >= off


def test_everyone_on_the_list_has_a_visit_type_a_provider_and_a_reason() -> None:
    for n, p in demo.todays_patients().items():
        assert p.visit is not None, n
        assert (p.reason or demo.DEMO_DAY_REASONS.get(n)), n


def _image_slots() -> set[int]:
    """Patients with an imaging report the image manifest can name (``SeedImage.fits``: the
    patient, the report's LOINC and the study's day): the history's radiology studies and the
    stroke patients' scans."""
    slots = {s.patient for s in results.STUDIES if s.category == "RAD"}
    slots |= {p.chart.person.n for _, p, _ in stroke.scan_ids()}
    slots |= {p.chart.person.n for _, p, _ in bleeds.scan_ids()}
    return slots


#: Patients on the list with neither a picture on the server nor a DICOM case (Anand's rule of
#: 29 Dec: never invent an image). Empty since Vimal's cases of 29 Dec: Gerald Whitaker's and
#: Leonard Haskins's brain MRIs (``gerald-mr-1``, ``leonard-mr-1``). A new gap goes here.
NO_IMAGE_YET: frozenset[int] = frozenset()


def test_everyone_on_the_list_has_an_imaging_report_with_an_image_or_a_case() -> None:
    """The report (text) for everyone; an image on the server (Vimal's manifest, counted by
    the server check) or a DICOM case for everyone but the known gap above."""
    from app.db.tools import server_check

    assert [n for n in demo.VISIT_ORDER if n not in _image_slots()] == []
    with_image = {n for n, count in server_check.IMAGES.items() if count} | {
        c.patient for c in cases.CASES.values()}
    missing = {n for n in demo.VISIT_ORDER if n not in with_image}
    assert missing == NO_IMAGE_YET                 # a gap closed or a new one: update the list
    # Lorraine's 2021 head CT, the nine #870 head CTs, Vimal's four of 29 Dec (Gerald's and
    # Leonard's brain MRIs, Linda's lumbar MRI, Maria's chest CT), the three #870
    # mammograms of the breast cancer patients and the four lung cancer patients' chest CTs
    # (both off today's list), one case each
    assert {c.patient for c in cases.CASES.values()} == {LORRAINE, *BLEEDS, GERALD, LEONARD,
                                                        LINDA, MARIA, *BREAST, *LUNG}
    assert len({c.patient for c in cases.CASES.values()}) == len(cases.CASES)


# ------------------------------------------------------------------------- on a seeded database
COMPLETENESS = text("""
SELECT
  (SELECT count(*) FROM clinical.condition c JOIN clinical.condition_category k
     ON k.condition_id = c.id AND k.category_code = 'problem-list-item'
   WHERE c.subject_patient_id = :p
     AND c.verification_status IS DISTINCT FROM 'entered-in-error') AS problems,
  (SELECT count(*) FROM clinical.allergy_intolerance a WHERE a.patient_id = :p
     AND a.verification_status IS DISTINCT FROM 'entered-in-error'
     AND a.clinical_status = 'active') AS allergies,
  (SELECT count(*) FROM clinical.medication_request m WHERE m.subject_patient_id = :p
     AND m.intent IN ('plan', 'order')
     AND m.status NOT IN ('draft', 'entered-in-error')) AS medications,
  (SELECT count(DISTINCT (o.effective_date_time AT TIME ZONE 'UTC')::date)
   FROM clinical.observation o JOIN clinical.observation_category k
     ON k.observation_id = o.id AND k.category_code = 'vital-signs'
   WHERE o.subject_patient_id = :p AND o.status <> 'entered-in-error') AS vital_days,
  (SELECT count(*) FROM clinical.diagnostic_report r JOIN clinical.diagnostic_report_category k
     ON k.diagnostic_report_id = r.id AND k.category_code = 'LAB'
   WHERE r.subject_patient_id = :p AND r.status = 'final') AS labs,
  (SELECT count(*) FROM clinical.diagnostic_report r JOIN clinical.diagnostic_report_category k
     ON k.diagnostic_report_id = r.id AND k.category_code = 'RAD'
   WHERE r.subject_patient_id = :p AND r.status = 'final') AS imaging,
  (SELECT count(*) FROM clinical.composition n WHERE n.subject_patient_id = :p
     AND n.status IN ('final', 'amended')
     AND EXISTS (SELECT 1 FROM clinical.composition_attester a
                 WHERE a.composition_id = n.id)) AS signed_notes,
  (SELECT count(*) FROM clinical.coverage v WHERE v.beneficiary_patient_id = :p
     AND v.status = 'active') AS coverages,
  (SELECT r.reason_code_text FROM clinical.appointment a JOIN clinical.appointment_reason r
     ON r.appointment_id = a.id WHERE a.id = :a
     AND (a.start AT TIME ZONE :zone)::date = :day) AS reason
""")
#: The fewest of each a chart on today's list may have (a trend needs several readings).
AT_LEAST = {"problems": 1, "allergies": 1, "medications": 1, "vital_days": 3, "labs": 1,
            "imaging": 1, "signed_notes": 2, "coverages": 1}


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_every_chart_on_todays_list_is_complete(seeded: None, admin_engine: Engine) -> None:
    load_bleeds()                                   # the #870 patients' charts (seeded: stroke)
    gaps: dict[int, list[str]] = {}
    with admin_engine.connect() as c:
        for n in demo.VISIT_ORDER:
            row = c.execute(COMPLETENESS, {
                "p": sid(demo.PATIENT, n), "a": sid(demo.APPOINTMENT, n),
                "zone": demo.CLINIC_ZONE.key, "day": demo.DEMO_DAY}).one()._asdict()
            short = [k for k, least in AT_LEAST.items() if row[k] < least]
            if not row["reason"]:
                short.append("reason")
            if short:
                gaps[n] = short
    assert gaps == {}


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_the_stroke_patients_record_no_known_allergies_as_the_contract_does(
        seeded: None, admin_engine: Engine) -> None:
    """SNOMED CT 716186003, as rooming's "No known allergies" button sends it (AllergyCreate):
    active, confirmed, at the last past visit; one each, and a rerun adds none."""
    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT a.patient_id, a.code_system, a.code_code, a.code_display, a.code_text, "
            "a.clinical_status, a.verification_status, a.encounter_id IS NOT NULL AS at_visit "
            "FROM clinical.allergy_intolerance a WHERE a.patient_id = ANY(:ps)"),
            {"ps": [sid(demo.PATIENT, n) for n in (GERALD, LEONARD, LORRAINE)]}).all()
    assert sorted(r.patient_id for r in rows) == sorted(
        sid(demo.PATIENT, n) for n in (GERALD, LEONARD, LORRAINE))
    assert {tuple(r)[1:] for r in rows} == {
        (systems.SNOMED, "716186003", "No known allergy", "No known allergies", "active",
         "confirmed", True)}
