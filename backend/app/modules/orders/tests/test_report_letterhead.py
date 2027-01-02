"""The report letterhead's rules that need no database (repository._address, _phone, _facility;
#954, #957). Invented organizations only."""

from __future__ import annotations

from typing import Any

import pytest

from app.modules.orders import repository as r

FULL = {"name": "Lakeside Radiology Group", "line": ["400 Alder Street"], "city": "San Jose",
        "state": "CA", "postal_code": "95112", "country": "US", "phone": "+14085550142"}


def _row(**changes: Any) -> dict[str, Any]:
    return FULL | changes


@pytest.mark.parametrize(("stored", "shown"), [
    ("+14085550142", "+14085550142"), ("(408) 555-0142", "+14085550142"),
    ("408.555.0142", "+14085550142"), ("1-408-555-0142", "+14085550142"),
    ("555-0142", None), ("+44 20 7946 0958", None), (None, None), ("", None)])
def test_a_phone_is_e164_or_left_out(stored: str | None, shown: str | None) -> None:
    assert r._phone(stored) == shown


@pytest.mark.parametrize("missing", [
    {"line": []}, {"line": None}, {"city": None}, {"state": "California"}, {"state": None},
    {"postal_code": "9511"}, {"postal_code": None}, {"country": "CA"}, {"line": ["x" * 101]},
    {"city": "y" * 61}])
def test_an_address_missing_a_part_is_left_out(missing: dict[str, Any]) -> None:
    assert r._address(_row(**missing)) is None


def test_a_full_address_keeps_at_most_three_lines() -> None:
    found = r._address(_row(line=["Suite 4", "400 Alder Street", "Building B", "Rear"]))
    assert found is not None and found.lines == ["Suite 4", "400 Alder Street", "Building B"]


def test_the_facility_is_left_out_when_only_its_name_is_known() -> None:
    assert r._facility(_row(line=None, phone=None)) is None
    only_phone = r._facility(_row(city=None))
    assert only_phone is not None and only_phone.address is None and only_phone.phone
    both = r._facility(FULL)
    assert both is not None and both.model_dump(by_alias=True, exclude_none=True) == {
        "name": "Lakeside Radiology Group", "phone": "+14085550142",
        "address": {"lines": ["400 Alder Street"], "city": "San Jose", "state": "CA",
                    "postalCode": "95112", "country": "US"}}
