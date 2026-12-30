"""Who may see a record carrying a sensitivity label (app.db.labelled_records.sees_label), as
shri_app through the core's tenant session: the patient's current care team, by user or by
practitioner, for every label but PSY, SUD and ETH, which no one sees, the care team included.
Fixtures are test_fhir_store's. Synthetic data only."""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import Database
from app.core.deps import CurrentUser
from app.core.sensitivity import SENSITIVE_LABELS
from app.db import labelled_records as lr
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_fhir_store import _create, clinic, database, session
from app.db.tests.test_fhir_store_visits import _facility

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["_facility", "clinic", "database"]   # fixtures, used by name

def care_team(admin: Engine, clinic: dict[str, Any], patient: uuid.UUID, *,
              by_practitioner: bool = False, ended: bool = False) -> None:
    """Puts the clinic's user (or their practitioner) on the patient's care team, since
    yesterday; ``ended``: until yesterday."""
    member = ("practitioner_id", clinic["practitioner"]) if by_practitioner else (
        "user_id", clinic["user"])
    with admin.begin() as c:
        c.execute(text(
            f"INSERT INTO admin.care_team_member (id, tenant_id, patient_id, {member[0]}, "  # noqa: S608 (fixed column)
            "role_code, period_start, period_end) VALUES (:i, :t, :p, :m, 'PCP', "
            "current_date - 30, :end)"),
            {"i": uuid.uuid4(), "t": clinic["tenant"], "p": patient, "m": member[1],
             "end": dt.date.today() - dt.timedelta(days=1) if ended else None})


def user(clinic: dict[str, Any]) -> CurrentUser:
    return CurrentUser(id=clinic["user"], organization_id=clinic["tenant"],
                       roles=frozenset({"MD"}), facility_ids=frozenset({clinic["facility"]}),
                       display_name="Elena401 Rivera118")


async def _sees(database: Database, clinic: dict[str, Any], patient: uuid.UUID
                ) -> dict[str, bool]:
    async with session(database, clinic) as s:
        return {label: await lr.sees_label(s, user(clinic), patient, label)
                for label in SENSITIVE_LABELS}


async def test_no_one_but_the_care_team_sees_a_label(database: Database,
                                                     clinic: dict[str, Any]) -> None:
    patient = (await _create(database, clinic)).id
    assert await _sees(database, clinic, patient) == dict.fromkeys(SENSITIVE_LABELS, False)


async def test_the_care_team_sees_every_label_but_psy_sud_and_eth(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    by_user, by_practitioner = [(await _create(database, clinic)).id for _ in range(2)]
    care_team(admin_engine, clinic, by_user)
    care_team(admin_engine, clinic, by_practitioner, by_practitioner=True)
    expected = {"R": True, "V": True, "PSY": False, "SUD": False, "ETH": False, "HIV": True,
                "SEX": True, "SOC": True, "CEL": True}
    assert await _sees(database, clinic, by_user) == expected
    assert await _sees(database, clinic, by_practitioner) == expected


async def test_a_past_member_or_another_patients_team_sees_none(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    past, mine, other = [(await _create(database, clinic)).id for _ in range(3)]
    care_team(admin_engine, clinic, past, ended=True)
    care_team(admin_engine, clinic, mine)
    assert await _sees(database, clinic, past) == dict.fromkeys(SENSITIVE_LABELS, False)
    assert await _sees(database, clinic, other) == dict.fromkeys(SENSITIVE_LABELS, False)


async def test_hidden_labels_open_only_what_was_found_and_may_be_seen(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient = (await _create(database, clinic)).id
    async with session(database, clinic) as s:
        assert await lr.hidden_labels(s, user(clinic), patient, ["HIV", "N"]) == \
            SENSITIVE_LABELS
    care_team(admin_engine, clinic, patient)
    async with session(database, clinic) as s:
        assert await lr.hidden_labels(s, user(clinic), patient, []) == SENSITIVE_LABELS
        found = await lr.hidden_labels(s, user(clinic), patient, ["HIV", "PSY", "R", "N"])
        assert found == tuple(x for x in SENSITIVE_LABELS if x not in {"HIV", "R"})
        assert await lr.hidden_labels(s, user(clinic), patient, SENSITIVE_LABELS) == \
            ("PSY", "SUD", "ETH")
