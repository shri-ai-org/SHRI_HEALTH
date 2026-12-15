"""getResultsComparison (#635 W5) against a live database, as shri_app with core's tenant_db,
chart check and audit running for real. Synthetic data only."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.core.deps import CurrentUser
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.scheduling.tests.conftest import Practice
from app.modules.scheduling.tests.test_check_in_live import _sql

from .test_results_live import _base, _finish, _observation, _report

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

PATH = "results-comparison"


def test_the_grid_has_a_column_per_day_and_a_row_per_analyte(
        client: Any, practice: Practice, users: dict[str, CurrentUser]) -> None:
    patient, base = _base(practice)
    for when, value in (("2026-10-27T16:10:00Z", 6.1), ("2026-11-20T15:00:00Z", 5.8)):
        report = _report(practice, patient, "LAB", "4548-4", "Hemoglobin A1c", when)
        _observation(practice, report, patient, 1, "4548-4", "Hemoglobin A1c", value=value,
                     unit="%")
    _report(practice, patient, "LAB", "2345-7", "Glucose", "2026-11-21T15:00:00Z",
            status="preliminary")                       # not final: never shown
    _finish(practice)
    found = client("ma").get(f"{base}/{PATH}", params={"groups": "other-lab"})
    assert found.status_code == 200, found.text
    body = found.json()
    assert body["patientId"] == patient
    assert [c["collectedOn"] for c in body["columns"]] == ["2026-11-20", "2026-10-27"]
    [group] = body["groups"]
    assert group["group"] == "other-lab"
    [row] = group["rows"]
    assert row["code"]["code"] == "4548-4"
    assert [c["value"]["value"] for c in row["cells"]] == [5.8, 6.1]


def test_it_needs_results_read_and_a_known_patient(client: Any, practice: Practice,
                                                   users: dict[str, CurrentUser]) -> None:
    _, base = _base(practice)
    assert client("md").get(f"{base}/{PATH}").status_code == 200
    refused = client("fd").get(f"{base}/{PATH}")
    assert refused.status_code == 403 and refused.json()["code"] == "permission-denied"
    assert client("md").get(f"{base.rsplit('/', 1)[0]}/{uuid.uuid4()}/{PATH}").status_code == 404


@pytest.mark.parametrize("params", [
    {"groups": "hematology,hematology"}, {"groups": "radiology"}, {"groups": "Hematology"},
    {"columns": 0}, {"columns": 13},
])
def test_bad_parameters_are_refused(client: Any, practice: Practice,
                                    users: dict[str, CurrentUser],
                                    params: dict[str, Any]) -> None:
    _, base = _base(practice)
    refused = client("md").get(f"{base}/{PATH}", params=params)
    assert refused.status_code == 422, (params, refused.text)


def test_a_bad_cursor_is_invalid_cursor(client: Any, practice: Practice,
                                       users: dict[str, CurrentUser]) -> None:
    _, base = _base(practice)
    refused = client("md").get(f"{base}/{PATH}", params={"before": "not-a-cursor"})
    assert refused.status_code == 400 and refused.json()["code"] == "invalid-cursor"


def test_a_restricted_chart_needs_break_glass(client: Any, practice: Practice,
                                              users: dict[str, CurrentUser]) -> None:
    patient, base = _base(practice)
    _sql(practice, "UPDATE clinical.patient SET meta_security = ARRAY['R'] WHERE id = :i",
         i=patient)
    refused = client("md").get(f"{base}/{PATH}")
    assert refused.status_code == 403 and refused.json()["code"] == "break-glass-required"
