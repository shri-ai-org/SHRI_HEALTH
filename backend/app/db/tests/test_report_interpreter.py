"""The radiology report's accession number and signing radiologist (migration 0062; Vimal's list of
30 Dec, item 3; contract #954's `accessionNumber` and `signedBy`), on a live database, as the
API's role.

What it proves: record_report stores both, trimmed, and leaves both empty when it isn't given
them (a lab report, or a report filed before 0062); a blank or too long value is refused before
anything is written, and the database refuses an untrimmed or empty one written another way;
once the report is final the guard keeps both as they are, as every other column, while an
amended report may change them. Synthetic data only.
"""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.core.db import Database
from app.db import fhir_store as fs
from app.db.models import systems
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_care_gaps import _organization, _patient
from app.db.tests.test_fhir_store import STORE, clinic, database, session
from app.db.tests.test_fhir_store_visits import _facility

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["_facility", "clinic", "database"]   # fixtures, used by name

NOW = dt.datetime.now(dt.UTC).replace(microsecond=0)
CT_HEAD = fs.Coded(systems.LOINC, "30799-1", "CT Head WO contrast")
NARRATIVE = fs.Coded(systems.LOINC, "18782-3", "Radiology Study observation (narrative)")


async def _report(database: Database, clinic: dict[str, Any], org: uuid.UUID,
                  **heading: str | None) -> uuid.UUID:
    patient, enc = await _patient(database, clinic, dt.date(1960, 4, 12))
    async with session(database, clinic) as s:
        order = await STORE.record_order(s, fs.OrderIn(
            patient_id=patient, encounter_id=enc, code=CT_HEAD, category="imaging",
            requester_practitioner_id=clinic["practitioner"], signed_at=NOW))
        written = await STORE.record_report(s, fs.ReportIn(
            patient_id=patient, encounter_id=enc, order_id=order.id, category="RAD",
            code=CT_HEAD, effective=NOW, issued=NOW, performer_organization_id=org,
            results=(fs.ResultIn(NARRATIVE, text="Findings: no acute abnormality."),),
            conclusion="No acute intracranial abnormality.", **heading))  # type: ignore[arg-type]
        await s.commit()
    return written.id


def _heading(admin: Engine, report: uuid.UUID) -> tuple[str | None, str | None]:
    with admin.connect() as c:
        row = c.execute(text("SELECT ext_accession_number, ext_interpreter_name FROM "
                             "clinical.diagnostic_report WHERE id = :r"), {"r": report}).one()
    return row.ext_accession_number, row.ext_interpreter_name


async def test_a_report_keeps_its_accession_number_and_signing_radiologist(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    org = _organization(admin_engine, clinic["tenant"])
    report = await _report(database, clinic, org, accession_number="  LR-26-004182 ",
                           interpreter_name=" Alan Whitcombe, MD")
    assert _heading(admin_engine, report) == ("LR-26-004182", "Alan Whitcombe, MD")
    plain = await _report(database, clinic, org)
    assert _heading(admin_engine, plain) == (None, None)


@pytest.mark.parametrize(("field", "heading"), [
    ("accessionNumber", {"accession_number": "   "}),
    ("accessionNumber", {"accession_number": "A" * 65}),
    ("signedBy", {"interpreter_name": ""}),
    ("signedBy", {"interpreter_name": "B" * 201}),
])
async def test_a_blank_or_too_long_value_is_refused_before_anything_is_written(
        database: Database, clinic: dict[str, Any], admin_engine: Engine, field: str,
        heading: dict[str, str]) -> None:
    org = _organization(admin_engine, clinic["tenant"])
    with pytest.raises(fs.InvalidInput) as refused:
        await _report(database, clinic, org, **heading)
    assert refused.value.field == field


@pytest.mark.parametrize(("column", "value"), [
    ("ext_accession_number", " LR-1"), ("ext_accession_number", ""),
    ("ext_interpreter_name", "Alan Whitcombe, MD "), ("ext_interpreter_name", ""),
])
async def test_the_database_refuses_an_untrimmed_or_empty_value(
        database: Database, clinic: dict[str, Any], admin_engine: Engine, column: str,
        value: str) -> None:
    """Written around the helper (an amended report may change them): the checks still hold."""
    report = await _report(database, clinic, _organization(admin_engine, clinic["tenant"]))
    with admin_engine.begin() as c, pytest.raises(DBAPIError, match=column.removeprefix("ext_")):
        c.execute(text(f"UPDATE clinical.diagnostic_report SET status = 'amended', "  # noqa: S608 (fixed column)
                       f"{column} = :v WHERE id = :r"), {"v": value, "r": report})


async def test_a_final_report_keeps_them_until_it_is_amended(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    org = _organization(admin_engine, clinic["tenant"])
    report = await _report(database, clinic, org, accession_number="LR-26-004182",
                           interpreter_name="Alan Whitcombe, MD")
    with admin_engine.begin() as c, pytest.raises(DBAPIError, match="is final"):
        c.execute(text("UPDATE clinical.diagnostic_report SET ext_interpreter_name = "
                       "'Someone Else, MD' WHERE id = :r"), {"r": report})
    with admin_engine.begin() as c:
        c.execute(text("UPDATE clinical.diagnostic_report SET status = 'amended', "
                       "ext_interpreter_name = 'Priya Raman, MD' WHERE id = :r"), {"r": report})
    assert _heading(admin_engine, report) == ("LR-26-004182", "Priya Raman, MD")
