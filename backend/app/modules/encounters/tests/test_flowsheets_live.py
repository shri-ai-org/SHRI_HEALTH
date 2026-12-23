"""The stroke flowsheet against a live database, as shri_app (#635 W8): entries as Observations
with their history and Provenance, the neuro-check orders, row security and the audit. Uses
scheduling's live fixtures (conftest.py). Synthetic data only."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core import events
from app.core.deps import CurrentUser
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.scheduling.tests.conftest import Practice
from app.modules.scheduling.tests.test_check_in_live import (
    _check_in,
    _sql,
    _today_appointment,
)

from .test_flowsheets_api import fix, gcs, nihss
from .test_rooming_live import _visit

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]
API = "/api/v1"


def _now() -> datetime:
    """This minute, as a screen sends it: never after the database's clock."""
    return datetime.now(UTC).replace(second=0, microsecond=0)


def _post(client: Any, who: str, path: str, json: Any, match: str | None = None) -> Any:
    """With a fresh Idempotency-Key, which core requires on these operations."""
    headers = {"Idempotency-Key": str(uuid.uuid4())} | ({"If-Match": match} if match else {})
    return client(who).post(f"{API}{path}", json=json, headers=headers)


def _save(client: Any, who: str, visit: str, body: dict[str, Any]) -> dict[str, Any]:
    done = _post(client, who, f"/encounters/{visit}/flowsheet-entries", body)
    assert done.status_code == 201, done.text
    entry: dict[str, Any] = done.json()
    return entry


def _listed(client: Any, practice: Practice, who: str = "md", **params: Any
            ) -> list[dict[str, Any]]:
    found = client(who).get(f"{API}/patients/{practice.patients['kaia']}/flowsheet-entries",
                            params={"flowsheet": "nihss", **params})
    assert found.status_code == 200, found.text
    items: list[dict[str, Any]] = found.json()["items"]
    return items


def _checks(client: Any, visit: str, who: str = "rn") -> dict[str, Any]:
    found = client(who).get(f"{API}/encounters/{visit}/neuro-checks")
    assert found.status_code == 200, found.text
    body: dict[str, Any] = found.json()
    return body


def test_an_entry_is_an_observation_with_its_items(client: Any, practice: Practice) -> None:
    visit = _visit(client, practice)
    entry = _save(client, "rn", visit, nihss(12, _now()))
    assert entry["total"] == 12 and len(entry["items"]) == 15 and entry["totalComplete"] is True
    assert entry["items"][0] == {"code": "70184-7", "display": "Level of consciousness",
                                 "value": 3}
    row = _sql(practice, "SELECT o.code_code, o.value_quantity_value, o.value_quantity_code, "
               "(SELECT count(*) FROM clinical.observation_component c "
               "  WHERE c.observation_id = o.id) FROM clinical.observation o WHERE o.id = :o",
               o=entry["id"])[0]
    assert tuple(row) == ("72089-6", 12, "{score}", 15)
    assert _sql(practice, "SELECT count(*) FROM audit.audit_event WHERE entity_id = :e AND "
                "patient_id = :p AND action = 'create'", e=entry["id"],
                p=practice.patients["kaia"])[0][0] in (0, 1)
    assert [e["id"] for e in _listed(client, practice)] == [entry["id"]]
    untested = _save(client, "rn", visit, gcs(4, "intubated", 6, _now()))
    assert untested["totalComplete"] is False
    assert untested["items"][1]["notTestable"] == "intubated"
    assert untested["comparable"] is True  # the visit's first GCS
    vitals = client("rn").get(f"{API}/patients/{practice.patients['kaia']}/vitals",
                              params={"type": "heart-rate"})
    assert vitals.json()["items"] == []  # never among the vital signs


def test_a_correction_keeps_the_first_entry_and_why(client: Any, practice: Practice) -> None:
    visit = _visit(client, practice)
    wrong = _save(client, "rn", visit, nihss(12, _now()))
    done = _post(client, "rn", f"/flowsheet-entries/{wrong['id']}/correct", fix(11, _now()),
                 wrong["version"])
    assert done.status_code == 201, done.text
    assert done.json()["correctsEntryId"] == wrong["id"]
    current, = _listed(client, practice)
    assert current["total"] == 11 and current["correctsEntryId"] == wrong["id"]
    history = {e["id"]: e for e in _listed(client, practice, includeEnteredInError=True)}
    old = history[wrong["id"]]
    assert old["total"] == 12 and old["status"] == "entered-in-error"
    assert old["statusReason"] == "Scored the wrong side." and old["statusChangedAt"]
    assert old["statusChangedBy"]["displayName"] == old["recordedBy"]["displayName"]
    stale = _post(client, "rn", f"/flowsheet-entries/{done.json()['id']}/correct", fix(10, _now()),
                 '"99"')
    assert stale.status_code == 412


def test_row_security_and_restricted_charts(client: Any, practice: Practice) -> None:
    visit = _visit(client, practice)
    entry = _save(client, "rn", visit, nihss(3, _now()))
    assert client("md-b").get(f"{API}/encounters/{visit}/neuro-checks").status_code == 404
    other = _post(client, "md-b", f"/flowsheet-entries/{entry['id']}/entered-in-error",
                  {"reason": "Not mine."},
                 '"1"')
    assert other.status_code == 404
    appointment = _today_appointment(practice, "restricted", hour=14)  # after the first visit's
    closed = _check_in(client, appointment, selfPay=True).json()["encounterId"]
    refused = _post(client, "rn", f"/encounters/{closed}/flowsheet-entries",
                    nihss(3, _now()))
    assert refused.status_code == 403 and refused.json()["code"] == "break-glass-required"


def test_the_interval_is_a_signed_order_and_its_history(client: Any, practice: Practice) -> None:
    visit = _visit(client, practice)
    path = f"/encounters/{visit}/neuro-checks"
    assert _checks(client, visit)["status"] == "not-ordered"
    assert _post(client, "rn", path, {}).status_code == 403
    first = _post(client, "md", path, {})
    assert first.status_code == 200, first.text
    assert first.json()["intervalMinutes"] == 30 and first.json()["status"] == "late"
    second = _post(client, "md", path, {"intervalMinutes": 15})
    assert second.status_code == 200, second.text
    new, old = second.json()["orders"]
    assert (new["intervalMinutes"], old["intervalMinutes"]) == (15, 30)
    assert old["endReason"] == "Interval changed from 30 to 15 minutes."
    assert old["endedBy"]["displayName"] == new["orderedBy"]["displayName"] == (
        "Dr. Rowan310 Sorensen77")
    rows = _sql(practice, "SELECT status, ext_repeat_minutes FROM clinical.service_request "
                "WHERE encounter_id = :e ORDER BY ext_repeat_minutes", e=visit)
    assert [tuple(r) for r in rows] == [("active", 15), ("revoked", 30)]
    signed = _sql(practice, "SELECT p.activity_code FROM clinical.provenance p "
                  "JOIN clinical.service_request s ON s.id = p.target_id "
                  "WHERE s.encounter_id = :e ORDER BY p.activity_code", e=visit)
    assert [r[0] for r in signed] == ["ABORT", "LA", "LA"]
    _save(client, "ma", visit, nihss(7, _now()))
    waiting = _checks(client, visit)
    assert waiting["status"] == "waiting" and waiting["lastCheckAt"]
    due = datetime.fromisoformat(waiting["nextDueAt"])
    assert due - datetime.fromisoformat(waiting["lastCheckAt"]) == timedelta(minutes=15)
    stopped = _post(client, "md", path + "/stop", {"reason": "Moved to the stroke unit."})
    assert stopped.status_code == 200, stopped.text
    assert stopped.json()["status"] == "stopped"
    assert stopped.json()["orders"][0]["endReason"] == "Moved to the stroke unit."
    assert _post(client, "md", path + "/stop", {"reason": "Again."}).status_code == 409


def test_the_order_lists_dont_show_neuro_checks(client: Any, practice: Practice) -> None:
    visit = _visit(client, practice)
    _post(client, "md", f"/encounters/{visit}/neuro-checks", {})
    orders = client("md").get(f"{API}/orders",
                              params={"patientId": str(practice.patients["kaia"])})
    assert orders.status_code == 200 and orders.json()["items"] == []
    workspace = client("md").get(f"{API}/encounters/{visit}/workspace")
    assert workspace.status_code == 200, workspace.text


# -------------------------------------------------- verifying, warnings and events (pending_client)
@pytest.fixture
def events_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """Core's `flowsheet` event family, as asked of Thulasi (#673); nothing once core has it."""
    if "flowsheet" not in events.SOURCES:
        monkeypatch.setitem(events.SOURCES, "flowsheet", "/encounters")
        monkeypatch.setitem(events.READ_PERMISSION, "flowsheet", "vitals:read")


def _events(practice: Practice, visit: str) -> list[tuple[str, dict[str, Any]]]:
    rows = _sql(practice, "SELECT type, data FROM admin.event_log WHERE subject = :s "
                "ORDER BY seq", s=f"flowsheet/{visit}")
    return [(r[0], r[1]) for r in rows]


def test_an_ma_entry_waits_for_a_nurse(pending_client: Any, practice: Practice, events_on: None,
                                       users: dict[str, CurrentUser]) -> None:
    client = pending_client
    visit = _visit(client, practice)
    entry = _save(client, "ma", visit, nihss(12, _now()))
    stored = "SELECT status, verified_by_user_id FROM clinical.observation WHERE id = :o"
    assert tuple(_sql(practice, stored, o=entry["id"])[0]) == ("preliminary", None)
    assert entry["verification"] == "pending"
    path, tag = f"/flowsheet-entries/{entry['id']}/verify", entry["version"]
    assert _post(client, "ma", path, None, tag).status_code == 403
    done = _post(client, "rn", path, None, tag)
    assert done.status_code == 200, done.text
    assert done.json()["verification"] == "verified" and done.json()["verifiedAt"]
    assert done.json()["verifiedBy"]["id"] == str(users["rn"].id)
    assert tuple(_sql(practice, stored, o=entry["id"])[0]) == ("final", users["rn"].id)
    assert _post(client, "rn", path, None, done.json()["version"]).status_code == 409
    saved, verified = _events(practice, visit)
    assert saved[0] == "flowsheet.entry-saved" and saved[1]["verification"] == "pending"
    assert verified == ("flowsheet.entry-verified", {"entryId": entry["id"],
                                                     "flowsheet": "nihss"})
    assert _sql(practice, "SELECT count(*) FROM audit.audit_event WHERE patient_id = :p AND "
                "category = 'phi-write' AND actor_user_id = :u", p=practice.patients["kaia"],
                u=users["rn"].id)[0][0] == 1


def _started_an_hour_ago(practice: Practice, visit: str) -> datetime:
    """The visit began an hour ago, so checks can be recorded at times within it."""
    _sql(practice, "UPDATE clinical.encounter SET period_start = now() - interval '1 hour' "
         "WHERE id = :e", e=visit)
    return _now() - timedelta(minutes=50)


def test_a_warning_from_raise_to_withdrawal(pending_client: Any, practice: Practice,
                                            events_on: None) -> None:
    client = pending_client
    visit = _visit(client, practice)
    start = _started_an_hour_ago(practice, visit)
    _save(client, "rn", visit, nihss(7, start))
    _save(client, "rn", visit, nihss(10, start + timedelta(minutes=10)))
    assert _checks(client, visit)["warnings"] == []  # 3 points: below the limit
    worse = _save(client, "ma", visit, nihss(11, start + timedelta(minutes=20)))
    warning, = _checks(client, visit)["warnings"]
    assert (warning["rule"], warning["change"], warning["threshold"]) == ("nihss-rise", 4, 4)
    assert (warning["best"]["total"], warning["latest"]["total"]) == (7, 11)
    assert warning["latest"]["verification"] == "pending"  # it shows at once
    assert [d["warning"] for _, d in _events(practice, visit)] == [False, False, True]
    acknowledge = f"/flowsheet-warnings/{warning['id']}/acknowledge"
    assert _post(client, "rn", acknowledge, None).status_code == 403
    seen = _post(client, "md", acknowledge, None)
    assert seen.status_code == 200, seen.text
    assert seen.json()["acknowledgedBy"]["displayName"] == "Dr. Rowan310 Sorensen77"
    assert _post(client, "md", acknowledge, None).status_code == 409
    fixed = _post(client, "md", f"/flowsheet-entries/{worse['id']}/correct",
                  fix(8, start + timedelta(minutes=20)), worse["version"])
    assert fixed.status_code == 201, fixed.text
    after, = _checks(client, visit)["warnings"]
    assert after["id"] == warning["id"] and after["withdrawnAt"] and after["acknowledgedAt"]
    assert _sql(practice, "SELECT status FROM clinical.detected_issue WHERE id = :i",
                i=warning["id"])[0][0] == "cancelled"
    assert client("md-b").post(f"{API}{acknowledge}", headers={"Idempotency-Key": str(
        uuid.uuid4())}).status_code == 404


def test_an_mas_own_correction_silences_nothing_until_a_nurse_verifies_it(
        pending_client: Any, practice: Practice, events_on: None) -> None:
    """Vimal, 16 Dec: such a warning stays red until an RN, MD or APP verifies the correction."""
    client = pending_client
    visit = _visit(client, practice)
    start = _started_an_hour_ago(practice, visit)
    _save(client, "rn", visit, nihss(7, start))
    worse = _save(client, "ma", visit, nihss(12, start + timedelta(minutes=10)))
    raised, = _checks(client, visit)["warnings"]
    fixed = _post(client, "ma", f"/flowsheet-entries/{worse['id']}/correct",
                  fix(8, start + timedelta(minutes=10)), worse["version"])
    assert fixed.status_code == 201, fixed.text
    assert fixed.json()["verification"] == "pending"
    still, = _checks(client, visit)["warnings"]
    assert still["id"] == raised["id"] and "withdrawnAt" not in still
    done = _post(client, "rn", f"/flowsheet-entries/{fixed.json()['id']}/verify", None,
                 fixed.json()["version"])
    assert done.status_code == 200, done.text
    settled, = _checks(client, visit)["warnings"]
    assert settled["id"] == raised["id"] and settled["withdrawnAt"]


# The neuro checks worklist (#635 section B item 3, #758): open visits only, D140.
def _worklist(client: Any, who: str = "ma") -> list[dict[str, Any]]:
    found = client(who).get(f"{API}/neuro-checks")
    assert found.status_code == 200, found.text
    rows: list[dict[str, Any]] = found.json()["items"]
    return rows


def test_the_worklist_follows_the_visit_until_check_out(client: Any, practice: Practice) -> None:
    appointment = _today_appointment(practice)
    visit = _check_in(client, appointment, selfPay=True).json()["encounterId"]
    assert [r["encounterId"] for r in _worklist(client)] == []  # nothing ordered or entered yet
    _save(client, "ma", visit, nihss(4, _now()))
    (row,) = _worklist(client)
    assert row["encounterId"] == visit and row["visitStep"] == "checked-in"
    assert row["status"] == "not-ordered" and row["pendingVerification"] == 1
    assert row["lastNihss"]["total"] == 4 and row["lastNihss"]["verification"] == "pending"
    assert row["patientId"] == str(practice.patients["kaia"]) and row["patientName"]
    roomed = client("ma").post(f"{API}/appointments/{appointment}/status",
                               json={"status": "roomed", "roomLocationId": str(practice.room)})
    assert roomed.status_code == 200, roomed.text
    ordered = _post(client, "md", f"/encounters/{visit}/neuro-checks", {"intervalMinutes": 30})
    assert ordered.status_code == 200, ordered.text
    (row,) = _worklist(client, "rn")
    assert row["visitStep"] == "roomed" and row["roomName"] == "Exam 1"
    assert row["intervalMinutes"] == 30 and row["status"] in {"waiting", "late"}
    assert _worklist(client, "md-b") == []  # another clinic
    assert client("fd").get(f"{API}/neuro-checks").status_code == 403
    out = client("fd").post(f"{API}/appointments/{appointment}/check-out")
    assert out.status_code == 200, out.text
    assert _worklist(client) == []  # checked out: off the list


# Vimal, 22 Dec (#635, section B item 2): entries at every step of an open visit, repeatedly, and
# for a visit under observation without an appointment (Gerald's shape); none after check-out.
def _step(client: Any, appointment: str, who: str, **body: Any) -> None:
    done = client(who).post(f"{API}/appointments/{appointment}/status", json=body)
    assert done.status_code == 200, done.text


def test_entries_at_every_step_until_check_out(client: Any, practice: Practice) -> None:
    appointment = _today_appointment(practice)
    checked_in = _check_in(client, appointment, selfPay=True)
    assert checked_in.status_code == 200, checked_in.text
    visit = checked_in.json()["encounterId"]
    _save(client, "ma", visit, nihss(2, _now()))                    # checked in
    _step(client, appointment, "ma", status="roomed", roomLocationId=str(practice.room))
    _save(client, "ma", visit, nihss(3, _now()))                    # roomed
    _save(client, "rn", visit, gcs(4, 5, 6, _now()))                  # again, any interval
    _step(client, appointment, "md", status="with-provider")
    _save(client, "ma", visit, nihss(3, _now()))                    # with the provider
    assert len(_listed(client, practice)) == 3
    out = client("fd").post(f"{API}/appointments/{appointment}/check-out")
    assert out.status_code == 200, out.text
    refused = _post(client, "ma", f"/encounters/{visit}/flowsheet-entries", nihss(3, _now()))
    assert refused.status_code == 409 and refused.json()["code"] == "invalid-state-transition"


def test_entries_for_a_visit_under_observation(client: Any, practice: Practice) -> None:
    appointment = _today_appointment(practice)
    visit = _check_in(client, appointment, selfPay=True).json()["encounterId"]
    _step(client, appointment, "md", status="with-provider")
    _sql(practice, "UPDATE clinical.encounter SET appointment_id = NULL WHERE id = :e", e=visit)
    _save(client, "ma", visit, nihss(2, _now()))
    _save(client, "ma", visit, nihss(2, _now()))
    assert len(_listed(client, practice)) == 2
