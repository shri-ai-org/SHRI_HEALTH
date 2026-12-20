"""getPatientOverview (#635 Stage 2) against a live database, as shri_app, with the real core,
chart check and each module's own reads: a self-pay patient checked in and roomed. Synthetic
data only."""

from __future__ import annotations

from typing import Any

import pytest

from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.scheduling.tests.conftest import Practice
from app.modules.scheduling.tests.test_check_in_live import checked_in_visit

from .test_rooming_live import VITALS

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"


def _overview(client: Any, patient: str, user: str) -> Any:
    return client(user).get(f"{API}/patients/{patient}/overview")


def test_the_overview_of_a_roomed_self_pay_patient(client: Any, practice: Practice) -> None:
    _, encounter = checked_in_visit(client, practice)
    patient = client("md").get(f"{API}/encounters/{encounter}").json()["patientId"]
    recorded = client("ma").post(f"{API}/encounters/{encounter}/vitals", json=VITALS)
    assert recorded.status_code == 201, recorded.text

    found = _overview(client, patient, "md")
    assert found.status_code == 200, found.text
    body = found.json()
    assert body["patientId"] == patient and body["unavailable"] == []
    assert body["insurance"] == {"status": "none"}  # self-pay: no coverage in force
    trends = {t["kind"]: t for t in body["trends"]}
    assert list(trends) == ["blood-pressure", "weight", "bmi", "a1c", "ldl", "egfr"]
    assert [(p["value"], p["secondValue"], p["source"]) for p in trends["blood-pressure"]["points"]
            ] == [("142", "88", "vital")]
    assert [p["value"] for p in trends["weight"]["points"]] == ["182.4"]
    assert trends["weight"]["unit"] == "[lb_av]" and trends["bmi"]["points"] == []
    assert encounter in [v["id"] for v in body["visits"]] and body["visitsHasMore"] is False
    assert body["medications"]["active"] == [] and body["medications"]["hasMorePast"] is False
    assert body["strokeFlowsheet"]["relevant"] is False
    assert body["results"] == [] and body["careGapsPartial"] in (True, False)


def test_each_part_keeps_its_own_read_rule(client: Any, practice: Practice) -> None:
    _, encounter = checked_in_visit(client, practice)
    patient = client("md").get(f"{API}/encounters/{encounter}").json()["patientId"]
    desk = _overview(client, patient, "fd")
    assert desk.status_code == 200, desk.text
    body = desk.json()
    assert "insurance" in body  # the front desk reads coverages
    for part in ("problems", "medications", "trends-vitals", "trends-labs", "results",
                 "care-gaps", "stroke-flowsheet"):
        assert part in body["unavailable"], part
    assert body["trends"] == [] and "strokeFlowsheet" not in body and "careGaps" not in body

    refused = _overview(client, patient, "none")
    assert refused.status_code == 403 and refused.json()["code"] == "permission-denied"
