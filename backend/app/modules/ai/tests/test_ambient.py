"""Ambient drafting's rules without a database (#635 Stage 2): what is dropped, who may create
prescription and order drafts, and the SQL's literal. Synthetic data only."""

from __future__ import annotations

import asyncio
import inspect
import uuid
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.errors import Forbidden, ValidationFailed
from app.modules.ai import ambient, ambient_repository
from app.modules.ai.schemas import AMBIENT_SUGGESTION, AmbientSuggestionDecision

FOUND = ambient.Found(ambient.ICD10CM, "I10", "Essential (primary) hypertension")


def test_a_suggestion_without_a_code_from_our_tables_or_an_interval_is_dropped() -> None:
    term = {"kind": "diagnosis", "term": "x", "rationale": "r"}
    assert ambient._proposal(term, None) is None
    assert ambient._proposal(term, FOUND) == {"code": {
        "system": ambient.ICD10CM, "code": "I10", "display": FOUND.display}}
    assert ambient._proposal({"kind": "follow-up", "term": "x", "rationale": "r",
                              "intervalValue": 2}, None) is None
    assert ambient._proposal({"kind": "follow-up", "term": "x", "rationale": "r",
                              "intervalValue": 2, "intervalUnit": "week"}, None) == {
        "interval": {"value": 2, "unit": "week"}}
    rx = ambient._proposal({"kind": "prescription", "term": "x", "rationale": "r",
                            "dosageText": "one tablet daily"}, FOUND)
    assert rx is not None and rx["dosageText"] == "one tablet daily"


def test_the_sql_names_the_suggestion_type_it_lists() -> None:
    source = inspect.getsource(ambient_repository)
    assert f"s.target_resource_type = '{AMBIENT_SUGGESTION}'" in source


def _row(kind: str) -> Any:
    return SimpleNamespace(id=uuid.uuid4(), encounter_id=uuid.uuid4(), patient_id=uuid.uuid4(),
                           content={"kind": kind, "proposal": {}}, decision="pending")


class _Repo:
    def __init__(self, row: Any) -> None:
        self.row = row

    async def suggestion(self, db: Any, suggestion_id: Any) -> Any:
        return self.row


async def _readable(db: Any, check: Any, user: Any, encounter_id: Any) -> Any:
    return SimpleNamespace(id=encounter_id, patient_id=uuid.uuid4())


@pytest.mark.parametrize("kind", ["prescription", "order"])
@pytest.mark.parametrize("role", ["RN", "MA"])
def test_only_md_and_app_accept_a_prescription_or_an_order(kind: str, role: str) -> None:
    user = SimpleNamespace(roles=frozenset({role}))
    with pytest.raises(Forbidden):
        asyncio.run(ambient.decide(
            None, _Repo(_row(kind)), None, None, _readable, None,  # type: ignore[arg-type]
            user, uuid.uuid4(),  # type: ignore[arg-type]
            AmbientSuggestionDecision(decision="accepted"), lambda _: None))


def test_rejecting_needs_a_reason_and_accepting_takes_none() -> None:
    with pytest.raises(ValidationFailed):
        ambient._decision_body(AmbientSuggestionDecision(decision="rejected"))
    with pytest.raises(ValidationFailed):
        ambient._decision_body(AmbientSuggestionDecision(decision="accepted", reason="x"))
