"""Facility scope of every encounter operation (the visit, vitals, diagnoses, notes, closing),
against the live database (SECURITY_MODEL §5.1, D37): clinicians assigned to facility A1 only
never see, change or act on a visit at facility A2 of the same clinic, or anything of it, nor
anything of clinic B. The same patient has a visit at each facility, each made through the API by
that facility's own staff. One table, every operation the module serves (scheduling's
facility_scope.py runs it). Synthetic data only."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import pytest
from fastapi.routing import APIRoute

from app.core import download_tokens as core_tokens
from app.core.deps import CurrentUser
from app.core.permissions import is_known_permission
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.encounters.portal_api import router as portal_router
from app.modules.files.tests.fakes import download_tokens
from app.modules.scheduling.tests.conftest import Practice, make_client
from app.modules.scheduling.tests.facility_scope import (
    API,
    Row,
    appointment_today,
    failures,
    report,
    served_operations,
    staff,
    sweep,
)
from app.modules.scheduling.tests.test_check_in_live import _check_in

from .test_doctor_visit_live import MERGE, _seeded_template, _signed_note
from .test_flowsheets_api import fix, nihss
from .test_flowsheets_live import _now
from .test_notes_live import _icd, _terminology
from .test_rooming_live import VITALS

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]


def _visit(client: Any, practice: Practice, *, at_a2: bool, front_desk: str, nurse: str,
           doctor: str, code: str) -> dict[str, Any]:
    """A checked-in visit for Kaia with vitals, a diagnosis, a signed note, a draft note and a
    follow-up request, each written by that facility's own staff."""
    p = practice
    appointment = appointment_today(
        p, "kaia", facility=p.other_facility if at_a2 else p.facility,
        provider=p.other_provider if at_a2 else p.provider, hour=14 if at_a2 else 11,
        room=None if at_a2 else p.room)
    done = _check_in(client, appointment, user=front_desk, selfPay=True)
    assert done.status_code == 200, done.text
    encounter: str = done.json()["encounterId"]
    path = f"{API}/encounters/{encounter}"
    vitals = client(nurse).post(f"{path}/vitals", json=VITALS)
    assert vitals.status_code == 201, vitals.text
    diagnosis = client(doctor).post(f"{path}/diagnoses", json=_icd(code))
    assert diagnosis.status_code == 201, diagnosis.text
    signed = _signed_note(client, p, encounter, user=doctor)
    draft = client(doctor).post(f"{path}/notes", json={"templateId": _seeded_template(p)})
    assert draft.status_code == 201, draft.text
    tag = client(doctor).get(path).headers["ETag"]
    follow_up = client(doctor).put(f"{path}/follow-up", headers={"If-Match": tag},
                                   json={"interval": {"value": 2, "unit": "week"}})
    assert follow_up.status_code == 200, follow_up.text
    key = {"Idempotency-Key": str(uuid.uuid4())}
    scored = client(nurse).post(f"{path}/flowsheet-entries", json=nihss(7, _now()), headers=key)
    assert scored.status_code == 201, scored.text
    workspace = client(doctor).get(path)
    return {"encounter": encounter, "entry": scored.json()["id"], "etag": workspace.headers["ETag"],
            "vitals": [v["id"] for v in vitals.json()["vitals"]],
            "diagnosis": diagnosis.json()["id"], "signed": signed["id"],
            "signed_etag": signed["etag"], "draft": draft.json()["id"],
            "draft_etag": draft.headers["ETag"]}


def _calls(user: str, nurse: str, desk: str, v: dict[str, Any], template: str, patient: UUID,
           mine: dict[str, Any] | None = None) -> list[Row]:
    """Every by-ID operation on visit ``v`` of ``patient``, each expected to be 404 for
    ``user`` (``nurse`` and ``desk`` for the operations only their roles hold)."""
    enc = f"{API}/encounters/{v['encounter']}"
    draft, signed = f"{API}/notes/{v['draft']}", f"{API}/notes/{v['signed']}"
    rows = [
        Row("getEncounter", user, "GET", enc, 404),
        Row("updateEncounter", user, "PATCH", enc, 404, json={"reasons": [{"text": "x"}]},
            headers={"If-Match": v["etag"], **MERGE}),
        Row("recordVitals", nurse, "POST", f"{enc}/vitals", 404, json=VITALS),
        Row("markVitalEnteredInError", user, "POST",
            f"{API}/patients/{patient}/vitals/{v['vitals'][0]}/entered-in-error", 404,
            json={"reason": "Wrong chart."}),
        Row("addEncounterDiagnosis", user, "POST", f"{enc}/diagnoses", 404,
            json=_icd("J06.9")),
        Row("removeEncounterDiagnosis", user, "POST",
            f"{enc}/diagnoses/{v['diagnosis']}/remove", 404, json={"reason": "Not mine."}),
        Row("markDiagnosisEnteredInError", user, "POST",
            f"{enc}/diagnoses/{v['diagnosis']}/entered-in-error", 404,
            json={"reason": "Wrong chart."}),
        Row("createNote", user, "POST", f"{enc}/notes", 404, json={"templateId": template}),
        Row("listEncounterNotes", user, "GET", f"{enc}/notes", 404),
        Row("getNote", user, "GET", draft, 404),
        Row("getNote", user, "GET", signed, 404),
        Row("updateNoteDraft", user, "PATCH", draft, 404, json={"title": "x"},
            headers={"If-Match": v["draft_etag"], **MERGE}),
        Row("signNote", user, "POST", f"{draft}/sign", 404,
            headers={"If-Match": v["draft_etag"]}),
        Row("addNoteAddendum", user, "POST", f"{signed}/addenda", 404, json={"text": "x"},
            headers={"If-Match": v["signed_etag"]}),
        Row("cosignNote", user, "POST", f"{signed}/cosign", 404, json={"decision": "cosign"},
            headers={"If-Match": v["signed_etag"]}),
        Row("markNoteEnteredInError", user, "POST", f"{draft}/entered-in-error", 404,
            json={"reason": "Wrong chart."}),
        Row("markNoteEnteredInError", user, "POST", f"{signed}/entered-in-error", 404,
            json={"reason": "Wrong chart."}),
        Row("listNoteVersions", user, "GET", f"{signed}/versions", 404),
        Row("closeEncounter", user, "POST", f"{enc}/close", 404),
        Row("markEncounterEnteredInError", user, "POST", f"{enc}/entered-in-error", 404,
            json={"reason": "Wrong patient."}),
        Row("setFollowUpRequest", user, "PUT", f"{enc}/follow-up", 404,
            json={"interval": {"value": 1, "unit": "month"}}, headers={"If-Match": v["etag"]}),
        Row("withdrawFollowUpRequest", user, "POST", f"{enc}/follow-up/withdraw", 404,
            json={"reason": "x"}, headers={"If-Match": v["etag"]}),
        Row("declineFollowUpRequest", desk, "POST", f"{enc}/follow-up/decline", 404,
            json={"reason": "x"},
            headers={"If-Match": v["etag"], "Idempotency-Key": str(uuid.uuid4())}),
        Row("createAfterVisitSummary", user, "POST", f"{enc}/after-visit-summary", 404,
            headers={"Idempotency-Key": str(uuid.uuid4())}),
        Row("getAfterVisitSummaryDownloadUrl", desk, "GET",
            f"{enc}/after-visit-summary/download-url", 404),
        # The visit workspace (#635 W17).
        Row("getVisitWorkspace", user, "GET", f"{enc}/workspace", 404),
        Row("startConsultation", user, "POST", f"{enc}/start-consultation", 404, json={},
            headers={"Idempotency-Key": str(uuid.uuid4())}),
        Row("wrapUpEncounter", user, "POST", f"{enc}/wrap-up", 404),
        Row("signAndFinishEncounter", user, "POST", f"{enc}/sign-and-finish", 404,
            json={"noteId": v["draft"]},
            headers={"If-Match": v["draft_etag"], "Idempotency-Key": str(uuid.uuid4())}),
    ]
    # The stroke flowsheet (#635 W8). A warning is scoped by its visit, like the entries.
    entry = f"{API}/flowsheet-entries/{v['entry']}"
    key = {"Idempotency-Key": str(uuid.uuid4())}
    match = {"If-Match": '"1"', **key}
    rows += [
        Row("recordFlowsheetEntry", nurse, "POST", f"{enc}/flowsheet-entries", 404,
            json=nihss(3, _now()), headers=key),
        Row("correctFlowsheetEntry", user, "POST", f"{entry}/correct", 404,
            json=fix(3, _now()), headers=match),
        Row("markFlowsheetEntryEnteredInError", user, "POST", f"{entry}/entered-in-error", 404,
            json={"reason": "Not mine."}, headers=match),
        Row("getNeuroChecks", user, "GET", f"{enc}/neuro-checks", 404),
        Row("setNeuroChecks", user, "POST", f"{enc}/neuro-checks", 404, json={}, headers=key),
        Row("stopNeuroChecks", user, "POST", f"{enc}/neuro-checks/stop", 404,
            json={"reason": "Not mine."}, headers=key),
    ]
    if is_known_permission("flowsheets:verify"):  # mounted once core has it (W8)
        rows.append(Row("verifyFlowsheetEntry", user, "POST", f"{entry}/verify", 404,
                        headers=match))
    if is_known_permission("flowsheet-warnings:acknowledge"):
        rows.append(Row("acknowledgeFlowsheetWarning", user, "POST",
                        f"{API}/flowsheet-warnings/{uuid.uuid4()}/acknowledge", 404, headers=key))
    if is_known_permission("follow-ups:book"):  # mounted once core has it (D136)
        rows.append(Row("bookFollowUp", user, "POST", f"{enc}/follow-up/book", 404,
                        json={"startAt": "2027-01-15T18:00:00Z"},
                        headers={"Idempotency-Key": str(uuid.uuid4())}))
        rows.append(Row("listFollowUpSlots", user, "GET", f"{enc}/follow-up/slots", 404,
                        params={"intervalValue": 2, "intervalUnit": "week"}))
    if mine is not None:  # the other visit's diagnosis through the user's own encounter
        rows.append(Row("removeEncounterDiagnosis", user, "POST",
                        f"{API}/encounters/{mine['encounter']}/diagnoses/{v['diagnosis']}"
                        "/remove", 404, json={"reason": "Not mine."},
                        note="own encounter, the other visit's diagnosis"))
    return rows


def _rows(client: Any, practice: Practice, users: dict[str, CurrentUser]) -> list[Row]:
    p = practice
    _terminology(p)
    template = _seeded_template(p)
    staff(p, users, "fd-a2", "fd", facility=p.other_facility)
    staff(p, users, "ma-a2", "ma", facility=p.other_facility)
    staff(p, users, "md-a2", "md", facility=p.other_facility,
          practitioner=("Achterberg29", "Linnea415"))
    mine = _visit(client, p, at_a2=False, front_desk="fd", nurse="ma", doctor="md", code="I10")
    theirs = _visit(client, p, at_a2=True, front_desk="fd-a2", nurse="ma-a2", doctor="md-a2",
                    code="E11.9")
    hidden = (theirs["encounter"], *theirs["vitals"], theirs["diagnosis"], theirs["signed"],
              theirs["entry"], theirs["draft"], str(p.other_facility))
    kaia = p.patients["kaia"]
    return [
        # --- lists: the patient's visits and vitals keep to A1
        Row("listPatientEncounters", "md", "GET", f"{API}/patients/{kaia}/encounters", 200,
            hidden=hidden, shown=(mine["encounter"],)),
        Row("listPatientEncounters", "md", "GET", f"{API}/patients/{kaia}/encounters", 200,
            params={"status": "in-progress"}, hidden=hidden, shown=(mine["encounter"],)),
        Row("listPatientVitals", "ma", "GET", f"{API}/patients/{kaia}/vitals", 200,
            hidden=hidden, shown=tuple(mine["vitals"])),
        Row("listPatientVitals", "ma", "GET", f"{API}/patients/{kaia}/vitals", 200,
            params={"includeEnteredInError": "true"}, hidden=hidden,
            shown=tuple(mine["vitals"])),
        Row("listFlowsheetEntries", "md", "GET", f"{API}/patients/{kaia}/flowsheet-entries", 200,
            params={"flowsheet": "nihss", "includeEnteredInError": "true"}, hidden=hidden,
            shown=(mine["entry"],)),
        Row("listPatientNotes", "md", "GET", f"{API}/patients/{kaia}/notes", 200,
            hidden=hidden, shown=(mine["signed"], mine["draft"])),
        # The neuro checks worklist (#758): A1's open visits only; A2 by name is 404.
        Row("listNeuroCheckWorklist", "rn", "GET", f"{API}/neuro-checks", 200, hidden=hidden),
        Row("listNeuroCheckWorklist", "rn", "GET", f"{API}/neuro-checks", 404,
            params={"facilityId": str(p.other_facility)}),
        Row("listPatientNotes", "md", "GET", f"{API}/patients/{kaia}/notes", 200,
            params={"encounterId": theirs["encounter"]}, hidden=hidden),
        # --- A1's own workspace shows nothing of the A2 visit
        Row("getEncounter", "md", "GET", f"{API}/encounters/{mine['encounter']}", 200,
            hidden=hidden, shown=(mine["diagnosis"], mine["signed"], *mine["vitals"])),
        Row("listEncounterNotes", "md", "GET", f"{API}/encounters/{mine['encounter']}/notes",
            200, hidden=hidden, shown=(mine["signed"], mine["draft"])),
        # --- the visit page's overview (#635 Stage 2): the A1 visit, nothing of the A2 one
        # Its care gaps read the whole chart once the patient may be opened (D138), so a gap
        # may cite the A2 visit's diagnosis.
        Row("getPatientOverview", "md", "GET", f"{API}/patients/{kaia}/overview", 200,
            hidden=tuple(h for h in hidden if h != theirs["diagnosis"]),
            shown=(mine["encounter"],)),
        # --- every by-ID operation on the A2 visit: 404, nothing changes
        *_calls("md", "ma", "fd", theirs, template, kaia, mine),
        # --- clinic B: clinic A's visit and patient are 404 (RLS)
        Row("listPatientEncounters", "md-b", "GET", f"{API}/patients/{kaia}/encounters", 404),
        Row("listPatientVitals", "md-b", "GET", f"{API}/patients/{kaia}/vitals", 404),
        Row("listPatientNotes", "md-b", "GET", f"{API}/patients/{kaia}/notes", 404),
        Row("listFlowsheetEntries", "md-b", "GET", f"{API}/patients/{kaia}/flowsheet-entries",
            404, params={"flowsheet": "nihss"}),
        Row("getPatientOverview", "md-b", "GET", f"{API}/patients/{kaia}/overview", 404),
        # Favorites are the user's own settings, no patient or facility: clinic B's doctor
        # reads only their own (empty) list, and can't pick clinic A's template (422).
        Row("getMyFavorites", "md-b", "GET", f"{API}/me/favorites", 200,
            hidden=(template,), note="personal settings: no facility scope"),
        Row("replaceMyFavorites", "md-b", "PUT", f"{API}/me/favorites", 422,
            json={"favorites": [{"kind": "note-template", "targetId": template}]},
            headers={"If-Match": '"stale"'}, note="clinic A's template isn't clinic B's to pick"),
        # Co-signature rules are clinic-wide settings, no facility: an unknown or another
        # clinic's rule is 404, and clinicians can't read or write them.
        Row("listCosignRules", "md", "GET", f"{API}/cosign-rules", 403,
            note="clinic-wide setting: ADM and CO only"),
        Row("getCosignRule", "adm", "GET", f"{API}/cosign-rules/{uuid.uuid4()}", 404),
        Row("createCosignRule", "md-b", "POST", f"{API}/cosign-rules", 403,
            json={"superviseeProviderId": str(p.other_provider),
                  "supervisingProviderId": str(p.provider), "effectiveFrom": "2026-11-05"},
            writes=True),
        Row("updateCosignRule", "adm", "PATCH", f"{API}/cosign-rules/{uuid.uuid4()}", 404,
            json={"appliesToOrders": True},
            headers={"If-Match": '"x"', "Content-Type": "application/merge-patch+json"}),
        *_calls("md-b", "md-b", "fd-b", mine, template, kaia),
    ]


@pytest.fixture
def swept(users: dict[str, CurrentUser]) -> Iterator[Any]:
    """The live client with the files module's test download tokens (no token secret here),
    so the summary's download link reaches its chart check."""
    tokens = download_tokens()
    yield from make_client(users, pending=False,
                           overrides={core_tokens.download_tokens: lambda: tokens})


def test_every_encounter_operation_keeps_to_the_users_facilities(
        swept: Any, practice: Practice, users: dict[str, CurrentUser]) -> None:
    client = swept
    outcomes = sweep(client, practice, _rows(client, practice, users))
    assert not failures(outcomes), report(failures(outcomes))
    # The portal's visit summaries (portal_api.py) belong to the patient session, not to a staff
    # user's facilities (D84): their own-record 404s are in test_portal_visit_summaries_live.py.
    portal = {r.operation_id for r in portal_router.routes
              if isinstance(r, APIRoute) and r.operation_id}
    assert {o.row.operation for o in outcomes} == served_operations("encounters") - portal, \
        "the table must cover every staff operation encounters serves"
