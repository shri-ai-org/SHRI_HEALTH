"""The stroke flowsheet's API with in-memory storage (#635 W8): who may enter, verify and correct,
the deterioration warnings, the neuro-check timer and the events. Synthetic data only."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core import deps, events
from app.core.deps import DEV_USERS, FACILITY_B, CurrentUser, current_user
from app.modules.patients.schemas import StaffRef

from .. import flowsheets_api, flowsheets_service
from ..flowsheets_repository import DueOrder, WorklistVisit
from ..flowsheets_rules import SCALES, Limits
from ..flowsheets_schemas import FlowsheetReading
from ..repository import EncounterHead
from .fakes import World
from .flowsheet_fakes import FakeFlowsheets, Sheet, minutes

Client = Callable[[str], TestClient]
API = "/api/v1"
T0 = datetime(2026, 12, 17, 17, 0, tzinfo=UTC)
EYE, VERBAL, MOTOR = SCALES["gcs"].items
CLINICAL = ("ma", "rn", "md", "app")


@pytest.fixture
def sheet(fake_app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> Sheet:
    sheet = Sheet(started=T0, now=T0 + minutes(5))
    fakes = FakeFlowsheets(sheet)

    def store(user: CurrentUser = Depends(current_user)) -> FakeFlowsheets:
        sheet.user = user  # the database knows it from the session
        return fakes

    async def publish(db: Any, event: str, subject: str, data: dict[str, Any], *,
                      facility_id: UUID | None, patient_id: UUID | None) -> None:
        assert events.TYPE.match(event) and events.SUBJECT.match(subject)
        assert facility_id is not None and patient_id is not None  # the stream filters on both
        sheet.events.append((event, subject, events._check_data(data)))

    fake_app.dependency_overrides[flowsheets_api.flowsheet_repository] = lambda: fakes
    fake_app.dependency_overrides[flowsheets_api.flowsheet_store] = store
    monkeypatch.setattr(flowsheets_api, "_now", lambda: sheet.now)
    monkeypatch.setattr(flowsheets_service, "publish", publish)
    monkeypatch.setitem(events.SOURCES, "flowsheet", "/encounters")
    for name, like in (("ma2", "ma"), ("rn2", "rn")):
        monkeypatch.setitem(deps.DEV_USERS, name, replace(DEV_USERS[like], id=uuid.uuid4()))
    return sheet


def gcs(eye: int, verbal: int | str, motor: int, at: datetime) -> dict[str, Any]:
    items = [{"code": EYE, "value": eye},
             {"code": VERBAL, **({"value": verbal} if isinstance(verbal, int)
                                 else {"notTestable": verbal})},
             {"code": MOTOR, "value": motor}]
    return {"flowsheet": "gcs", "effectiveAt": at.isoformat(), "items": items,
            "total": sum(i["value"] for i in items if "value" in i)}


def nihss(total: int, at: datetime) -> dict[str, Any]:
    left, items = total, []
    for code, item in SCALES["nihss"].items.items():
        items.append({"code": code, "value": min(left, item.highest)})
        left -= min(left, item.highest)
    return {"flowsheet": "nihss", "effectiveAt": at.isoformat(), "total": total, "items": items}


def save(client: TestClient, visit: UUID, body: dict[str, Any]) -> dict[str, Any]:
    done = client.post(f"{API}/encounters/{visit}/flowsheet-entries", json=body)
    assert done.status_code == 201, done.text
    entry: dict[str, Any] = done.json()
    assert done.headers["ETag"] == entry["version"]
    assert done.headers["Location"] == f"{API}/flowsheet-entries/{entry['id']}"
    return entry


def act(client: TestClient, entry: dict[str, Any], action: str, json: Any = None,
        version: str | None = None) -> Any:
    return client.post(f"{API}/flowsheet-entries/{entry['id']}/{action}", json=json,
                       headers={"If-Match": version or entry["version"]})


def checks(client: TestClient, visit: UUID) -> dict[str, Any]:
    found = client.get(f"{API}/encounters/{visit}/neuro-checks")
    assert found.status_code == 200, found.text
    body: dict[str, Any] = found.json()
    return body


def listed(client: TestClient, world: World, visit: UUID, **params: Any) -> list[dict[str, Any]]:
    found = client.get(f"{API}/patients/{world.encounters[visit].patient_id}/flowsheet-entries",
                       params={"flowsheet": "nihss", **params})
    assert found.status_code == 200, found.text
    items: list[dict[str, Any]] = found.json()["items"]
    return items


# ------------------------------------------------------------------------ entering and verifying
def test_an_ma_entry_is_pending_until_an_rn_verifies_it(as_user: Client, world: World,
                                                        sheet: Sheet) -> None:
    visit = world.add_encounter()
    entry = save(as_user("ma"), visit, nihss(12, T0))
    assert entry["verification"] == "pending" and entry["total"] == 12
    assert "verifiedBy" not in entry and "verifiedAt" not in entry
    assert len(entry["items"]) == 15 and entry["totalComplete"] is True
    sheet.now += minutes(4)
    done = act(as_user("rn"), entry, "verify")
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["verification"] == "verified"
    assert body["verifiedBy"]["id"] == str(DEV_USERS["rn"].id)
    assert body["recordedBy"]["id"] == str(DEV_USERS["ma"].id)  # still who entered it
    assert body["items"] == entry["items"] and done.headers["ETag"] == '"2"'
    assert [(e, d.get("verification")) for e, _, d in sheet.events] == [
        ("flowsheet.entry-saved", "pending"), ("flowsheet.entry-verified", None)]
    assert all(s == f"flowsheet/{visit}" for _, s, _ in sheet.events)
    assert world.audited == [world.encounters[visit].patient_id] * 2


@pytest.mark.parametrize("who", ["rn", "md", "app"])
def test_entries_by_rn_md_and_app_are_verified_when_saved(as_user: Client, world: World,
                                                          sheet: Sheet, who: str) -> None:
    entry = save(as_user(who), world.add_encounter(), nihss(3, T0))
    assert entry["verification"] == "verified"
    assert entry["verifiedBy"]["id"] == entry["recordedBy"]["id"] == str(DEV_USERS[who].id)


def test_who_can_verify(as_user: Client, world: World, sheet: Sheet) -> None:
    entry = save(as_user("ma"), world.add_encounter(), nihss(12, T0))
    for who in ("ma", "ma2", "fd", "adm", "bil", "co", "none"):
        assert act(as_user(who), entry, "verify").status_code == 403, who
    assert sheet.entries[UUID(entry["id"])].verified_at is None
    assert act(as_user("app"), entry, "verify", version='"9"').status_code == 412
    assert as_user("md").post(f"{API}/flowsheet-entries/{entry['id']}/verify").status_code == 428
    assert act(as_user("md"), entry, "verify").status_code == 200
    again = act(as_user("md"), entry, "verify", version='"2"')
    assert again.status_code == 409 and again.json()["currentState"] == "verified"


def test_roles_without_clinical_access_see_and_enter_nothing(as_user: Client, world: World,
                                                             sheet: Sheet) -> None:
    visit = world.add_encounter()
    patient = world.encounters[visit].patient_id
    for who in ("fd", "adm", "bil", "sup", "none"):
        c = as_user(who)
        assert c.get(f"{API}/encounters/{visit}/neuro-checks").status_code == 403, who
        assert c.get(f"{API}/patients/{patient}/flowsheet-entries",
                     params={"flowsheet": "gcs"}).status_code == 403, who
        assert c.post(f"{API}/encounters/{visit}/flowsheet-entries",
                      json=nihss(3, T0)).status_code == 403, who
    assert sheet.entries == {}


def test_an_entry_needs_an_open_visit_the_right_place_and_an_open_chart(
        as_user: Client, world: World, sheet: Sheet) -> None:
    def status(visit: UUID, who: str = "rn") -> tuple[int, str]:
        done = as_user(who).post(f"{API}/encounters/{visit}/flowsheet-entries",
                                 json=nihss(3, T0))
        return done.status_code, done.json()["code"]

    assert status(world.add_encounter(status="finished")) == (409, "invalid-state-transition")
    assert status(world.add_encounter(facility_id=FACILITY_B)) == (404, "not-found")
    assert status(uuid.uuid4()) == (404, "not-found")
    restricted = world.add_encounter()
    world.restricted.add(world.encounters[restricted].patient_id)
    assert status(restricted) == (403, "break-glass-required")
    assert sheet.entries == {}


# Vimal, 22 Dec (#635, section B item 2): entries at any time while the visit is open, at every
# step and as often as needed: checked in, roomed, with the provider, or under observation (an
# in-progress visit without an appointment, like Gerald's); never once it is checked out or closed.
@pytest.mark.parametrize(("step", "status"), [
    ("checked in", "arrived"), ("roomed", "triaged"), ("with the provider", "in-progress"),
    ("under observation, no appointment", "in-progress")])
def test_entries_at_every_step_of_an_open_visit_and_repeatedly(
        as_user: Client, world: World, sheet: Sheet, step: str, status: str) -> None:
    visit = world.add_encounter(status=status)
    for n, who in enumerate(["ma", "rn", "ma", "md"]):
        sheet.now += minutes(7)  # any interval
        save(as_user(who), visit, nihss(4 + n, sheet.now))
    assert [e["total"] for e in listed(as_user("md"), world, visit)] == [7, 6, 5, 4], step


@pytest.mark.parametrize("status", ["checked-out", "finished", "cancelled", "entered-in-error"])
def test_no_entry_once_the_visit_is_checked_out_or_closed(as_user: Client, world: World,
                                                          sheet: Sheet, status: str) -> None:
    visit = world.add_encounter(status="in-progress")
    save(as_user("ma"), visit, nihss(4, T0))
    order(as_user("md"), visit)
    if status == "checked-out":  # the appointment; the encounter itself closes later
        sheet.checked_out.add(visit)
    else:
        world.encounters[visit].status = status
    done = as_user("ma").post(f"{API}/encounters/{visit}/flowsheet-entries", json=nihss(5, T0))
    assert (done.status_code, done.json()["code"]) == (409, "invalid-state-transition")
    assert done.json()["currentState"] == status
    assert checks(as_user("rn"), visit)["status"] == "stopped"
    assert order(as_user("md"), visit, intervalMinutes=15).status_code == 409


def test_what_is_refused(as_user: Client, world: World, sheet: Sheet) -> None:
    visit = world.add_encounter()

    def refused(body: dict[str, Any]) -> list[tuple[str, str]]:
        done = as_user("ma").post(f"{API}/encounters/{visit}/flowsheet-entries", json=body)
        assert done.status_code == 422, done.text
        return [(e["pointer"], e["code"]) for e in done.json()["errors"]]

    good = gcs(4, 5, 6, T0)
    assert refused({**good, "total": 14}) == [("/total", "out-of-range")]
    assert refused({**good, "effectiveAt": (T0 - minutes(1)).isoformat()}) == [
        ("/effectiveAt", "out-of-range")]  # before the visit
    assert refused({**good, "effectiveAt": (sheet.now + minutes(1)).isoformat()}) == [
        ("/effectiveAt", "out-of-range")]
    assert refused({k: v for k, v in good.items() if k != "items"})
    assert refused({**good, "verification": "verified"})  # never the caller's to say
    assert refused({**good, "items": good["items"][:2]})
    assert refused({**nihss(3, T0), "items": nihss(3, T0)["items"][:14]}) == [
        ("/items", "required")]
    assert sheet.entries == {} and sheet.events == []


def test_an_item_that_cannot_be_tested(as_user: Client, world: World, sheet: Sheet) -> None:
    entry = save(as_user("rn"), world.add_encounter(), gcs(4, "intubated", 6, T0))
    assert entry["total"] == 10 and entry["totalComplete"] is False
    assert entry["items"][1] == {"code": VERBAL, "display": "Verbal", "notTestable": "intubated"}


def test_totals_with_other_items_tested_are_not_compared(as_user: Client, world: World,
                                                         sheet: Sheet) -> None:
    visit = world.add_encounter()
    first = save(as_user("rn"), visit, gcs(4, 5, 6, T0))
    second = save(as_user("rn"), visit, gcs(4, "intubated", 6, T0 + minutes(2)))
    third = save(as_user("rn"), visit, gcs(4, "intubated", 5, T0 + minutes(4)))
    assert [e["comparable"] for e in (first, second, third)] == [True, False, True]
    assert checks(as_user("md"), visit)["warnings"] == []  # 15, then 10 of 10 possible
    by_id = {e["id"]: e for e in listed(as_user("md"), world, visit, flowsheet="gcs")}
    assert by_id[second["id"]]["comparable"] is False


# --------------------------------------------------------------------------------- corrections
def fix(total: int, at: datetime = T0, reason: str = "Scored the wrong side.") -> dict[str, Any]:
    body = nihss(total, at)
    return {"effectiveAt": body["effectiveAt"], "total": total, "items": body["items"],
            "reason": reason}


def test_a_correction_keeps_the_history(as_user: Client, world: World, sheet: Sheet) -> None:
    visit = world.add_encounter()
    wrong = save(as_user("rn"), visit, nihss(12, T0))
    sheet.now += minutes(2)
    done = act(as_user("rn"), wrong, "correct", fix(11))
    assert done.status_code == 201, done.text
    right = done.json()
    assert right["id"] != wrong["id"] and right["correctsEntryId"] == wrong["id"]
    assert right["total"] == 11 and right["verification"] == "verified"
    assert [e["id"] for e in listed(as_user("md"), world, visit)] == [right["id"]]
    history = {e["id"]: e for e in listed(as_user("md"), world, visit,
                                          includeEnteredInError=True)}
    old = history[wrong["id"]]
    assert old["total"] == 12 and old["items"] == wrong["items"]  # never overwritten
    assert old["status"] == "entered-in-error" and old["correctedByEntryId"] == right["id"]
    assert old["statusReason"] == "Scored the wrong side."
    assert old["statusChangedBy"]["id"] == str(DEV_USERS["rn"].id) and old["statusChangedAt"]
    again = act(as_user("rn"), wrong, "correct", fix(10), version=old["version"])
    assert again.status_code == 409
    assert act(as_user("rn"), right, "correct", fix(10), version='"9"').status_code == 412


def test_who_can_correct_what(as_user: Client, world: World, sheet: Sheet) -> None:
    visit = world.add_encounter()
    mine = save(as_user("ma"), visit, nihss(12, T0))
    for who in ("ma2", "rn", "fd", "adm", "bil"):
        assert act(as_user(who), mine, "correct", fix(11)).status_code == 403, who
    own = act(as_user("ma"), mine, "correct", fix(11))
    assert own.status_code == 201 and own.json()["verification"] == "pending"  # still an MA's
    act(as_user("rn"), own.json(), "verify")
    late = act(as_user("ma"), own.json(), "correct", fix(10), version='"2"')
    assert late.status_code == 403  # verified: no longer the MA's to change
    by_doctor = act(as_user("app"), own.json(), "correct", fix(10), version='"2"')
    assert by_doctor.status_code == 201 and by_doctor.json()["verification"] == "verified"
    nurse = save(as_user("rn"), visit, nihss(9, T0))
    assert act(as_user("rn2"), nurse, "correct", fix(8)).status_code == 403


def test_an_entry_that_should_not_exist(as_user: Client, world: World, sheet: Sheet) -> None:
    visit = world.add_encounter()
    pending, nurse = save(as_user("ma"), visit, nihss(12, T0)), save(as_user("rn"), visit,
                                                                     nihss(9, T0))
    why = {"reason": "Recorded on the wrong patient."}
    assert act(as_user("ma"), pending, "entered-in-error", why).status_code == 403
    assert act(as_user("rn"), pending, "entered-in-error", why).status_code == 403  # not theirs
    assert act(as_user("rn2"), nurse, "entered-in-error", why).status_code == 403
    done = act(as_user("rn"), nurse, "entered-in-error", why)
    assert done.status_code == 200 and done.json()["status"] == "entered-in-error"
    assert act(as_user("md"), pending, "entered-in-error", why).status_code == 200
    assert listed(as_user("md"), world, visit) == []
    assert act(as_user("md"), pending, "verify", version='"2"').json()["currentState"] == (
        "entered-in-error")


def test_the_visit_may_have_ended(as_user: Client, world: World, sheet: Sheet) -> None:
    visit = world.add_encounter()
    entry = save(as_user("ma"), visit, nihss(12, T0))
    world.encounters[visit].status = "finished"
    sheet.ended, sheet.now = T0 + minutes(10), T0 + minutes(60)
    outside = act(as_user("md"), entry, "correct", fix(11, T0 + minutes(30)))
    assert outside.status_code == 422  # after the visit
    assert act(as_user("md"), entry, "verify").status_code == 200


# ------------------------------------------------------------------------------------- warnings
def run(client: TestClient, visit: UUID, sheet: Sheet, *totals: int) -> list[dict[str, Any]]:
    out = []
    for total in totals:
        out.append(save(client, visit, nihss(total, sheet.now)))
        sheet.now += minutes(20)
    return out


def test_a_warning_at_the_limit_and_not_below(as_user: Client, world: World, sheet: Sheet
                                              ) -> None:
    visit = world.add_encounter()
    run(as_user("rn"), visit, sheet, 14, 7, 10)
    assert checks(as_user("md"), visit)["warnings"] == []
    best, latest = sheet.now - minutes(40), sheet.now
    run(as_user("rn"), visit, sheet, 11)
    warning, = checks(as_user("md"), visit)["warnings"]
    assert (warning["rule"], warning["change"], warning["threshold"]) == ("nihss-rise", 4, 4)
    assert warning["best"]["total"] == 7 and warning["latest"]["total"] == 11
    assert datetime.fromisoformat(warning["best"]["effectiveAt"]) == best
    assert datetime.fromisoformat(warning["latest"]["effectiveAt"]) == latest
    assert [d["warning"] for e, _, d in sheet.events if e == "flowsheet.entry-saved"] == [
        False, False, False, True]


def test_a_gcs_fall_warns_too(as_user: Client, world: World, sheet: Sheet) -> None:
    visit = world.add_encounter()
    save(as_user("rn"), visit, gcs(4, 5, 6, T0))
    save(as_user("rn"), visit, gcs(4, 4, 6, T0 + minutes(2)))
    assert checks(as_user("rn"), visit)["warnings"] == []
    save(as_user("rn"), visit, gcs(3, 4, 6, T0 + minutes(4)))
    warning, = checks(as_user("rn"), visit)["warnings"]
    assert (warning["rule"], warning["change"], warning["threshold"]) == ("gcs-fall", 2, 2)


def test_a_pending_entry_warns_at_once_and_says_so(as_user: Client, world: World, sheet: Sheet
                                                   ) -> None:
    visit = world.add_encounter()
    run(as_user("rn"), visit, sheet, 7)
    entry, = run(as_user("ma"), visit, sheet, 12)
    warning, = checks(as_user("md"), visit)["warnings"]
    assert warning["latest"]["verification"] == "pending"
    assert warning["best"]["verification"] == "verified"
    act(as_user("rn"), entry, "verify")
    after, = checks(as_user("md"), visit)["warnings"]
    assert after["id"] == warning["id"] and after["latest"]["verification"] == "verified"


def test_a_correction_withdraws_a_warning_and_keeps_it(as_user: Client, world: World,
                                                       sheet: Sheet) -> None:
    visit = world.add_encounter()
    _, wrong = run(as_user("rn"), visit, sheet, 7, 12)
    at = sheet.now - minutes(20)
    done = act(as_user("rn"), wrong, "correct", fix(8, at))
    assert done.status_code == 201
    warning, = checks(as_user("md"), visit)["warnings"]
    assert warning["withdrawnBy"]["id"] == str(DEV_USERS["rn"].id) and warning["withdrawnAt"]
    assert warning["latest"]["total"] == 12  # what was seen then
    assert sheet.events[-1][2]["warning"] is False
    refused = as_user("md").post(f"{API}/flowsheet-warnings/{warning['id']}/acknowledge")
    assert refused.status_code == 409 and refused.json()["currentState"] == "withdrawn"
    act(as_user("rn"), done.json(), "correct", fix(13, at))  # and a correction can raise one
    newest, oldest = checks(as_user("md"), visit)["warnings"]
    assert "withdrawnAt" not in newest and newest["latest"]["total"] == 13
    assert oldest["id"] == warning["id"]


def test_an_ma_alone_cannot_silence_a_warning(as_user: Client, world: World, sheet: Sheet
                                             ) -> None:
    visit = world.add_encounter()
    run(as_user("rn"), visit, sheet, 7)
    wrong, = run(as_user("ma"), visit, sheet, 12)
    fixed = act(as_user("ma"), wrong, "correct", fix(8, sheet.now - minutes(20)))
    assert fixed.status_code == 201 and fixed.json()["verification"] == "pending"
    standing, = checks(as_user("md"), visit)["warnings"]
    assert "withdrawnAt" not in standing  # no clinician has looked yet
    assert sheet.events[-1][2]["warning"] is True
    run(as_user("rn"), visit, sheet, 7)  # a nurse's other entry isn't a look at the correction
    again = act(as_user("ma"), fixed.json(), "correct", fix(9, sheet.now - minutes(40)))
    assert again.status_code == 201  # nor is correcting it once more
    assert "withdrawnAt" not in checks(as_user("md"), visit)["warnings"][0]
    assert act(as_user("rn"), again.json(), "verify").status_code == 200
    withdrawn, = checks(as_user("md"), visit)["warnings"]
    assert withdrawn["id"] == standing["id"]
    assert withdrawn["withdrawnBy"]["id"] == str(DEV_USERS["rn"].id)


def test_the_doctor_acknowledges_a_warning(as_user: Client, world: World, sheet: Sheet) -> None:
    visit = world.add_encounter()
    run(as_user("rn"), visit, sheet, 7, 12)
    warning, = checks(as_user("md"), visit)["warnings"]
    path = f"{API}/flowsheet-warnings/{warning['id']}/acknowledge"
    for who in ("ma", "rn", "fd", "adm"):
        assert as_user(who).post(path).status_code == 403, who
    done = as_user("app").post(path)
    assert done.status_code == 200, done.text
    assert done.json()["acknowledgedBy"]["id"] == str(DEV_USERS["app"].id)
    assert sheet.events[-1][0] == "flowsheet.updated"
    assert as_user("md").post(path).json()["currentState"] == "acknowledged"
    run(as_user("rn"), visit, sheet, 12)  # no worse: no new warning
    assert len(checks(as_user("md"), visit)["warnings"]) == 1
    assert sheet.events[-1][2]["warning"] is False  # the only one is acknowledged
    run(as_user("rn"), visit, sheet, 15)  # worse still: a new one
    assert len(checks(as_user("md"), visit)["warnings"]) == 2
    assert as_user("md").post(f"{API}/flowsheet-warnings/{uuid.uuid4()}/acknowledge"
                              ).status_code == 404


def test_the_limits_are_the_servers(as_user: Client, fake_app: FastAPI, world: World,
                                    sheet: Sheet) -> None:
    fake_app.dependency_overrides[flowsheets_api.flowsheet_limits] = lambda: Limits(2, 1)
    visit = world.add_encounter()
    run(as_user("rn"), visit, sheet, 7, 9)
    warning, = checks(as_user("md"), visit)["warnings"]
    assert (warning["change"], warning["threshold"]) == (2, 2)


# --------------------------------------------------------------------------------- neuro checks
def order(client: TestClient, visit: UUID, **body: Any) -> Any:
    return client.post(f"{API}/encounters/{visit}/neuro-checks", json=body)


def test_the_timer_from_due_to_red(as_user: Client, world: World, sheet: Sheet) -> None:
    visit = world.add_encounter()
    assert checks(as_user("rn"), visit)["status"] == "not-ordered"
    done = order(as_user("md"), visit)
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["intervalMinutes"] == 30 and body["status"] == "late"  # none yet: due at once
    checked = sheet.now
    save(as_user("ma"), visit, nihss(7, checked))  # a pending check counts

    def status(after: float) -> str:
        sheet.now = checked + minutes(after)
        found: str = checks(as_user("rn"), visit)["status"]
        return found

    assert [status(m) for m in (0, 29, 30, 39, 40, 90)] == [
        "waiting", "waiting", "late", "late", "overdue", "overdue"]
    now = checks(as_user("rn"), visit)
    assert datetime.fromisoformat(now["nextDueAt"]) == checked + minutes(30)
    assert datetime.fromisoformat(now["overdueAt"]) == checked + minutes(40)
    assert datetime.fromisoformat(now["serverTime"]) == sheet.now


def test_changing_the_interval_keeps_who_and_when(as_user: Client, world: World, sheet: Sheet
                                                  ) -> None:
    visit = world.add_encounter()
    order(as_user("md"), visit, intervalMinutes=30)
    sheet.now += minutes(10)
    body = order(as_user("app"), visit, intervalMinutes=15).json()
    new, old = body["orders"]
    assert (new["intervalMinutes"], old["intervalMinutes"]) == (15, 30)
    assert new["orderedBy"]["id"] == old["endedBy"]["id"] == str(DEV_USERS["app"].id)
    assert old["endedAt"] == new["orderedAt"]
    assert old["endReason"] == "Interval changed from 30 to 15 minutes."
    sent = len(sheet.events)
    assert len(order(as_user("md"), visit, intervalMinutes=15).json()["orders"]) == 2
    assert len(sheet.events) == sent  # the same interval changes nothing


def test_stopping_the_checks(as_user: Client, world: World, sheet: Sheet) -> None:
    visit = world.add_encounter()
    stop = f"{API}/encounters/{visit}/neuro-checks/stop"
    why = {"reason": "Moved to the stroke unit."}
    assert as_user("md").post(stop, json=why).json()["currentState"] == "not-ordered"
    order(as_user("md"), visit)
    assert as_user("md").post(stop, json={"reason": "  a "}).status_code == 422
    body = as_user("md").post(stop, json=why).json()
    assert body["status"] == "stopped" and "nextDueAt" not in body
    assert body["orders"][0]["endReason"] == "Moved to the stroke unit."


def test_only_a_doctor_sets_the_interval_and_only_these_four(as_user: Client, world: World,
                                                             sheet: Sheet) -> None:
    visit = world.add_encounter()
    for who in ("ma", "rn", "fd", "adm", "bil"):
        assert order(as_user(who), visit).status_code == 403, who
    for bad in (0, 10, 45, 120, "20"):
        assert order(as_user("md"), visit, intervalMinutes=bad).status_code == 422, bad
    assert [order(as_user("md"), visit, intervalMinutes=m).json()["intervalMinutes"]
            for m in (15, 20, 30, 60)] == [15, 20, 30, 60]


def test_the_checks_end_with_the_visit(as_user: Client, world: World, sheet: Sheet) -> None:
    visit = world.add_encounter()
    order(as_user("md"), visit)
    world.encounters[visit].status = "finished"
    body = checks(as_user("rn"), visit)
    assert body["status"] == "stopped" and "intervalMinutes" not in body
    assert order(as_user("md"), visit).status_code == 409


def test_the_fallback_sees_every_change(as_user: Client, world: World, sheet: Sheet) -> None:
    """Without the event stream the screen reads the timer every 15 s: ``entriesChangedAt`` must
    move on a save, a correction and a verification."""
    visit = world.add_encounter()
    assert "entriesChangedAt" not in checks(as_user("md"), visit)
    seen = []
    entry = save(as_user("ma"), visit, nihss(7, T0))
    seen.append(checks(as_user("md"), visit)["entriesChangedAt"])
    sheet.now += timedelta(seconds=30)
    act(as_user("rn"), entry, "verify")
    seen.append(checks(as_user("md"), visit)["entriesChangedAt"])
    sheet.now += timedelta(seconds=30)
    act(as_user("md"), entry, "correct", fix(8), version='"2"')
    seen.append(checks(as_user("md"), visit)["entriesChangedAt"])
    assert seen == sorted(set(seen)) and len(seen) == 3


def test_nothing_is_sent_until_core_knows_the_events(as_user: Client, world: World, sheet: Sheet,
                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delitem(events.SOURCES, "flowsheet")
    save(as_user("rn"), world.add_encounter(), nihss(3, T0))
    assert sheet.events == []


# ------------------------------------------------------------- the worklist (B3, #758, D140)
def _on_list(world: World, sheet: Sheet, status: str = "triaged", every: int | None = None,
             ordered: int = 0, facility: UUID | None = None, appointment: bool = True,
             name: str = "Kaia Lindgren", pending: int = 0) -> UUID:
    """A visit the worklist query finds, with checks every ``every`` minutes ordered ``ordered``
    minutes before the sheet's now."""
    kw: dict[str, Any] = {"status": status} | ({"facility_id": facility} if facility else {})
    visit = world.add_encounter(**kw)
    e = world.encounters[visit]
    head = EncounterHead(id=visit, patient_id=e.patient_id, facility_id=e.facility_id,
                         status=status, version=1,
                         appointment_id=uuid.uuid4() if appointment else None)
    reading = FlowsheetReading(entry_id=uuid.uuid4(), total=4, effective_at=T0,
                               verification="pending" if pending else "verified")
    sheet.worklist.append(WorklistVisit(head, name, "Exam 1", reading, None, pending))
    if every is not None:
        sheet.visit_orders[visit] = [DueOrder(
            uuid.uuid4(), every, StaffRef(id=DEV_USERS["md"].id, display_name="Dr"),  # type: ignore[arg-type]
            sheet.now - minutes(ordered))]
    else:
        sheet.visit_orders[visit] = []
    return visit


def test_the_worklist_lists_open_visits_overdue_first(as_user: Client, world: World,
                                                       sheet: Sheet) -> None:
    waiting = _on_list(world, sheet, every=30, ordered=-5, name="Ada Waiting")
    nothing = _on_list(world, sheet, status="arrived", name="Bea Unordered")
    overdue = _on_list(world, sheet, status="in-progress", every=15, ordered=20,
                       appointment=False, name="Cy Overdue", pending=2)
    late = _on_list(world, sheet, status="in-progress", every=15, ordered=5, name="Di Late")
    found = as_user("ma").get(f"{API}/neuro-checks")
    assert found.status_code == 200, found.text
    body = found.json()
    rows = body["items"]
    assert [r["encounterId"] for r in rows] == [str(v) for v in (overdue, late, waiting, nothing)]
    assert [r["status"] for r in rows] == ["overdue", "late", "waiting", "not-ordered"]
    assert [r["visitStep"] for r in rows] == [
        "under-observation", "with-provider", "roomed", "checked-in"]
    first = rows[0]
    assert first["patientName"] == "Cy Overdue" and first["roomName"] == "Exam 1"
    assert first["pendingVerification"] == 2 and first["lastNihss"]["verification"] == "pending"
    assert first["intervalMinutes"] == 15 and "lastGcs" not in first and first["openWarnings"] == 0
    assert "intervalMinutes" not in rows[3] and "nextCursor" not in body
    assert body["serverTime"] == sheet.now.isoformat().replace("+00:00", "Z")
    assert sorted(world.audited) == sorted(world.encounters[v].patient_id
                                           for v in (overdue, late, waiting, nothing))


def test_the_worklist_leaves_out_charts_the_user_may_not_open(as_user: Client, world: World,
                                                              sheet: Sheet) -> None:
    shown = _on_list(world, sheet, every=30)
    hidden = _on_list(world, sheet, every=15, ordered=60)  # overdue, but restricted
    world.restricted.add(world.encounters[hidden].patient_id)
    _on_list(world, sheet, every=30, facility=FACILITY_B)  # not at the user's facilities
    rows = as_user("rn").get(f"{API}/neuro-checks").json()["items"]
    assert [r["encounterId"] for r in rows] == [str(shown)]
    assert world.audited == [world.encounters[shown].patient_id]


def test_the_worklist_pages_and_refuses_another_facility(as_user: Client, world: World,
                                                         sheet: Sheet) -> None:
    for n in range(3):
        _on_list(world, sheet, every=30, ordered=n * 40, name=f"P{n}")
    first = as_user("md").get(f"{API}/neuro-checks", params={"limit": 2}).json()
    assert len(first["items"]) == 2 and first["nextCursor"]
    rest = as_user("md").get(f"{API}/neuro-checks",
                             params={"limit": 2, "cursor": first["nextCursor"]}).json()
    assert len(rest["items"]) == 1 and "nextCursor" not in rest
    other = as_user("md").get(f"{API}/neuro-checks", params={"facilityId": str(FACILITY_B)})
    assert (other.status_code, other.json()["code"]) == (404, "not-found")


def test_the_worklist_needs_vitals_read(as_user: Client, world: World, sheet: Sheet) -> None:
    _on_list(world, sheet, every=30)
    for who in ("fd", "adm", "bil", "sup", "none"):
        assert as_user(who).get(f"{API}/neuro-checks").status_code == 403, who
    assert world.audited == []
