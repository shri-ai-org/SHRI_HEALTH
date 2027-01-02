"""The seeded reports' accession numbers and radiologists (``app.db.seed.reports``; Vimal on #85,
2 Jan): the rules without a database, then every report a reset writes on a seeded database.
Synthetic data only."""
from __future__ import annotations

import datetime as dt
import re
import uuid
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from app.core.deps import CLINIC_A
from app.db import fhir_store as fs
from app.db.seed import names, reports
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_seed import migrator_engine
from app.db.tests.test_seed_bleeds import seeded
from app.db.tests.test_seed_lung import seeded_all

__all__ = ["migrator_engine", "seeded", "seeded_all"]      # fixtures, used by name
ACCESSION = re.compile(r"^(LAB|RAD)[0-9]{6}-[0-9]{6}$")
SEED = Path(reports.__file__).parent
REALM_SCRIPT = Path(__file__).resolve().parents[4] / "infra" / "keycloak" / "reset-demo-users.sh"


def _report(category: str, at: dt.datetime, report_id: uuid.UUID | None = None) -> fs.ReportIn:
    some = uuid.UUID(int=0)
    return fs.ReportIn(patient_id=some, encounter_id=some, order_id=some, category=category,
                       code=fs.Coded("http://loinc.org", "4548-4", "HbA1c"), effective=at,
                       issued=at, performer_organization_id=some, results=(),
                       id=report_id or uuid.uuid4())


def test_an_accession_number_is_its_kind_its_clinic_day_and_six_digits() -> None:
    # 03:30 UTC on 23 Sep is still 22 Sep in San Jose, the day on the report.
    at = dt.datetime(2026, 9, 23, 3, 30, tzinfo=dt.UTC)
    lab, rad = _report("LAB", at), _report("RAD", at)
    assert ACCESSION.match(reports.accession(lab)) and reports.accession(lab)[:9] == "LAB260922"
    assert reports.accession(rad)[:9] == "RAD260922"
    assert len(reports.accession(rad)) == 16 <= 60                 # the contract's limit
    again = _report("LAB", at, lab.id)
    assert reports.accession(again) == reports.accession(lab)     # a reset writes the same one


def test_an_imaging_report_is_signed_by_a_radiologist_and_a_lab_report_by_no_one() -> None:
    at = dt.datetime(2026, 9, 22, 17, 0, tzinfo=dt.UTC)
    signed = {reports.radiologist(_report("RAD", at)) for _ in range(200)}
    assert signed == set(reports.RADIOLOGISTS)                   # each of them signs some
    assert reports.radiologist(_report("LAB", at)) is None


def test_a_report_that_names_them_keeps_its_own() -> None:
    at = dt.datetime(2026, 9, 22, 17, 0, tzinfo=dt.UTC)
    given = replace(_report("RAD", at), accession_number="A-1",
                    interpreter_name="Someone Else, MD")
    assert (reports.labelled(given).accession_number,
            reports.labelled(given).interpreter_name) == ("A-1", "Someone Else, MD")
    filled = reports.labelled(_report("RAD", at))
    assert filled.accession_number and filled.interpreter_name in reports.RADIOLOGISTS
    assert reports.labelled(_report("LAB", at)).interpreter_name is None


def test_a_report_without_its_fixed_id_is_refused() -> None:
    report = replace(_report("LAB", dt.datetime.now(dt.UTC)), id=None)
    with pytest.raises(ValueError, match="fixed ID"):
        reports.labelled(report)


def test_the_radiologists_names_are_realistic_invented_and_clash_with_no_one() -> None:
    """D112: realistic invented names, letters only, none a team member's or a famous person's,
    and no first or last name used anywhere else in the seed or the realm script."""
    elsewhere = "\n".join(p.read_text() for p in SEED.glob("*.py") if p.name != "reports.py")
    elsewhere += REALM_SCRIPT.read_text()
    assert len(set(reports.RADIOLOGISTS)) == len(reports.RADIOLOGISTS)
    for signer in reports.RADIOLOGISTS:
        full, credential = signer.split(", ")
        given, family = full.split(" ")
        assert credential == "MD" and given.isalpha() and family.isalpha(), signer
        assert names.normalize(given) not in names.TEAM, signer
        assert f"{given} {family}".lower() not in names.FAMOUS, signer
        assert family not in names.RESERVED_SURNAMES, signer
        for part in (given, family):
            assert not re.search(rf"\b{part}\b", elsewhere), (signer, part)


@SKIP_WITHOUT_DATABASE
@pytest.mark.db
def test_every_seeded_report_has_its_own_accession_number_and_every_scan_its_signer(
        seeded_all: None, admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        rows = c.execute(text(
            "SELECT k.category_code, r.ext_accession_number, r.ext_interpreter_name FROM "
            "clinical.diagnostic_report r JOIN clinical.diagnostic_report_category k ON "
            "k.diagnostic_report_id = r.id WHERE r.tenant_id = :t AND k.category_code IN ('LAB', "
            "'RAD')"), {"t": CLINIC_A}).all()
    assert len(rows) > 300
    numbers = [r.ext_accession_number for r in rows]
    assert all(n and ACCESSION.match(n) for n in numbers)
    assert len(set(numbers)) == len(numbers)                       # no two share one
    assert all(n.startswith(r.category_code) for n, r in zip(numbers, rows, strict=True))
    assert {r.ext_interpreter_name for r in rows if r.category_code == "RAD"} == set(
        reports.RADIOLOGISTS)
    assert {r.ext_interpreter_name for r in rows if r.category_code == "LAB"} == {None}
