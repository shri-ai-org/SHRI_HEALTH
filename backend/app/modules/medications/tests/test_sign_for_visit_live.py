"""Sign & finish's prescription part (#635 Stage 2, ``signAndFinishEncounter`` #706) against a
live database: ``sign_and_send_for_visit`` signs every listed draft of the visit in the caller's
one transaction, and any refusal names its item and keeps nothing. Synthetic data only."""

# ruff: noqa: F811 (the live fixtures are parameters here)
from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest

from app.core.deps import CurrentUser
from app.core.errors import AppError, Forbidden, PreconditionFailed, ValidationFailed
from app.db import fhir_store as fs
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.eligibility.tests.test_eligibility_live import _in_clinic
from app.modules.scheduling.tests.conftest import (  # noqa: F401 (fixtures)
    Practice,
    client,
    practice,
    users,
)
from app.modules.scheduling.tests.test_check_in_live import _sql

from ..partner import CorePartner
from ..repository import SqlMedicationRepository
from ..service import VisitItem, sign_and_send_for_visit
from .test_medications_live import STORE, Rx, _allergy, _draft
from .test_medications_live import _transit as _transit  # noqa: F401 (autouse fixture)
from .test_medications_live import rx as rx  # noqa: F401 (fixture)

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]


def _run(practice: Practice, rx: Rx, items: list[VisitItem], *, user: CurrentUser | None = None,
         encounter: str | None = None) -> Any:
    who = user or rx.md
    return _in_clinic(practice, lambda s: sign_and_send_for_visit(
        s, SqlMedicationRepository(), CorePartner(), who, UUID(encounter or rx.encounter),
        practice.patients["kaia"], items), user=who)


def _refused(practice: Practice, rx: Rx, items: list[VisitItem], **kw: Any) -> AppError:
    with pytest.raises(AppError) as caught:
        _run(practice, rx, items, **kw)
    return caught.value


def _status(practice: Practice, rx_id: str) -> str:
    found: str = _sql(practice, "SELECT status FROM clinical.medication_request WHERE id = :r",
                      r=rx_id)[0][0]
    return found


def _checked(client: Any, practice: Practice, rx: Rx, **extra: Any) -> str:
    """A draft with its safety check on the current version, ready to sign."""
    draft: str = _draft(client, practice, rx, **extra).json()["id"]
    assert client("md").post(f"/api/v1/prescriptions/{draft}/safety-check").status_code == 200
    return draft


def _two(client: Any, practice: Practice, rx: Rx) -> list[str]:
    return [_checked(client, practice, rx) for _ in range(2)]


def test_every_listed_draft_is_signed_and_sent_together(
        client: Any, practice: Practice, rx: Rx) -> None:
    first, second = _two(client, practice, rx)
    signed = _run(practice, rx, [VisitItem(UUID(first), '"1"'), VisitItem(UUID(second), '"1"')])
    assert [str(r.id) for r in signed] == [first, second]
    assert {_status(practice, first), _status(practice, second)} == {"active"}
    assert _run(practice, rx, []) == []


def test_a_draft_of_another_visit_is_refused_and_nothing_is_signed(
        client: Any, practice: Practice, rx: Rx) -> None:
    first = _checked(client, practice, rx)
    other_visit = _in_clinic(practice, lambda s: STORE.create_encounter(s, fs.EncounterIn(
        patient_id=practice.patients["kaia"], facility_id=practice.facility,
        status="in-progress")), user=rx.md)
    other = _checked(client, practice, rx, encounterId=str(other_visit.id))
    refused = _refused(practice, rx, [VisitItem(UUID(first), '"1"'),
                                      VisitItem(UUID(other), '"1"')])
    assert isinstance(refused, ValidationFailed)
    assert refused.extensions == {"recordId": other, "errors": [
        {"in": "body", "pointer": "/prescriptions/1/id", "code": "invalid-reference"}]}
    assert _status(practice, first) == "draft"  # the caller's transaction rolled back


def test_a_stale_draft_names_itself_with_its_etag(
        client: Any, practice: Practice, rx: Rx) -> None:
    first, second = _two(client, practice, rx)
    refused = _refused(practice, rx, [VisitItem(UUID(first), '"1"'),
                                      VisitItem(UUID(second), '"7"')])
    assert isinstance(refused, PreconditionFailed)
    assert refused.extensions == {"recordId": second} and refused.headers == {"ETag": '"1"'}
    assert {_status(practice, first), _status(practice, second)} == {"draft"}


def test_an_unoverridden_alert_points_under_its_item(
        client: Any, practice: Practice, rx: Rx) -> None:
    _allergy(practice, rx)
    draft = _draft(client, practice, rx).json()["id"]
    assert client("md").post(f"/api/v1/prescriptions/{draft}/safety-check").status_code == 200
    refused = _refused(practice, rx, [VisitItem(UUID(draft), '"1"')])
    assert isinstance(refused, ValidationFailed) and refused.extensions["recordId"] == draft
    assert refused.extensions["errors"] == [
        {"in": "body", "pointer": "/prescriptions/0/alerts/0", "code": "override-required"}]


def test_repeated_items_and_non_prescribers_are_refused(
        client: Any, practice: Practice, rx: Rx, users: dict[str, CurrentUser]) -> None:
    draft = _draft(client, practice, rx).json()["id"]
    twice = _refused(practice, rx, [VisitItem(UUID(draft), '"1"'), VisitItem(UUID(draft), '"1"')])
    assert isinstance(twice, ValidationFailed) and twice.extensions["errors"] == [
        {"in": "body", "pointer": "/prescriptions/1/id", "code": "conflicting-fields"}]
    denied = _refused(practice, rx, [VisitItem(UUID(draft), '"1"')], user=users["rn"])
    assert isinstance(denied, Forbidden) and denied.code == "permission-denied"  # D110
    assert _status(practice, draft) == "draft"
