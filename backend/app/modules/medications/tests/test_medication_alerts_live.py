"""`listMedicationAlerts` (D127) through the real API on the demo seed's clinic: Robert Miller
(metformin and lisinopril; eGFR 78, potassium 4.4 to 4.6 in the seed) gets no alert and a full
list; a restricted chart is refused before anything is read; a role without medications:read
is refused. The rules' thresholds are in test_medication_rules.py. Synthetic data only: Robert
Miller is the demo seed's fictional patient."""

# ruff: noqa: F811 (scheduling's live fixtures are parameters here)
from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.core.deps import CLINIC_A, DEV_USERS, FACILITY_A, CurrentUser
from app.db.seed import demo, history
from app.db.seed.starter import sid
from app.db.tests.conftest import TEST_DATABASE_URL
from app.db.tests.test_seed import migrator_engine  # noqa: F401
from app.db.tests.test_seed_demo import RESET_AT
from app.modules.scheduling.tests.conftest import client  # noqa: F401 (fixture)

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"
Client = Callable[[str], TestClient]
ROBERT, RESTRICTED = sid(demo.PATIENT, 2), sid(demo.PATIENT, 6)


@pytest.fixture
def users() -> dict[str, CurrentUser]:
    """The seed's demo doctor, and the development status-board display."""
    doctor = CurrentUser(id=sid(demo.DEMO_USER, 3), organization_id=CLINIC_A,
                         roles=frozenset({"MD"}), facility_ids=frozenset({FACILITY_A}),
                         display_name="Rowan318 Halvorsen64")
    return {"doctor": doctor, "dsp": DEV_USERS["dsp"]}


@pytest.fixture
def seeded(migrator_engine: Engine,  # noqa: F811
           monkeypatch: pytest.MonkeyPatch) -> None:
    """The demo seed and its histories (both idempotent), at the seed tests' own reset time. The
    histories restrict patient 6's chart (D37): the restricted-chart test passed only when an
    earlier test file had loaded them (found splitting the suite into two jobs, 1 Jan)."""
    monkeypatch.setenv("ENVIRONMENT", "test")
    monkeypatch.setattr(demo, "POPULATION_SIZE", 5)
    with Session(migrator_engine) as db, db.begin():
        demo.load_demo(db, RESET_AT)
    history.run(migrator_engine)


def test_robert_miller_has_no_alert_and_a_full_list(client: Client, seeded: None) -> None:
    answer = client("doctor").get(f"{API}/patients/{ROBERT}/medication-alerts")
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["patientId"] == str(ROBERT)
    assert body["alerts"] == [] and body["partial"] is False
    evaluated = {e["ruleId"]: e for e in body["evaluated"]}
    assert set(evaluated) == {"metformin-egfr", "acei-arb-potassium", "acei-arb-egfr-fall"}
    assert not any(e["fired"] for e in evaluated.values())
    # The test database has no RxNorm ingredient properties, so his metformin (861007) and
    # lisinopril match no rule here; with RxNorm loaded they do (test_medication_alerts_api).
    for e in evaluated.values():
        assert all(i["resourceId"] and i["effectiveDate"] for i in e["inputs"])


def test_a_restricted_chart_is_refused(client: Client, seeded: None) -> None:
    refused = client("doctor").get(f"{API}/patients/{RESTRICTED}/medication-alerts")
    assert refused.status_code == 403 and refused.json()["code"] == "break-glass-required"


def test_a_role_without_medications_read_is_refused(client: Client, seeded: None) -> None:
    refused = client("dsp").get(f"{API}/patients/{ROBERT}/medication-alerts")
    assert refused.status_code == 403 and refused.json()["code"] == "permission-denied"
