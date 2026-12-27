"""Nurse communications against a live database (D135; #635 W3): the real app as shri_app,
scheduling's practice and users. Ordering signs the order and puts one inbox item in the
assignee's queue, in one transaction; only the assignee completes it, only the ordering
clinician cancels it or marks it entered-in-error. Synthetic data only."""

# ruff: noqa: F811 (the live fixtures are parameters here)
from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.core.deps import CurrentUser
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.scheduling.tests.conftest import (  # noqa: F401 (fixtures)
    Practice,
    client,
    practice,
    users,
)
from app.modules.scheduling.tests.test_check_in_live import _sql

from .test_orders_live import _key, _visit

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]

API = "/api/v1"
INSTRUCTION = "Recheck blood pressure in 15 minutes and report if above 160/100."


class Queue:
    """RN, MA and FD roles in clinic A; the rn and ma users hold theirs at facility A1."""

    def __init__(self, practice: Practice, users: dict[str, CurrentUser]) -> None:
        self.roles: dict[str, str] = {}
        for code, name in (("RN", "Nurse"), ("MA", "Medical assistant"),
                           ("FD", "Front desk")):
            self.roles[code] = str(uuid.uuid4())
            _sql(practice, "INSERT INTO admin.role (id, tenant_id, code, name) "
                 "VALUES (:i, :t, :c, :n)", i=self.roles[code], t=practice.clinic, c=code, n=name)
        for user, code in (("rn", "RN"), ("ma", "MA"), ("fd", "FD")):
            _sql(practice, "INSERT INTO admin.user_role (id, tenant_id, user_id, role_id, "
                 "facility_id) VALUES (:i, :t, :u, :r, :f)", i=str(uuid.uuid4()),
                 t=practice.clinic, u=users[user].id, r=self.roles[code], f=practice.facility)
        self.visit = _visit(practice, users["md"])


@pytest.fixture
def queue(practice: Practice, users: dict[str, CurrentUser]) -> Queue:
    return Queue(practice, users)


def _order(client: Any, practice: Practice, queue: Queue, *, user: str = "md",
           assignee: dict[str, str] | None = None, patient: str = "kaia",
           visit: str | None = None, key: dict[str, str] | None = None, **extra: Any) -> Any:
    body = {"patientId": str(practice.patients[patient]),
            "encounterId": visit or queue.visit, "instruction": INSTRUCTION,
            "assignee": assignee or {"type": "role", "id": queue.roles["RN"]}, **extra}
    return client(user).post(f"{API}/nurse-communications", json=body,
                             headers=_key() if key is None else key)


def _act(client: Any, comm_id: str, action: str, body: dict[str, Any], *, user: str,
         etag: str | None) -> Any:
    headers = {**_key(), **({"If-Match": etag} if etag else {})}
    return client(user).post(f"{API}/nurse-communications/{comm_id}/{action}", json=body,
                             headers=headers)


def _item(practice: Practice, comm_id: str) -> Any:
    return _sql(practice, "SELECT status, priority, body, assigned_role_id, assigned_user_id, "
                "facility_id, completed_by_user_id FROM admin.work_item "
                "WHERE service_request_id = :o", o=comm_id)[0]


def test_order_signs_it_and_queues_one_inbox_item(
    client: Any, practice: Practice, users: dict[str, CurrentUser], queue: Queue,
) -> None:
    made = _order(client, practice, queue, priority="stat")
    assert made.status_code == 201, made.text
    comm = made.json()
    assert made.headers["Location"] == f"{API}/nurse-communications/{comm['id']}"
    assert comm["status"] == "active" and comm["priority"] == "stat"
    assert comm["instruction"] == INSTRUCTION
    assert comm["assignee"] == {"type": "role", "id": queue.roles["RN"], "code": "RN"}
    assert comm["orderedBy"]["id"] == str(users["md"].id)
    signed = _sql(practice, "SELECT status, category_code, ext_signed_at FROM "
                  "clinical.service_request sr JOIN clinical.service_request_category c "
                  "ON c.service_request_id = sr.id WHERE sr.id = :o", o=comm["id"])[0]
    assert (signed.status, signed.category_code) == ("active", "9632001")
    assert signed.ext_signed_at is not None
    assert _sql(practice, "SELECT count(*) AS n FROM clinical.provenance "
                "WHERE target_resource_type = 'ServiceRequest' AND target_id = :o",
                o=comm["id"])[0].n == 1
    item = _item(practice, comm["id"])
    assert (item.status, item.priority, item.body) == ("open", 1, INSTRUCTION)
    assert str(item.assigned_role_id) == queue.roles["RN"] and item.assigned_user_id is None
    assert item.facility_id == practice.facility and comm["inboxItemId"]
    # Readable by the nurse queue, with the same ETag; listed on the patient.
    read = client("rn").get(f"{API}/nurse-communications/{comm['id']}")
    assert read.status_code == 200 and read.headers["ETag"] == made.headers["ETag"]
    listed = client("ma").get(f"{API}/patients/{practice.patients['kaia']}/nurse-communications")
    assert listed.status_code == 200, listed.text
    assert [c["id"] for c in listed.json()["items"]] == [comm["id"]]
    done = client("ma").get(f"{API}/patients/{practice.patients['kaia']}/nurse-communications",
                            params={"status": "completed"})
    assert done.status_code == 200 and done.json()["items"] == []


def test_order_refusals(
    client: Any, practice: Practice, users: dict[str, CurrentUser], queue: Queue,
) -> None:
    def code(response: Any) -> tuple[int, str]:
        return response.status_code, response.json().get("code", "")

    # Permissions: only MD and APP order (D135).
    assert _order(client, practice, queue, user="rn").status_code == 403
    assert _order(client, practice, queue, user="fd").status_code == 403
    # Another clinic sees neither the patient nor the visit.
    assert _order(client, practice, queue, user="md-b").status_code == 404
    assert _order(client, practice, queue, visit=str(uuid.uuid4())).status_code == 404
    assert code(_order(client, practice, queue, key={}))[0] == 400
    # Validation: too short, an unknown field.
    assert _order(client, practice, queue, instruction="ok").status_code == 422
    assert _order(client, practice, queue, colour="red").status_code == 422
    # The assignee: an RN or MA role, or a user who may complete it at the visit's facility.
    front = _order(client, practice, queue, assignee={"type": "role", "id": queue.roles["FD"]})
    assert code(front) == (422, "business-rule-violation")
    assert front.json()["errors"][0]["pointer"] == "/assignee/id"
    desk = _order(client, practice, queue, assignee={"type": "user", "id": str(users["fd"].id)})
    assert code(desk) == (422, "business-rule-violation")
    away = _order(client, practice, queue, assignee={"type": "user",
                                                    "id": str(users["md-b"].id)})
    assert away.status_code == 404
    # The assignee's form (#848): a user by id only; a role by its id or its code, one of them.
    for bad in ({"type": "user", "id": str(users["rn"].id), "code": "RN"},
                {"type": "user", "code": "RN"},
                {"type": "role", "id": queue.roles["RN"], "code": "RN"},
                {"type": "role"},
                {"type": "role", "code": "FD"}):
        assert code(_order(client, practice, queue, assignee=bad)) == (422, "validation-failed")
    # A restricted chart: break-glass first (D37).
    sealed = _order(client, practice, queue, patient="restricted",
                    visit=_visit(practice, users["md"], "restricted"))
    assert code(sealed) == (403, "break-glass-required")
    # A closed visit (cancelled: a finished one needs its period).
    _sql(practice, "UPDATE clinical.encounter SET status = 'cancelled' WHERE id = :e",
         e=queue.visit)
    assert code(_order(client, practice, queue)) == (409, "invalid-state-transition")
    assert _sql(practice, "SELECT id FROM admin.work_item WHERE tenant_id = :t "
                "AND item_type = 'nurse-communication'", t=practice.clinic) == []


def test_a_role_named_by_its_code_queues_it_for_that_role(
    client: Any, practice: Practice, users: dict[str, CurrentUser], queue: Queue,
) -> None:
    """#848: a screen names the RN or MA role by code; the clinic's row of that code is used,
    and the response carries the code."""
    made = _order(client, practice, queue, assignee={"type": "role", "code": "MA"})
    assert made.status_code == 201, made.text
    comm = made.json()
    assert comm["assignee"] == {"type": "role", "id": queue.roles["MA"], "code": "MA"}
    assert str(_item(practice, comm["id"]).assigned_role_id) == queue.roles["MA"]
    by_user = _order(client, practice, queue, assignee={"type": "user",
                                                       "id": str(users["rn"].id)})
    assert by_user.status_code == 201, by_user.text
    assert by_user.json()["assignee"] == {"type": "user", "id": str(users["rn"].id)}
    # The MA completes it; the nurse, holding another role, can't.
    etag = made.headers["ETag"]
    assert _act(client, comm["id"], "complete", {}, user="rn", etag=etag).status_code == 403
    done = _act(client, comm["id"], "complete", {}, user="ma", etag=etag)
    assert done.status_code == 200, done.text


def test_only_its_assignee_completes_it(
    client: Any, practice: Practice, users: dict[str, CurrentUser], queue: Queue,
) -> None:
    made = _order(client, practice, queue)
    comm, etag = made.json(), made.headers["ETag"]
    note = {"note": "Rechecked: 142/88."}
    # MA isn't in the RN role; FD can't complete at all; md-b doesn't see it.
    assert _act(client, comm["id"], "complete", note, user="ma", etag=etag).status_code == 403
    assert _act(client, comm["id"], "complete", note, user="fd", etag=etag).status_code == 403
    assert _act(client, comm["id"], "complete", note, user="md-b",
                etag=etag).status_code == 404
    assert _act(client, comm["id"], "complete", note, user="rn", etag=None).status_code == 428
    assert _act(client, comm["id"], "complete", note, user="rn",
                etag='"99"').status_code == 412
    assert _act(client, comm["id"], "complete", {"note": "x" * 501}, user="rn",
                etag=etag).status_code == 422
    done = _act(client, comm["id"], "complete", note, user="rn", etag=etag)
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["status"] == "completed" and body["completionNote"] == note["note"]
    assert body["completedBy"]["id"] == str(users["rn"].id) and body["completedAt"]
    item = _item(practice, comm["id"])
    assert item.status == "completed" and item.completed_by_user_id == users["rn"].id
    again = _act(client, comm["id"], "complete", note, user="rn", etag=done.headers["ETag"])
    assert again.status_code == 409 and again.json()["code"] == "invalid-state-transition"


def test_a_user_assignee_completes_it_alone(
    client: Any, practice: Practice, users: dict[str, CurrentUser], queue: Queue,
) -> None:
    made = _order(client, practice, queue, assignee={"type": "user", "id": str(users["ma"].id)})
    assert made.status_code == 201, made.text
    comm, etag = made.json(), made.headers["ETag"]
    assert _act(client, comm["id"], "complete", {}, user="rn", etag=etag).status_code == 403
    done = _act(client, comm["id"], "complete", {}, user="ma", etag=etag)
    assert done.status_code == 200 and "completionNote" not in done.json()


def test_only_the_ordering_clinician_cancels_or_marks_it_in_error(
    client: Any, practice: Practice, users: dict[str, CurrentUser], queue: Queue,
) -> None:
    made = _order(client, practice, queue)
    comm, etag = made.json(), made.headers["ETag"]
    why = {"reason": "Ordered on the wrong visit."}
    # RN lacks orders:cancel; RN holds orders:entered-in-error but didn't order it.
    assert _act(client, comm["id"], "cancel", why, user="rn", etag=etag).status_code == 403
    assert _act(client, comm["id"], "entered-in-error", why, user="rn",
                etag=etag).status_code == 403
    assert _act(client, comm["id"], "cancel", {"reason": "no"}, user="md",
                etag=etag).status_code == 422
    assert _act(client, comm["id"], "cancel", why, user="md", etag=None).status_code == 428
    cancelled = _act(client, comm["id"], "cancel", why, user="md", etag=etag)
    assert cancelled.status_code == 200, cancelled.text
    body = cancelled.json()
    assert body["status"] == "revoked" and body["cancelReason"] == why["reason"]
    assert body["cancelledBy"]["id"] == str(users["md"].id)
    assert _item(practice, comm["id"]).status == "cancelled"
    # A second one, marked entered-in-error, then refused a second time.
    other = _order(client, practice, queue)
    wrong = _act(client, other.json()["id"], "entered-in-error", why, user="md",
                 etag=other.headers["ETag"])
    assert wrong.status_code == 200 and wrong.json()["status"] == "entered-in-error"
    assert _item(practice, other.json()["id"]).status == "cancelled"
    twice = _act(client, other.json()["id"], "entered-in-error", why, user="md",
                 etag=wrong.headers["ETag"])
    assert twice.status_code == 409
    # Entered-in-error ones are still listed, with their status (no DELETE, D14).
    listed = client("md").get(f"{API}/patients/{practice.patients['kaia']}/nurse-communications")
    assert {c["status"] for c in listed.json()["items"]} == {"revoked", "entered-in-error"}
