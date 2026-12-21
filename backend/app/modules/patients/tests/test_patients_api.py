"""PR-1 endpoints: search, register, read, identifiers and related persons (patients.yaml).

Each endpoint: success, permission denied, a validation error, another clinic's patient (404),
a restricted chart (403 break-glass-required, then 200 with a grant), If-Match where the contract
requires it (428, 412), and the idempotent replay of a keyed POST. Runs on the fakes (fakes.py)
until the real pieces are on main. Synthetic data only.
"""

from collections.abc import Callable
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.core.deps import DEV_USERS, FACILITY_A, FACILITY_B
from app.core.errors import NotFound, ValidationFailed
from app.modules.patients import service

from .conftest import new_patient
from .fakes import MRN_SYSTEM, World

Client = Callable[[str], TestClient]


def register(as_user: Client, **overrides: Any) -> dict[str, Any]:
    response = as_user("fd").post("/api/v1/patients", json=new_patient(**overrides))
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


def problem_code(response: Any) -> str:
    code: str = response.json()["code"]
    return code


# ----------------------------------------------------------------------------------- register
def test_register_assigns_the_mrn_and_returns_etag_and_location(as_user: Client) -> None:
    response = as_user("fd").post("/api/v1/patients", json=new_patient(
        identifiers=[{"type": "DL", "system": "urn:oid:2.16.840.1.113883.4.3.17",
                      "value": "TEST-DL-0001"}]))
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["mrn"] == "TEST-000001"
    assert response.headers["ETag"] == '"1"'
    assert response.headers["Location"] == f"/api/v1/patients/{body['id']}"
    types = {i["type"]: i for i in body["identifiers"]}
    assert types["MR"]["value"] == "TEST-000001" and types["MR"]["system"] == MRN_SYSTEM
    assert types["DL"]["value"] == "TEST-DL-0001"


def test_register_needs_patients_create(as_user: Client) -> None:
    assert as_user("ma").post("/api/v1/patients", json=new_patient()).status_code == 403
    assert as_user("none").post("/api/v1/patients", json=new_patient()).status_code == 403
    no_user = as_user("fd")
    del no_user.headers["X-Dev-User"]
    assert no_user.post("/api/v1/patients", json=new_patient()).status_code == 401


@pytest.mark.parametrize("change, code", [
    ({"birthDate": None}, "validation-failed"),
    ({"nickname": "Kai"}, "validation-failed"),  # unknown field: the body is closed
    ({"birthDate": "2999-01-01"}, "business-rule-violation"),
    ({"duplicateCheck": "override"}, "business-rule-violation"),  # override without a reason
    ({"identifiers": [{"type": "PI", "system": MRN_SYSTEM, "value": "TEST-000099"}]},
     "business-rule-violation"),  # an MRN only comes from the counter (D41)
])
def test_register_refuses_invalid_bodies(as_user: Client, change: dict[str, Any],
                                         code: str) -> None:
    body = new_patient(**change)
    if change.get("birthDate", "") is None:
        del body["birthDate"]
    response = as_user("fd").post("/api/v1/patients", json=body)
    assert response.status_code == 422, response.text
    assert problem_code(response) == code


def test_a_possible_duplicate_needs_an_override_with_a_reason(as_user: Client) -> None:
    first = register(as_user)
    again = as_user("fd").post("/api/v1/patients", json=new_patient(phones=[]))  # same name, DOB
    assert again.status_code == 409
    assert problem_code(again) == "possible-duplicate"
    assert again.json()["candidateIds"] == [first["id"]]
    override = as_user("fd").post("/api/v1/patients", json=new_patient(
        phones=[], duplicateCheck="override",
        duplicateOverrideReason="Different person: checked the ID at the desk."))
    assert override.status_code == 201
    assert override.json()["mrn"] == "TEST-000002"


# ------------------------------------------------------------------------------- read, search
def test_get_patient_with_etag(as_user: Client) -> None:
    created = register(as_user)
    response = as_user("ma").get(f"/api/v1/patients/{created['id']}")
    assert response.status_code == 200
    assert response.json()["mrn"] == created["mrn"]
    assert response.headers["ETag"] == '"1"'


def test_another_clinics_patient_is_not_found(as_user: Client) -> None:
    created = register(as_user)
    for path in ("", "/identifiers", "/related-persons"):
        response = as_user("md-b").get(f"/api/v1/patients/{created['id']}{path}")
        assert response.status_code == 404, path
        assert problem_code(response) == "not-found"


def test_a_restricted_chart_needs_break_glass(as_user: Client, world: World) -> None:
    created = register(as_user)
    patient_id = UUID(created["id"])
    next(iter(world.patients.values()))[patient_id].labels.add("R")
    refused = as_user("md").get(f"/api/v1/patients/{patient_id}")
    assert refused.status_code == 403
    assert problem_code(refused) == "break-glass-required"
    md = as_user("md")
    world.grants.add((DEV_USERS["md"].id, patient_id))
    assert md.get(f"/api/v1/patients/{patient_id}").status_code == 200


def test_get_patient_needs_patients_read(as_user: Client) -> None:
    created = register(as_user)
    assert as_user("dsp").get(f"/api/v1/patients/{created['id']}").status_code == 403


def test_search_by_family_and_birth_date(as_user: Client) -> None:
    created = register(as_user)
    response = as_user("fd").post("/api/v1/patients/search", json={
        "criteria": {"family": "Lind", "birthDate": "1990-03-14"}})
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [i["id"] for i in items] == [created["id"]]
    assert items[0]["phoneLast4"] == "0142"


def test_search_needs_an_identifier_or_two_criteria(as_user: Client) -> None:
    response = as_user("fd").post("/api/v1/patients/search", json={"criteria": {"family": "Lind"}})
    assert response.status_code == 422
    assert problem_code(response) == "business-rule-violation"


def test_search_from_one_typed_letter(as_user: Client) -> None:
    """D117: a search box sends what was typed; one letter is enough."""
    created = register(as_user)
    for typed in ("k", "Kai", "lind", "kaia lind", created["mrn"][:3]):
        response = as_user("fd").post("/api/v1/patients/search",
                                      json={"criteria": {"query": typed}})
        assert response.status_code == 200, (typed, response.text)
        assert created["id"] in [i["id"] for i in response.json()["items"]], typed
    missing = as_user("fd").post("/api/v1/patients/search", json={"criteria": {"query": "kaia zz"}})
    assert missing.status_code == 200 and missing.json()["items"] == []


def _typed(as_user: Client, query: str, **criteria: Any) -> dict[str, Any]:
    response = as_user("fd").post("/api/v1/patients/search",
                                  json={"criteria": {"query": query, **criteria}})
    assert response.status_code == 200, (query, response.text)
    body: dict[str, Any] = response.json()
    return body


def test_a_slip_finds_near_patients_and_says_so(as_user: Client) -> None:
    """#635 W15. The exact match comes first and alone: near ones only when there is none."""
    created = register(as_user)
    family = created["name"]["family"]
    assert "closeMatches" not in _typed(as_user, family)
    swapped = family[0] + family[2] + family[1] + family[3:]
    near = _typed(as_user, f"{swapped} 3/14/1990")
    assert [i["id"] for i in near["items"]] == [created["id"]] and near["closeMatches"] is True
    assert "nextCursor" not in near
    nobody = _typed(as_user, "Zzyzxqqq")
    assert nobody["items"] == [] and "closeMatches" not in nobody


def test_a_typed_date_or_phone_narrows_the_name(as_user: Client) -> None:
    created = register(as_user)
    family = created["name"]["family"]
    exact = _typed(as_user, f"{family} 3/14/90")
    assert [i["id"] for i in exact["items"]] == [created["id"]] and "closeMatches" not in exact
    slip = _typed(as_user, f"{family} 3/15/1990")  # one digit off: near, beside the name
    assert [i["id"] for i in slip["items"]] == [created["id"]] and slip["closeMatches"] is True
    assert _typed(as_user, f"{family} 6/2/1975")["items"] == []
    apart = _typed(as_user, f"{family} 3/14/1990", birthDate="1990-03-15")
    assert apart["items"] == []  # the two dates disagree


def test_a_date_alone_finds_nobody_and_a_whole_phone_is_exact(as_user: Client) -> None:
    created = register(as_user)
    for typed in ("3/14/1990", "3/15/1990"):
        found = _typed(as_user, typed)
        assert found["items"] == [] and "closeMatches" not in found
    number = created["phones"][0]["number"][2:]
    spaced = f"({number[:3]}) {number[3:6]}-{number[6:]}"
    assert [i["id"] for i in _typed(as_user, spaced)["items"]] == [created["id"]]
    other = number[:-1] + str((int(number[-1]) + 1) % 10)
    assert _typed(as_user, other)["items"] == []  # a slip alone is never near anybody


def test_near_matches_are_five_at_most_and_have_no_next_page(as_user: Client) -> None:
    for n in range(7):
        register(as_user, name={"family": "Castellanos", "given": [f"Ana{n}"]},
                 duplicateCheck="override", duplicateOverrideReason="Test patients.")
    near = _typed(as_user, "Castelanos")
    assert len(near["items"]) == 5 and near["closeMatches"] is True and "nextCursor" not in near
    assert as_user("fd").post("/api/v1/patients/search", json={
        "criteria": {"query": "Castelanos"}, "limit": 2}).json().get("nextCursor") is None


def test_a_typed_search_needs_a_letter_and_patients_search(as_user: Client) -> None:
    for blank in ("", "   "):
        response = as_user("fd").post("/api/v1/patients/search",
                                      json={"criteria": {"query": blank}})
        assert response.status_code == 422, (blank, response.text)
    assert as_user("dsp").post("/api/v1/patients/search",
                               json={"criteria": {"query": "k"}}).status_code == 403


def test_search_refuses_a_bad_cursor_and_needs_patients_search(as_user: Client) -> None:
    bad = as_user("fd").post("/api/v1/patients/search", json={
        "criteria": {"mrn": "TEST-000001"}, "cursor": "bm90LWFuLW9mZnNldA"})
    assert bad.status_code == 400
    assert problem_code(bad) == "invalid-cursor"
    assert as_user("dsp").post("/api/v1/patients/search",
                               json={"criteria": {"mrn": "TEST-000001"}}).status_code == 403


# -------------------------------------------------------------------------------- identifiers
def test_add_and_list_identifiers(as_user: Client) -> None:
    created = register(as_user)
    path = f"/api/v1/patients/{created['id']}/identifiers"
    added = as_user("fd").post(path, json={"type": "PI", "system": "urn:oid:2.16.840.1.113883.3.0",
                                           "value": "TEST-PI-77"})
    assert added.status_code == 201, added.text
    assert added.json()["value"] == "TEST-PI-77"
    listed = as_user("fd").get(path)
    assert {i["type"] for i in listed.json()["items"]} == {"MR", "PI"}


def test_add_identifier_refusals(as_user: Client) -> None:
    created = register(as_user)
    path = f"/api/v1/patients/{created['id']}/identifiers"
    assert as_user("ma").post(path, json={"type": "PI", "value": "X"}).status_code == 403
    mr = as_user("fd").post(path, json={"type": "MR", "value": "TEST-000050"})
    assert mr.status_code == 422  # MR is not an accepted type
    mrn_system = as_user("fd").post(path, json={"type": "PI", "system": MRN_SYSTEM,
                                                "value": "TEST-000050"})
    assert mrn_system.status_code == 422
    assert problem_code(mrn_system) == "business-rule-violation"
    other = as_user("md-b").post(path, json={"type": "PI", "value": "X"})
    assert other.status_code in (403, 404)  # md-b may not update; either way nothing leaks


# ---------------------------------------------------------------------------- related persons
def _add_contact(as_user: Client, patient_id: str) -> Any:
    return as_user("fd").post(f"/api/v1/patients/{patient_id}/related-persons", json={
        "name": {"family": "Lindgren118", "given": ["Mats22"]},
        "relationships": [{"system": "http://terminology.hl7.org/CodeSystem/v3-RoleCode",
                           "code": "EMC", "display": "emergency contact"}],
        "phones": [{"number": "+12175550199"}]})


def test_add_list_and_update_a_related_person(as_user: Client) -> None:
    created = register(as_user)
    added = _add_contact(as_user, created["id"])
    assert added.status_code == 201, added.text
    assert added.headers["ETag"] == '"1"'
    related_id = added.json()["id"]
    path = f"/api/v1/patients/{created['id']}/related-persons/{related_id}"
    assert len(as_user("fd").get(f"/api/v1/patients/{created['id']}/related-persons")
               .json()["items"]) == 1
    patched = as_user("fd").patch(path, json={"phones": [{"number": "+12175550123"}]},
                                  headers={"If-Match": '"1"',
                                           "Content-Type": "application/merge-patch+json"})
    assert patched.status_code == 200, patched.text
    assert patched.headers["ETag"] == '"2"'
    assert patched.json()["phones"] == [{"number": "+12175550123", "textMessages": False}]


def test_update_related_person_needs_a_current_if_match(as_user: Client) -> None:
    created = register(as_user)
    related_id = _add_contact(as_user, created["id"]).json()["id"]
    path = f"/api/v1/patients/{created['id']}/related-persons/{related_id}"
    patch: dict[str, Any] = {"phones": []}
    missing = as_user("fd").patch(path, json=patch)
    assert missing.status_code == 428
    assert problem_code(missing) == "precondition-required"
    stale = as_user("fd").patch(path, json=patch, headers={"If-Match": '"7"'})
    assert stale.status_code == 412
    assert stale.headers["ETag"] == '"1"'
    assert as_user("ma").patch(path, json=patch, headers={"If-Match": '"1"'}).status_code == 403


def test_related_person_validation_and_other_clinic(as_user: Client) -> None:
    created = register(as_user)
    path = f"/api/v1/patients/{created['id']}/related-persons"
    no_relationship = as_user("fd").post(path, json={"name": {"family": "Lindgren118"},
                                                     "relationships": []})
    assert no_relationship.status_code == 422
    assert as_user("md-b").get(path).status_code == 404


# ------------------------------------------------------------------------------- update patient
MERGE_PATCH = {"Content-Type": "application/merge-patch+json"}


def test_update_patient_with_if_match(as_user: Client) -> None:
    created = register(as_user)
    path = f"/api/v1/patients/{created['id']}"
    patched = as_user("fd").patch(path, json={
        "preferredName": "Kai", "phones": [{"number": "+12175550111", "textMessages": True}],
        "maritalStatus": "M", "address": {"lines": ["7 Test Road"], "city": "Springfield",
                                          "state": "IL", "postalCode": "62701", "country": "US"}},
        headers={"If-Match": '"1"', **MERGE_PATCH})
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert patched.headers["ETag"] == '"2"'
    assert body["preferredName"] == "Kai" and body["maritalStatus"] == "M"
    assert body["name"]["family"] == "Lindgren118"  # untouched
    assert body["phones"] == [{"number": "+12175550111", "textMessages": True}]
    cleared = as_user("fd").patch(path, json={"preferredName": None, "maritalStatus": None},
                                  headers={"If-Match": '"2"', **MERGE_PATCH})
    assert cleared.status_code == 200, cleared.text
    assert "preferredName" not in cleared.json() and "maritalStatus" not in cleared.json()


def test_update_patient_refusals(as_user: Client) -> None:
    created = register(as_user)
    path = f"/api/v1/patients/{created['id']}"
    change = {"preferredName": "Kai"}
    assert as_user("fd").patch(path, json=change).status_code == 428
    stale = as_user("fd").patch(path, json=change, headers={"If-Match": '"9"'})
    assert stale.status_code == 412 and stale.headers["ETag"] == '"1"'
    assert as_user("ma").patch(path, json=change, headers={"If-Match": '"1"'}).status_code == 403
    no_name = as_user("fd").patch(path, json={"name": None}, headers={"If-Match": '"1"'})
    assert no_name.status_code == 422 and problem_code(no_name) == "business-rule-violation"
    unknown = as_user("fd").patch(path, json={"mrn": "X"}, headers={"If-Match": '"1"'})
    assert unknown.status_code == 422  # the MRN is never patched; the body is closed
    other = as_user("md-b").patch(path, json=change, headers={"If-Match": '"1"'})
    assert other.status_code in (403, 404)


# ------------------------------------------------------------------------------------ summaries
def test_summaries_in_request_order_leave_out_unknown_ids(as_user: Client, world: World) -> None:
    first = register(as_user)
    second = register(as_user, name={"family": "Okafor", "given": ["Ada"]},
                      birthDate="1975-06-01", phones=[])
    unknown = "00000000-0000-4000-8000-000000000001"
    response = as_user("ma").post("/api/v1/patients/summaries", json={
        "patientIds": [second["id"], unknown, first["id"]]})
    assert response.status_code == 200, response.text
    assert [i["id"] for i in response.json()["items"]] == [second["id"], first["id"]]
    assert world.audited[-1] == [UUID(second["id"]), UUID(first["id"])]  # each ID returned


def test_summaries_from_another_clinic_and_validation(as_user: Client) -> None:
    created = register(as_user)
    other = as_user("md-b").post("/api/v1/patients/summaries", json={"patientIds": [created["id"]]})
    assert other.status_code == 200 and other.json()["items"] == []
    too_many = as_user("ma").post("/api/v1/patients/summaries", json={
        "patientIds": [created["id"]] * 51})
    assert too_many.status_code == 422
    assert as_user("dsp").post("/api/v1/patients/summaries",
                               json={"patientIds": [created["id"]]}).status_code == 403


# --------------------------------------------------------------------------- restrict, unrestrict
def test_restrict_then_unrestrict(as_user: Client, world: World) -> None:
    created = register(as_user)
    base = f"/api/v1/patients/{created['id']}"
    restricted = as_user("adm").post(f"{base}/restrict", json={
        "category": "vip", "reason": "Staff member's family."})
    assert restricted.status_code == 200, restricted.text
    assert restricted.json()["restricted"] is True and restricted.json()["category"] == "vip"
    assert world.details[-1] == ("update", "Staff member's family.")
    assert problem_code(as_user("md").get(base)) == "break-glass-required"
    lifted = as_user("adm").post(f"{base}/unrestrict", json={"reason": "No longer needed."})
    assert lifted.status_code == 200 and lifted.json()["restricted"] is False
    assert as_user("md").get(base).status_code == 200


def test_restrict_refusals(as_user: Client) -> None:
    created = register(as_user)
    base = f"/api/v1/patients/{created['id']}"
    body = {"category": "sensitive", "reason": "Requested by the patient."}
    assert as_user("fd").post(f"{base}/restrict", json=body).status_code == 403
    assert as_user("adm").post(f"{base}/restrict", json={"category": "other",
                                                         "reason": "x"}).status_code == 422
    assert as_user("adm").post(f"{base}/restrict", json={"category": "vip"}).status_code == 422
    assert as_user("adm").post(
        "/api/v1/patients/00000000-0000-4000-8000-000000000002/restrict",
        json=body).status_code == 404


# ------------------------------------------------------------------------------ the audit hook
def test_search_and_register_name_their_patients_for_the_audit(as_user: Client,
                                                              world: World) -> None:
    created = register(as_user)
    assert world.audited[-1] == [UUID(created["id"])]  # register: x-audit patient "result"
    as_user("fd").post("/api/v1/patients/search", json={"criteria": {"mrn": created["mrn"]}})
    assert world.audited[-1] == [UUID(created["id"])]  # search: the patients returned
    override = as_user("fd").post("/api/v1/patients", json=new_patient(
        phones=[], duplicateCheck="override", duplicateOverrideReason="Checked the ID."))
    assert override.status_code == 201
    assert ("create", "Checked the ID.") in world.details


# ------------------------------------------------------------------- primary provider (#212)
PROVIDER = UUID("6f7a8b9c-0d1e-4f2a-9b3c-4d5e6f7a8b9c")
OTHER_CLINICS = UUID("7a8b9c0d-1e2f-4a3b-8c4d-5e6f7a8b9c0d")


def _providers(world: World) -> None:
    world.providers[DEV_USERS["fd"].organization_id] = {PROVIDER}
    world.providers[DEV_USERS["md-b"].organization_id] = {OTHER_CLINICS}


def test_register_and_patch_the_primary_provider(as_user: Client, world: World) -> None:
    _providers(world)
    created = register(as_user, generalPractitionerId=str(PROVIDER))
    assert created["generalPractitionerId"] == str(PROVIDER)
    path = f"/api/v1/patients/{created['id']}"
    assert as_user("fd").get(path).json()["generalPractitionerId"] == str(PROVIDER)
    cleared = as_user("fd").patch(path, json={"generalPractitionerId": None},
                                  headers={"If-Match": '"1"', **MERGE_PATCH})
    assert cleared.status_code == 200, cleared.text
    assert "generalPractitionerId" not in cleared.json() and cleared.headers["ETag"] == '"2"'
    untouched = as_user("fd").patch(path, json={"preferredName": "Kai"},
                                    headers={"If-Match": '"2"', **MERGE_PATCH})
    assert "generalPractitionerId" not in untouched.json()
    set_again = as_user("fd").patch(path, json={"generalPractitionerId": str(PROVIDER)},
                                    headers={"If-Match": '"3"', **MERGE_PATCH})
    assert set_again.json()["generalPractitionerId"] == str(PROVIDER)
    kept = as_user("fd").patch(path, json={"preferredName": "Kaia"},
                               headers={"If-Match": '"4"', **MERGE_PATCH})
    assert kept.json()["generalPractitionerId"] == str(PROVIDER)  # absent means unchanged


def test_the_primary_provider_must_be_this_clinics(as_user: Client, world: World) -> None:
    _providers(world)
    for provider in (OTHER_CLINICS, UUID("00000000-0000-4000-8000-000000000009")):
        refused = as_user("fd").post("/api/v1/patients",
                                     json=new_patient(generalPractitionerId=str(provider)))
        assert refused.status_code == 422, refused.text
        assert refused.json()["errors"] == [
            {"in": "body", "pointer": "/generalPractitionerId", "code": "invalid-reference"}]
    assert not world.patients.get(DEV_USERS["fd"].organization_id)  # nothing was registered
    created = register(as_user)
    path = f"/api/v1/patients/{created['id']}"
    bad = as_user("fd").patch(path, json={"generalPractitionerId": str(OTHER_CLINICS)},
                              headers={"If-Match": '"1"', **MERGE_PATCH})
    assert bad.status_code == 422 and bad.json()["errors"][0]["pointer"] == "/generalPractitionerId"
    assert as_user("fd").get(path).headers["ETag"] == '"1"'  # nothing changed
    assert as_user("fd").patch(path, json={"generalPractitionerId": "x"},
                               headers={"If-Match": '"1"', **MERGE_PATCH}).status_code == 422
    change = {"generalPractitionerId": str(PROVIDER)}
    assert as_user("fd").patch(path, json=change, headers=MERGE_PATCH).status_code == 428
    stale = as_user("fd").patch(path, json=change, headers={"If-Match": '"9"', **MERGE_PATCH})
    assert stale.status_code == 412 and stale.headers["ETag"] == '"1"'
    assert as_user("ma").patch(path, json=change,
                               headers={"If-Match": '"1"', **MERGE_PATCH}).status_code == 403
    other = as_user("md-b").patch(path, json=change, headers={"If-Match": '"1"', **MERGE_PATCH})
    assert other.status_code in (403, 404)


# --- D138 (1a): the home facility at registration ---------------------------------------

def test_register_records_the_users_only_facility_as_home(as_user: Client) -> None:
    created = as_user("fd").post("/api/v1/patients", json=new_patient())
    assert created.status_code == 201, created.text
    assert created.json()["homeFacilityId"] == str(FACILITY_A)


def test_register_takes_a_named_facility_of_the_user(as_user: Client) -> None:
    created = as_user("fd").post("/api/v1/patients",
                                 json=new_patient(homeFacilityId=str(FACILITY_A)))
    assert created.status_code == 201, created.text
    assert created.json()["homeFacilityId"] == str(FACILITY_A)


def test_register_refuses_a_facility_that_is_not_the_users(as_user: Client) -> None:
    refused = as_user("fd").post("/api/v1/patients",
                                 json=new_patient(homeFacilityId=str(FACILITY_B)))
    assert refused.status_code == 404, refused.text


def test_register_with_home_facility_needs_patients_create(as_user: Client) -> None:
    refused = as_user("none").post("/api/v1/patients",
                                   json=new_patient(homeFacilityId=str(FACILITY_A)))
    assert refused.status_code == 403, refused.text


def test_home_facility_rule() -> None:
    both = frozenset({FACILITY_A, FACILITY_B})
    assert service.home_facility(both, FACILITY_B) == FACILITY_B
    assert service.home_facility(frozenset({FACILITY_A}), None) == FACILITY_A
    assert service.home_facility(frozenset(), None) is None
    assert service.home_facility(both, None, required=False) is None
    with pytest.raises(ValidationFailed) as several:
        service.home_facility(both, None)
    assert several.value.extensions["errors"][0]["pointer"] == "/homeFacilityId"
    with pytest.raises(NotFound):
        service.home_facility(frozenset({FACILITY_A}), FACILITY_B)
