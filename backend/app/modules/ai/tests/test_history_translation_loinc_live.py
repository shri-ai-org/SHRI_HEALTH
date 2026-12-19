"""History-search translation with LOINC loaded (D125, #546): a lab comparison typed without a
unit takes the code's one example UCUM unit from our table ("HbA1c over 9" maps with "%"), and a
code whose table row gives no unit goes back to the clinician. The table is the LOINC loader's
synthetic fixture release (app/db/tests/test_loinc.py). Synthetic data only."""

from __future__ import annotations

from typing import Any

import pytest

from app.db.tests.conftest import SKIP_WITHOUT_DATABASE
from app.db.tests.test_loinc import (  # noqa: F401
    DISCOURAGED,
    HBA1C,
    app_db,
    as_migrator,
    loaded,
    release,
)
from app.modules.ai import history_translation as ht

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]


async def test_a_lab_takes_its_one_unit_from_the_loinc_table(
        loaded: None, app_db: Any) -> None:  # noqa: F811
    lookup = ht.code_tables(app_db)
    hit = await lookup("loinc", "hemoglobin A1c")
    assert hit is not None and (hit.code, hit.units) == (HBA1C, ("%",))
    found = ht.terms({"labs": [{"term": "hemoglobin A1c", "comparator": "gt", "value": "9"}]})
    assert found is not None
    mapped = await ht.map_terms(found, lookup)
    assert mapped.filter == {"labs": [{
        "code": HBA1C, "display": "Hemoglobin A1c/Hemoglobin.total in Blood",
        "comparator": "gt", "value": "9", "unit": "%"}]}
    assert mapped.unmapped == []


async def test_a_lab_without_a_unit_in_the_table_goes_back_to_the_clinician(
        loaded: None, app_db: Any) -> None:  # noqa: F811
    lookup = ht.code_tables(app_db)
    hit = await lookup("loinc", DISCOURAGED)
    assert hit is not None and hit.units == ()
    found = ht.terms({"labs": [{"term": DISCOURAGED, "comparator": "lt", "value": "2"}]})
    assert found is not None
    mapped = await ht.map_terms(found, lookup)
    assert mapped.filter == {}
    assert mapped.unmapped == [{"term": f"{DISCOURAGED} < 2 (a lab value needs its unit)",
                                "kind": "lab"}]
