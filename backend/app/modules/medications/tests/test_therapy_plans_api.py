"""Therapy plans (#635 W10, D142) on the fakes (therapy_plan_fakes.py): each of the nine routes
with success, permission denied and validation errors, plus another clinic's patient (404), a
restricted chart (403), a visit at another facility, a prescription of another patient or visit,
every status move and its refusals (409 with currentState), If-Match (428, 412), and labelled
plans (hidden from the list and 404 on their own unless core says the user sees the label; PSY,
SUD and ETH never). Synthetic data only."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.deps import CLINIC_A, CLINIC_B, DEV_USERS, FACILITY_A
from app.modules.medications import therapy_plan_api
from app.modules.medications.therapy_plan_repository import PrescriptionRef, VisitRef

from .fakes import World
from .therapy_plan_fakes import FakeTherapyPlans, Plans

Client = Callable[[str], TestClient]
API = "/api/v1"
ASPIRIN = {"codings": [{"system": "http://www.nlm.nih.gov/research/umls/rxnorm",
                        "code": "243670", "display": "aspirin 81 MG Oral Tablet"}]}
MEDICINE = {"kind": "medication", "medication": ASPIRIN, "dose": "81 mg",
            "route": "by mouth", "frequency": "once daily"}
SESSION = {"kind": "session", "description": "Physiotherapy, gait and balance",
           "sessionCount": 12, "repeatEvery": {"value": 1, "unit": "week"}}


@pytest.fixture
def plans(world: World) -> Plans:
    return Plans(world)


@pytest.fixture
def seen() -> set[tuple[UUID, str]]:
    """(user, label) pairs core would answer True for (care team or grant)."""
    return set()


@pytest.fixture(autouse=True)
def _store(app: FastAPI, plans: Plans, seen: set[tuple[UUID, str]]) -> Iterator[None]:
    async def labels(db: Any, user: Any, patient_id: UUID, label: str) -> bool:
        return (user.id, label) in seen

    app.dependency_overrides[therapy_plan_api.therapy_plan_store] = (
        lambda: FakeTherapyPlans(plans))
    app.dependency_overrides[therapy_plan_api.label_check] = lambda: labels
    yield


def _patient(world: World, clinic: UUID = CLINIC_A) -> UUID:
    patient = uuid4()
    world.patients[patient] = clinic
    return patient


def _key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid4())}


def _body(**over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"title": "Secondary stroke prevention", "start": "2026-12-28",
                            "end": "2027-03-28", "activities": [MEDICINE, SESSION]}
    body.update(over)
    return body


def _create(as_user: Client, patient: UUID, **over: Any) -> Any:
    return as_user("md").post(f"{API}/patients/{patient}/therapy-plans", json=_body(**over),
                              headers=_key())


def _made(as_user: Client, world: World) -> tuple[UUID, dict[str, Any], str]:
    patient = _patient(world)
    r = _create(as_user, patient)
    assert r.status_code == 201, r.text
    return patient, r.json(), r.headers["ETag"]


def _act(as_user: Client, plan: str, action: str, etag: str | None, user: str = "md",
         **body: Any) -> Any:
    headers = _key() | ({"If-Match": etag} if etag else {})
    return as_user(user).post(f"{API}/therapy-plans/{plan}/{action}", json=body or None,
                              headers=headers)


# ------------------------------------------------------------------------------ create
def test_md_starts_a_draft_plan(as_user: Client, world: World) -> None:
    patient, plan, etag = _made(as_user, world)
    assert plan["status"] == "draft" and plan["patientId"] == str(patient)
    assert [a["kind"] for a in plan["activities"]] == ["medication", "session"]
    assert plan["activities"][1]["repeatEvery"] == {"value": 1, "unit": "week"}
    assert etag == '"1"' and plan["createdBy"] == str(DEV_USERS["md"].id)


@pytest.mark.parametrize("user", ["ma", "rn", "fd", "none"])
def test_only_md_and_app_start_a_plan(as_user: Client, world: World, user: str) -> None:
    patient = _patient(world)
    r = as_user(user).post(f"{API}/patients/{patient}/therapy-plans", json=_body(),
                           headers=_key())
    assert r.status_code == 403 and r.json()["code"] == "permission-denied"


@pytest.mark.parametrize(("over", "pointer"), [
    ({"end": "2026-12-01"}, "/end"),
    ({"activities": [{"kind": "medication"}]}, "/activities/0/medication"),
    ({"activities": [{"kind": "session"}]}, "/activities/0/description"),
    ({"activities": [{**SESSION, "dose": "81 mg"}]}, "/activities/0/dose"),
    ({"activities": [{**MEDICINE, "sessionCount": 3}]}, "/activities/0/sessionCount"),
    ({"activities": [{**MEDICINE, "medication": {"codings": [
        {"system": "http://snomed.info/sct", "code": "1"}]}}]},
     "/activities/0/medication/codings/0/system"),
])
def test_a_plan_that_breaks_a_rule_is_refused(as_user: Client, world: World,
                                              over: dict[str, Any], pointer: str) -> None:
    r = _create(as_user, _patient(world), **over)
    assert r.status_code == 422, r.text
    assert r.json()["errors"][0]["pointer"] == pointer


@pytest.mark.parametrize("body", [
    {"start": "2026-12-28", "activities": [MEDICINE]},             # no title
    {"title": "Plan", "start": "2026-12-28", "activities": []},    # no activity
    _body(extra="field"),                                          # closed body
    _body(activities=[{**SESSION, "repeatEvery": {"value": 53, "unit": "week"}}]),
])
def test_a_malformed_body_is_422(as_user: Client, world: World, body: dict[str, Any]) -> None:
    r = as_user("md").post(f"{API}/patients/{_patient(world)}/therapy-plans", json=body,
                           headers=_key())
    assert r.status_code == 422


def test_another_clinics_patient_is_404(as_user: Client, world: World) -> None:
    assert _create(as_user, _patient(world, CLINIC_B)).status_code == 404


def test_a_restricted_chart_needs_break_glass(as_user: Client, world: World) -> None:
    patient = _patient(world)
    world.restricted.add(patient)
    r = _create(as_user, patient)
    assert r.status_code == 403 and r.json()["code"] == "break-glass-required"
    world.grants.add((DEV_USERS["md"].id, patient))
    assert _create(as_user, patient).status_code == 201


def test_a_merged_patient_is_409(as_user: Client, world: World) -> None:
    patient = _patient(world)
    world.merged.add(patient)
    r = _create(as_user, patient)
    assert r.status_code == 409 and r.json()["code"] == "patient-merged"


def test_the_visit_must_be_the_patients_and_at_the_users_facility(
        as_user: Client, world: World, plans: Plans) -> None:
    patient, other = _patient(world), _patient(world)
    mine, theirs, elsewhere = uuid4(), uuid4(), uuid4()
    plans.visits[mine] = VisitRef(patient, FACILITY_A)
    plans.visits[theirs] = VisitRef(other, FACILITY_A)
    plans.visits[elsewhere] = VisitRef(patient, uuid4())
    r = _create(as_user, patient, encounterId=str(theirs))
    assert r.status_code == 422 and r.json()["errors"][0]["pointer"] == "/encounterId"
    assert _create(as_user, patient, encounterId=str(elsewhere)).status_code == 404
    r = _create(as_user, patient, encounterId=str(mine))
    assert r.status_code == 201 and r.json()["encounterId"] == str(mine)


def test_a_linked_prescription_must_be_the_patients_order_of_the_visit(
        as_user: Client, world: World, plans: Plans) -> None:
    patient, other = _patient(world), _patient(world)
    visit, other_visit = uuid4(), uuid4()
    plans.visits[visit] = VisitRef(patient, FACILITY_A)
    rx, theirs, reported, elsewhere = uuid4(), uuid4(), uuid4(), uuid4()
    plans.prescriptions[rx] = PrescriptionRef(patient, visit, "order")
    plans.prescriptions[theirs] = PrescriptionRef(other, None, "order")
    plans.prescriptions[reported] = PrescriptionRef(patient, None, "plan")
    plans.prescriptions[elsewhere] = PrescriptionRef(patient, other_visit, "order")
    for bad in (theirs, reported, elsewhere, uuid4()):
        r = _create(as_user, patient, encounterId=str(visit),
                    activities=[{**MEDICINE, "prescriptionId": str(bad)}])
        assert r.status_code == 422
        assert r.json()["errors"][0]["pointer"] == "/activities/0/prescriptionId"
    r = _create(as_user, patient, encounterId=str(visit),
                activities=[{**MEDICINE, "prescriptionId": str(rx)}])
    assert r.status_code == 201 and r.json()["activities"][0]["prescriptionId"] == str(rx)


# ------------------------------------------------------------------------------ reads
@pytest.mark.parametrize("user", ["ma", "rn", "md", "app"])
def test_clinicians_read_the_plan_and_list(as_user: Client, world: World, user: str) -> None:
    patient, plan, _ = _made(as_user, world)
    r = as_user(user).get(f"{API}/therapy-plans/{plan['id']}")
    assert r.status_code == 200 and r.headers["ETag"] == '"1"'
    r = as_user(user).get(f"{API}/patients/{patient}/therapy-plans")
    assert r.status_code == 200 and [p["id"] for p in r.json()["items"]] == [plan["id"]]
    assert as_user(user).get(f"{API}/therapy-plans/{plan['id']}").status_code == 200
    assert world.audited[-1] == [patient]  # a plan read is audited with its patient


@pytest.mark.parametrize("user", ["fd", "none"])
def test_others_cannot_read_plans(as_user: Client, world: World, user: str) -> None:
    patient, plan, _ = _made(as_user, world)
    assert as_user(user).get(f"{API}/therapy-plans/{plan['id']}").status_code == 403
    assert as_user(user).get(f"{API}/patients/{patient}/therapy-plans").status_code == 403


def test_the_list_filters_by_status_and_refuses_an_unknown_one(as_user: Client,
                                                               world: World) -> None:
    patient, plan, etag = _made(as_user, world)
    assert _act(as_user, plan["id"], "activate", etag).status_code == 200
    url = f"{API}/patients/{patient}/therapy-plans"
    assert len(as_user("md").get(url, params={"status": "active"}).json()["items"]) == 1
    assert as_user("md").get(url, params={"status": "draft"}).json()["items"] == []
    assert as_user("md").get(url, params={"status": "paused"}).status_code == 422


def test_another_clinics_plan_is_404(as_user: Client, world: World) -> None:
    _, plan, _ = _made(as_user, world)
    assert as_user("md-b").get(f"{API}/therapy-plans/{plan['id']}").status_code == 404
    assert as_user("md").get(f"{API}/therapy-plans/{uuid4()}").status_code == 404


@pytest.mark.parametrize("label", ["HIV", "SEX"])
def test_a_labelled_plan_shows_only_to_who_core_allows(
        as_user: Client, world: World, plans: Plans, seen: set[tuple[UUID, str]],
        label: str) -> None:
    patient, plan, _ = _made(as_user, world)
    row = plans.rows[UUID(plan["id"])]
    plans.rows[row.id] = replace(row, labels=frozenset({label, "N"}))
    url = f"{API}/patients/{patient}/therapy-plans"
    assert as_user("rn").get(url).json()["items"] == []
    assert as_user("rn").get(f"{API}/therapy-plans/{plan['id']}").status_code == 404
    seen.add((DEV_USERS["rn"].id, label))  # the care team, or a break-glass grant (D141)
    assert len(as_user("rn").get(url).json()["items"]) == 1
    assert as_user("rn").get(f"{API}/therapy-plans/{plan['id']}").status_code == 200


@pytest.mark.parametrize("label", ["PSY", "SUD", "ETH"])
def test_psychotherapy_and_substance_use_plans_are_never_opened(
        as_user: Client, world: World, plans: Plans, seen: set[tuple[UUID, str]],
        label: str) -> None:
    patient, plan, etag = _made(as_user, world)
    row = plans.rows[UUID(plan["id"])]
    plans.rows[row.id] = replace(row, labels=frozenset({label}))
    seen.add((DEV_USERS["md"].id, label))
    assert as_user("md").get(f"{API}/therapy-plans/{plan['id']}").status_code == 404
    assert as_user("md").get(f"{API}/patients/{patient}/therapy-plans").json()["items"] == []
    assert _act(as_user, plan["id"], "activate", etag).status_code == 404


def test_a_hidden_plan_leaves_no_trace_in_the_pages(as_user: Client, world: World,
                                                     plans: Plans) -> None:
    """A page is never short or empty because of a hidden plan, and its cursor only promises a
    plan the user can see (D142)."""
    patient = _patient(world)
    made = [_create(as_user, patient).json()["id"] for _ in range(4)]
    for hidden in (made[0], made[3]):
        row = plans.rows[UUID(hidden)]
        plans.rows[row.id] = replace(row, labels=frozenset({"PSY"}))
    url = f"{API}/patients/{patient}/therapy-plans"
    first = as_user("md").get(url, params={"limit": 1}).json()
    assert [p["id"] for p in first["items"]] == [made[1]] and first["nextCursor"]
    second = as_user("md").get(url, params={"limit": 1, "cursor": first["nextCursor"]}).json()
    assert [p["id"] for p in second["items"]] == [made[2]]
    assert second.get("nextCursor") is None


def test_the_stand_in_label_check_fails_closed() -> None:
    import asyncio
    check = therapy_plan_api.label_check()
    assert asyncio.run(check(None, DEV_USERS["md"], uuid4(), "HIV")) is False  # type: ignore[arg-type]


# ------------------------------------------------------------------------------ update
def test_md_changes_a_draft(as_user: Client, world: World) -> None:
    _, plan, etag = _made(as_user, world)
    r = as_user("md").patch(f"{API}/therapy-plans/{plan['id']}", headers={"If-Match": etag},
                            json={"title": "Stroke prevention", "end": None,
                                  "activities": [SESSION]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["title"] == "Stroke prevention" and "end" not in body
    assert [a["kind"] for a in body["activities"]] == ["session"]
    assert r.headers["ETag"] == '"2"'


def test_update_needs_if_match_and_the_current_etag(as_user: Client, world: World) -> None:
    _, plan, _ = _made(as_user, world)
    url = f"{API}/therapy-plans/{plan['id']}"
    assert as_user("md").patch(url, json={"title": "X"}).status_code == 428
    r = as_user("md").patch(url, json={"title": "X"}, headers={"If-Match": '"7"'})
    assert r.status_code == 412 and r.headers["ETag"] == '"1"'


@pytest.mark.parametrize(("body", "pointer"), [
    ({}, ""), ({"title": None}, "/title"), ({"start": "2027-04-01"}, "/end"),
])
def test_update_validation(as_user: Client, world: World, body: dict[str, Any],
                           pointer: str) -> None:
    _, plan, etag = _made(as_user, world)
    r = as_user("md").patch(f"{API}/therapy-plans/{plan['id']}", json=body,
                            headers={"If-Match": etag})
    assert r.status_code == 422 and r.json()["errors"][0]["pointer"] == pointer


def test_only_a_draft_changes_and_only_md_or_app(as_user: Client, world: World) -> None:
    _, plan, etag = _made(as_user, world)
    url = f"{API}/therapy-plans/{plan['id']}"
    assert as_user("rn").patch(url, json={"title": "X"},
                               headers={"If-Match": etag}).status_code == 403
    etag = _act(as_user, plan["id"], "activate", etag).headers["ETag"]
    r = as_user("md").patch(url, json={"title": "X"}, headers={"If-Match": etag})
    assert r.status_code == 409 and r.json()["currentState"] == "active"


def test_a_plan_made_at_another_facility_is_not_changed_here(
        as_user: Client, world: World, plans: Plans) -> None:
    patient, visit = _patient(world), uuid4()
    plans.visits[visit] = VisitRef(patient, FACILITY_A)
    plan = _create(as_user, patient, encounterId=str(visit)).json()
    row = plans.rows[UUID(plan["id"])]
    plans.rows[row.id] = replace(row, facility_id=uuid4())
    r = as_user("md").patch(f"{API}/therapy-plans/{plan['id']}", json={"title": "X"},
                            headers={"If-Match": '"1"'})
    assert r.status_code == 404
    assert as_user("md").get(f"{API}/therapy-plans/{plan['id']}").status_code == 200  # reads


# ------------------------------------------------------------------------------ status
def test_the_whole_life_of_a_plan(as_user: Client, world: World, plans: Plans) -> None:
    _, plan, etag = _made(as_user, world)
    r = _act(as_user, plan["id"], "activate", etag)
    assert r.status_code == 200 and r.json()["status"] == "active"
    r = _act(as_user, plan["id"], "hold", r.headers["ETag"], reason="Admitted to hospital")
    assert r.json()["status"] == "on-hold" and r.json()["statusReason"] == "Admitted to hospital"
    r = _act(as_user, plan["id"], "activate", r.headers["ETag"], user="app")
    assert r.json()["status"] == "active"
    r = _act(as_user, plan["id"], "complete", r.headers["ETag"])
    assert r.status_code == 200 and r.json()["status"] == "completed"
    assert [s for _, s, _ in plans.statuses] == ["active", "on-hold", "active", "completed"]


@pytest.mark.parametrize(("action", "body"), [
    ("activate", {}), ("hold", {"reason": "r"}), ("complete", {}), ("revoke", {"reason": "r"}),
])
@pytest.mark.parametrize("user", ["ma", "rn", "fd"])
def test_only_md_and_app_change_status(as_user: Client, world: World, action: str,
                                       body: dict[str, Any], user: str) -> None:
    _, plan, etag = _made(as_user, world)
    r = _act(as_user, plan["id"], action, etag, user=user, **body)
    assert r.status_code == 403


@pytest.mark.parametrize(("action", "current"), [
    ("hold", "draft"), ("complete", "draft"),
])
def test_a_move_from_the_wrong_status_is_409(as_user: Client, world: World, action: str,
                                             current: str) -> None:
    _, plan, etag = _made(as_user, world)
    r = _act(as_user, plan["id"], action, etag, reason="Because")
    assert r.status_code == 409 and r.json()["currentState"] == current


def test_finished_plans_stay_finished(as_user: Client, world: World) -> None:
    _, plan, etag = _made(as_user, world)
    etag = _act(as_user, plan["id"], "revoke", etag, reason="Patient declined").headers["ETag"]
    for action in ("activate", "hold", "complete", "revoke"):
        r = _act(as_user, plan["id"], action, etag, reason="Again")
        assert r.status_code == 409 and r.json()["currentState"] == "revoked"


@pytest.mark.parametrize("action", ["hold", "revoke", "entered-in-error"])
def test_a_reason_is_required(as_user: Client, world: World, action: str) -> None:
    _, plan, etag = _made(as_user, world)
    if action == "hold":
        etag = _act(as_user, plan["id"], "activate", etag).headers["ETag"]
    r = _act(as_user, plan["id"], action, etag)
    assert r.status_code == 422


def test_a_status_move_needs_the_current_etag(as_user: Client, world: World) -> None:
    _, plan, _ = _made(as_user, world)
    assert _act(as_user, plan["id"], "activate", None).status_code == 428
    r = _act(as_user, plan["id"], "activate", '"9"')
    assert r.status_code == 412 and r.headers["ETag"] == '"1"'


def test_entered_in_error_leaves_every_list(as_user: Client, world: World) -> None:
    patient, plan, etag = _made(as_user, world)
    r = _act(as_user, plan["id"], "entered-in-error", etag, reason="Wrong patient")
    assert r.status_code == 200 and r.json()["status"] == "entered-in-error"
    assert as_user("md").get(f"{API}/patients/{patient}/therapy-plans").json()["items"] == []
    assert as_user("md").get(f"{API}/therapy-plans/{plan['id']}").status_code == 404
    r = _act(as_user, plan["id"], "entered-in-error", r.headers["ETag"], reason="Again")
    assert r.status_code == 409 and r.json()["currentState"] == "entered-in-error"


def test_entered_in_error_needs_its_permission(as_user: Client, world: World) -> None:
    _, plan, etag = _made(as_user, world)
    r = _act(as_user, plan["id"], "entered-in-error", etag, user="rn", reason="Wrong")
    assert r.status_code == 403


def test_dates_are_iso(as_user: Client, world: World) -> None:
    _, plan, _ = _made(as_user, world)
    assert date.fromisoformat(plan["start"]) == date(2026, 12, 28)
