"""Sign & finish's order part (#635 Stage 2, ``signAndFinishEncounter`` #706) against a live
database: ``sign_and_send_for_visit`` signs every listed draft order of the visit in the caller's
one transaction, and any refusal names its item and keeps nothing. Synthetic data only."""

# ruff: noqa: F811 (the live fixtures are parameters here)
from __future__ import annotations

from typing import Any
from uuid import UUID

import pytest

from app.core.deps import CurrentUser
from app.core.errors import AppError, Forbidden, PreconditionFailed, ValidationFailed
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.eligibility.tests.test_eligibility_live import _in_clinic
from app.modules.scheduling.tests.conftest import (  # noqa: F401 (fixtures)
    Practice,
    client,
    practice,
    users,
)
from app.modules.scheduling.tests.test_check_in_live import _sql

from ..order_repository import SqlOrderRepository
from ..order_service import VisitItem, sign_and_send_for_visit
from ..partner import CorePartner
from .test_orders_live import Lab, _create, _visit
from .test_orders_live import _transit as _transit  # noqa: F401 (autouse fixture)
from .test_orders_live import lab as lab  # noqa: F401 (fixture)

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]


def _run(practice: Practice, lab: Lab, items: list[VisitItem], *,
         user: CurrentUser | None = None) -> Any:
    who = user or lab.md
    return _in_clinic(practice, lambda s: sign_and_send_for_visit(
        s, SqlOrderRepository(), CorePartner(), who, UUID(lab.encounter),
        practice.patients["kaia"], items), user=who)


def _refused(practice: Practice, lab: Lab, items: list[VisitItem], **kw: Any) -> AppError:
    with pytest.raises(AppError) as caught:
        _run(practice, lab, items, **kw)
    return caught.value


def _status(practice: Practice, order_id: str) -> str:
    found: str = _sql(practice, "SELECT status FROM clinical.service_request WHERE id = :o",
                      o=order_id)[0][0]
    return found


def test_every_listed_order_is_signed_and_sent_together(
        client: Any, practice: Practice, lab: Lab) -> None:
    first = _create(client, practice, lab).json()["id"]
    second = _create(client, practice, lab, testId=lab.chest).json()["id"]
    signed = _run(practice, lab, [VisitItem(UUID(first), '"1"'), VisitItem(UUID(second), '"1"')])
    assert [str(r.id) for r in signed] == [first, second]
    assert {_status(practice, first), _status(practice, second)} == {"active"}
    assert _run(practice, lab, []) == []


def test_an_order_of_another_visit_is_refused_and_nothing_is_signed(
        client: Any, practice: Practice, lab: Lab, users: dict[str, CurrentUser]) -> None:
    first = _create(client, practice, lab).json()["id"]
    other = _create(client, practice, lab, testId=lab.chest,
                    encounterId=_visit(practice, users["md"])).json()["id"]
    refused = _refused(practice, lab, [VisitItem(UUID(first), '"1"'),
                                       VisitItem(UUID(other), '"1"')])
    assert isinstance(refused, ValidationFailed)
    assert refused.extensions == {"recordId": other, "errors": [
        {"in": "body", "pointer": "/orders/1/id", "code": "invalid-reference"}]}
    assert _status(practice, first) == "draft"  # the caller's transaction rolled back


def test_a_stale_order_names_itself_with_its_etag(
        client: Any, practice: Practice, lab: Lab) -> None:
    first = _create(client, practice, lab).json()["id"]
    second = _create(client, practice, lab, testId=lab.chest).json()["id"]
    refused = _refused(practice, lab, [VisitItem(UUID(first), '"1"'),
                                       VisitItem(UUID(second), '"4"')])
    assert isinstance(refused, PreconditionFailed)
    assert refused.extensions == {"recordId": second} and refused.headers == {"ETag": '"1"'}
    assert {_status(practice, first), _status(practice, second)} == {"draft"}


def test_repeated_items_and_users_without_a_practitioner_are_refused(
        client: Any, practice: Practice, lab: Lab, users: dict[str, CurrentUser]) -> None:
    draft = _create(client, practice, lab).json()["id"]
    twice = _refused(practice, lab, [VisitItem(UUID(draft), '"1"'), VisitItem(UUID(draft), '"1"')])
    assert isinstance(twice, ValidationFailed) and twice.extensions["errors"] == [
        {"in": "body", "pointer": "/orders/1/id", "code": "conflicting-fields"}]
    denied = _refused(practice, lab, [VisitItem(UUID(draft), '"1"')], user=users["rn"])
    assert isinstance(denied, Forbidden) and denied.extensions == {"recordId": draft}
    assert _status(practice, draft) == "draft"
