"""`listMedicationAlerts` (D127) on the fakes: success, permission denied, validation, another
clinic (404), a restricted chart (403), partial when results can't be read, and results read
only when a rule applies. The rules themselves are in test_medication_rules.py. Synthetic data
only."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.deps import CLINIC_A, CLINIC_B
from app.db.models.systems import RXNORM

from .. import api
from .. import medication_rules as mr
from ..repository import Drug
from .fakes import World

Client = Callable[[str], TestClient]
API = "/api/v1"
METFORMIN = Drug(RXNORM, "861007", "metformin 500 MG Oral Tablet", None)
ATORVASTATIN = Drug(RXNORM, "617312", "atorvastatin 20 MG Oral Tablet", None)


class FakeLabs:
    def __init__(self) -> None:
        self.values: dict[str, list[mr.LabValue]] = {}
        self.readable = True
        self.asked: list[str] = []

    async def __call__(self, db: Any, user: Any, patient_id: UUID, code: str
                       ) -> Sequence[mr.LabValue] | None:
        self.asked.append(code)
        return self.values.get(code, []) if self.readable else None


@pytest.fixture
def labs(app: FastAPI) -> FakeLabs:
    found = FakeLabs()
    app.dependency_overrides[api.lab_reader] = lambda: found
    return found


def _url(patient: UUID) -> str:
    return f"{API}/patients/{patient}/medication-alerts"


def _metformin_patient(world: World) -> tuple[UUID, UUID]:
    world.ingredients["861007"] = frozenset({mr.METFORMIN})
    patient = world.patient(CLINIC_A)
    return patient, world.entry(CLINIC_A, patient, METFORMIN)


def test_metformin_with_a_low_egfr_is_an_alert(as_user: Client, world: World,
                                               labs: FakeLabs) -> None:
    patient, entry = _metformin_patient(world)
    observation = uuid4()
    labs.values[mr.EGFR] = [mr.LabValue(observation, Decimal(42), "mL/min/{1.73_m2}",
                                        datetime(2026, 11, 20, tzinfo=UTC))]
    answer = as_user("md").get(_url(patient))
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["patientId"] == str(patient) and body["partial"] is False
    [alert] = body["alerts"]
    assert alert["ruleId"] == "metformin-egfr" and alert["severity"] == "warning"
    assert alert["medicationId"] == str(entry) and alert["observationId"] == str(observation)
    assert alert["source"]["text"] == "FDA label"
    evaluated = {e["ruleId"]: e for e in body["evaluated"]}
    assert evaluated["metformin-egfr"]["fired"] is True
    medication, result = evaluated["metformin-egfr"]["inputs"]
    assert medication["resourceType"] == "MedicationRequest" and medication["effectiveDate"]
    assert medication["resourceId"] == str(entry)
    assert result == {"resourceType": "Observation", "resourceId": str(observation),
                      "effectiveDate": "2026-11-19"}  # 00:00 UTC on 20 Nov, in the zone
    assert evaluated["acei-arb-potassium"] == {
        "ruleId": "acei-arb-potassium", "fired": False, "inputs": [],
        "source": evaluated["acei-arb-potassium"]["source"]}


def test_inputs_keep_the_results_and_stop_at_twenty(as_user: Client, world: World,
                                                    labs: FakeLabs) -> None:
    patient, _ = _metformin_patient(world)
    for _ in range(25):
        world.entry(CLINIC_A, patient, METFORMIN)
    observation = uuid4()
    labs.values[mr.EGFR] = [mr.LabValue(observation, Decimal(79), "mL/min/{1.73_m2}",
                                        datetime(2026, 11, 20, 12, tzinfo=UTC))]
    body = as_user("md").get(_url(patient)).json()
    [metformin] = [e for e in body["evaluated"] if e["ruleId"] == "metformin-egfr"]
    assert metformin["fired"] is False and len(metformin["inputs"]) == 20
    assert metformin["inputs"][-1]["resourceId"] == str(observation)


def test_no_rule_applies_so_no_result_is_read(as_user: Client, world: World,
                                              labs: FakeLabs) -> None:
    patient = world.patient(CLINIC_A)
    world.entry(CLINIC_A, patient, ATORVASTATIN)
    body = as_user("ma").get(_url(patient)).json()
    assert body["alerts"] == [] and body["partial"] is False
    assert labs.asked == []


def test_results_the_caller_cant_read_make_it_partial(as_user: Client, world: World,
                                                      labs: FakeLabs) -> None:
    patient, _ = _metformin_patient(world)
    labs.readable = False
    body = as_user("md").get(_url(patient)).json()
    assert body["alerts"] == [] and body["partial"] is True
    assert "metformin-egfr" not in {e["ruleId"] for e in body["evaluated"]}


@pytest.mark.parametrize("role", ["fd", "bil", "adm", "dsp"])
def test_roles_without_medications_read_are_refused(as_user: Client, world: World,
                                                    labs: FakeLabs, role: str) -> None:
    answer = as_user(role).get(_url(world.patient(CLINIC_A)))
    assert answer.status_code == 403 and answer.json()["code"] == "permission-denied"
    assert labs.asked == []


def test_a_malformed_patient_id_is_a_validation_failure(as_user: Client,
                                                        labs: FakeLabs) -> None:
    answer = as_user("md").get(f"{API}/patients/not-a-uuid/medication-alerts")
    assert answer.status_code == 422 and answer.json()["code"] == "validation-failed"


def test_another_clinic_is_404_and_a_restricted_chart_403(as_user: Client, world: World,
                                                          labs: FakeLabs) -> None:
    assert as_user("md").get(_url(world.patient(CLINIC_B))).status_code == 404
    patient, _ = _metformin_patient(world)
    world.restricted.add(patient)
    blocked = as_user("md").get(_url(patient))
    assert blocked.status_code == 403 and blocked.json()["code"] == "break-glass-required"
    assert labs.asked == []
