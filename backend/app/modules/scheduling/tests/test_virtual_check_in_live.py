"""The video visit's own check-in (D134; Thulasi's ask on #85): ``check_in(virtual=True)`` opens a
``VR`` encounter, queues eligibility when there is coverage, and never refuses for missing
coverage. Against a live database as shri_app; synthetic data only."""

from __future__ import annotations

import datetime as dt
from typing import Any
from uuid import UUID

import pytest

from app.core.deps import CurrentUser
from app.db.tests.conftest import TEST_DATABASE_URL
from app.modules.eligibility.tests.test_eligibility_live import _in_clinic

from .. import service
from .conftest import Practice
from .test_check_in_live import API, _check_in, _coverage, _sql, _today_appointment

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="needs a test database"),
]


def _virtual_check_in(practice: Practice, user: CurrentUser, appointment: str
                      ) -> tuple[UUID, UUID | None]:
    """``check_in(virtual=True)``, as startVideoVisit calls it, in a committed session."""
    async def go(db: Any) -> tuple[UUID, UUID | None]:
        return await service.check_in(db, user, UUID(appointment), False,
                                      dt.datetime.now(dt.UTC), virtual=True)
    return _in_clinic(practice, go, user=user)


def test_a_virtual_check_in_opens_a_vr_encounter_without_coverage(
        client: Any, practice: Practice, users: dict[str, CurrentUser]) -> None:
    """No coverage and no self-pay answer: a video visit still checks in."""
    appointment = _today_appointment(practice, "marcus")
    encounter, check = _virtual_check_in(practice, users["fd"], appointment)
    assert check is None
    row = _sql(practice, "SELECT class, status, ext_self_pay, appointment_id FROM "
               "clinical.encounter WHERE id = :e", e=encounter)[0]
    assert tuple(row) == ("VR", "arrived", False, UUID(appointment))
    shown = client("fd").get(f"{API}/appointments/{appointment}").json()
    assert (shown["status"], shown["encounterId"]) == ("checked-in", str(encounter))


def test_a_virtual_check_in_still_queues_eligibility(
        practice: Practice, users: dict[str, CurrentUser]) -> None:
    coverage = _coverage(practice)
    appointment = _today_appointment(practice)
    encounter, check = _virtual_check_in(practice, users["fd"], appointment)
    assert check is not None
    assert _sql(practice, "SELECT class FROM clinical.encounter WHERE id = :e",
                e=encounter)[0][0] == "VR"
    queued = _sql(practice, "SELECT coverage_id, trigger, encounter_id FROM "
                  "admin.eligibility_check WHERE id = :c", c=check)[0]
    assert tuple(queued) == (coverage, "check-in", encounter)


def test_a_desk_check_in_stays_ambulatory(client: Any, practice: Practice) -> None:
    appointment = _today_appointment(practice, "marcus")
    done = _check_in(client, appointment, selfPay=True)
    assert done.status_code == 200, done.text
    assert _sql(practice, "SELECT class FROM clinical.encounter WHERE id = :e",
                e=done.json()["encounterId"])[0][0] == "AMB"
