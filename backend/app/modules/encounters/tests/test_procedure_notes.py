"""The procedure note's structured part (#635 W9)."""

from __future__ import annotations

from typing import Any
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError

from app.core.errors import AppError

from ..notes_schemas import ProcedureDetails
from ..procedure_notes import PROCEDURE_NOTE, merged

CONSENT = uuid4()


async def _consent(consent_id: UUID) -> bool:
    return consent_id == CONSENT


def patch(**body: Any) -> ProcedureDetails:
    return ProcedureDetails.model_validate(body)


async def refused(body: ProcedureDetails, type_code: str = PROCEDURE_NOTE) -> list[str]:
    with pytest.raises(AppError) as caught:
        await merged(type_code, None, body, _consent)
    assert caught.value.status == 422
    return [f'{e["pointer"]} {e["code"]}' for e in caught.value.extensions["errors"]]


async def test_the_details_are_saved_as_typed() -> None:
    body = patch(asaClass="IIE", sedation="moderate", consentId=str(CONSENT),
                 medicationsGiven=[{"name": "Midazolam", "doseText": "2 mg IV"},
                                   {"name": "Lidocaine 1%"}])
    assert await merged(PROCEDURE_NOTE, None, body, _consent) == {
        "asaClass": "IIE", "sedation": "moderate", "consentId": str(CONSENT),
        "medicationsGiven": [{"name": "Midazolam", "doseText": "2 mg IV"},
                             {"name": "Lidocaine 1%"}]}


async def test_an_absent_field_stays_and_null_clears_it() -> None:
    stored = {"asaClass": "II", "sedation": "minimal", "medicationsGiven": [{"name": "Fentanyl"}]}
    assert await merged(PROCEDURE_NOTE, stored, patch(sedation="deep"), _consent) == {
        **stored, "sedation": "deep"}
    assert await merged(PROCEDURE_NOTE, stored, patch(asaClass=None), _consent) == {
        "sedation": "minimal", "medicationsGiven": [{"name": "Fentanyl"}]}
    assert await merged(PROCEDURE_NOTE, stored, None, _consent) is None
    assert await merged(PROCEDURE_NOTE, {"asaClass": "II"}, patch(asaClass=None), _consent) is None


async def test_the_medicines_are_replaced_whole() -> None:
    stored = {"medicationsGiven": [{"name": "Fentanyl"}, {"name": "Midazolam"}]}
    body = patch(medicationsGiven=[{"name": "Propofol"}])
    assert await merged(PROCEDURE_NOTE, stored, body, _consent) == {
        "medicationsGiven": [{"name": "Propofol"}]}
    assert await merged(PROCEDURE_NOTE, stored, patch(medicationsGiven=[]), _consent) is None


async def test_only_a_procedure_note_takes_them() -> None:
    assert await refused(patch(asaClass="I"), "11506-3") == [
        "/procedureDetails conflicting-fields"]
    assert await merged("11506-3", None, None, _consent) is None  # nothing to clear


async def test_a_blank_medicine_and_a_consent_that_is_not_the_patients_are_both_named() -> None:
    body = patch(medicationsGiven=[{"name": "Propofol"}, {"name": "  "}], consentId=str(uuid4()))
    assert await refused(body) == ["/procedureDetails/medicationsGiven/1/name required",
                                   "/procedureDetails/consentId invalid-reference"]


@pytest.mark.parametrize("body", [{"asaClass": "VII"}, {"sedation": "light"},
                                  {"medicationsGiven": [{"doseText": "2 mg"}]}, {"dose": "2 mg"}])
def test_what_the_contract_does_not_allow(body: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        patch(**body)
