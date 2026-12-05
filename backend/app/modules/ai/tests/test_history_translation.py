"""History-search translation without a database (D125): the model sees only the text, codes come
only from our code tables, unmapped terms are returned, and the reply is pruned to the schema.
Synthetic data only."""

from __future__ import annotations

import asyncio
import datetime as dt

from app.modules.ai import history_translation as ht

TABLE = {("icd-10-cm", "type 2 diabetes"): ht.CodeHit("E11", "Type 2 diabetes mellitus"),
         ("rxnorm-ingredient", "metformin"): ht.CodeHit("6809", "metformin"),
         ("loinc", "hemoglobin A1c"): ht.CodeHit("4548-4", "Hemoglobin A1c"),
         ("loinc", "creatinine"): ht.CodeHit("2160-0", "Creatinine", ("mg/dL",)),
         ("loinc", "glucose"): ht.CodeHit("2345-7", "Glucose", ("mg/dL", "mmol/L"))}


async def _lookup(system: str, term: str) -> ht.CodeHit | None:
    return TABLE.get((system, term))


def _map(found: dict[str, object]) -> ht.Mapped:
    kept = ht.terms(found)
    assert kept is not None
    return asyncio.run(ht.map_terms(kept, _lookup))


def test_the_model_sees_only_the_text_and_today() -> None:
    system, user = ht.render("diabetics with an HbA1c over 9 last year", dt.date(2026, 12, 1))
    assert "never see patient records" in system["content"]
    assert "never give codes" in system["content"]
    assert user["content"] == "Today: 2026-12-01.\nSearch: diabetics with an HbA1c over 9 last year"


def test_terms_become_codes_from_our_tables_only() -> None:
    mapped = _map({"conditions": [{"term": "type 2 diabetes"}],
                   "medications": [{"term": "metformin", "activeOnly": True}],
                   "labs": [{"term": "hemoglobin A1c", "comparator": "gt", "value": "9",
                             "unit": "%", "from": "2025-01-01", "to": "2025-12-31"}]})
    assert mapped.filter == {
        "conditions": [{"code": "E11", "display": "Type 2 diabetes mellitus",
                        "includeDescendants": True}],
        "medications": [{"code": "6809", "display": "metformin", "activeOnly": True}],
        "labs": [{"code": "4548-4", "display": "Hemoglobin A1c", "comparator": "gt",
                  "value": "9", "unit": "%", "from": "2025-01-01", "to": "2025-12-31"}]}
    assert mapped.unmapped == []


def test_a_code_from_the_model_is_never_used_and_unknown_terms_are_unmapped() -> None:
    assert ht.terms({"conditions": [{"term": "x", "code": "Z99"}]}) is not None
    mapped = _map({"conditions": [{"term": "E11.9 diabetes"}], "medications": [{"term": "zz"}],
                   "other": ["seen by Dr. Halvorsen"]})
    assert mapped.filter == {}
    assert mapped.unmapped == [{"term": "E11.9 diabetes", "kind": "condition"},
                               {"term": "zz", "kind": "medication"},
                               {"term": "seen by Dr. Halvorsen", "kind": "other"}]


def test_a_comparison_needs_a_decimal_and_bad_dates_are_left_out() -> None:
    mapped = _map({"labs": [{"term": "hemoglobin A1c", "comparator": "gt", "value": "high",
                             "from": "last year"}]})
    assert mapped.filter == {"labs": [{"code": "4548-4", "display": "Hemoglobin A1c"}]}


def test_a_reply_outside_the_schema_is_rejected() -> None:
    assert ht.terms("not json") is None
    assert ht.terms([1, 2]) is None


def test_the_prompt_carries_the_shared_data_rule() -> None:
    from app.modules.ai.prompts import DATA_RULE
    system, _ = ht.render("diabetics", dt.date(2026, 12, 1))
    assert DATA_RULE in system["content"]


def test_a_comparison_without_a_unit_takes_the_tables_only_unit() -> None:
    mapped = _map({"labs": [{"term": "creatinine", "comparator": "gt", "value": "1.5"}]})
    assert mapped.filter == {"labs": [{"code": "2160-0", "display": "Creatinine",
                                       "comparator": "gt", "value": "1.5", "unit": "mg/dL"}]}
    assert mapped.unmapped == []


def test_a_comparison_without_a_unit_goes_back_to_the_clinician() -> None:
    """No unit typed and none (or more than one) in our table: never a filter the search
    refuses (#549's 422), but an unmapped term saying why."""
    mapped = _map({"labs": [{"term": "hemoglobin A1c", "comparator": "gt", "value": "9"},
                            {"term": "glucose", "comparator": "ge", "value": "200"}]})
    assert mapped.filter == {}
    assert mapped.unmapped == [
        {"term": "hemoglobin A1c > 9 (a lab value needs its unit)", "kind": "lab"},
        {"term": "glucose >= 200 (a lab value needs its unit)", "kind": "lab"}]


def test_a_typed_unit_wins_over_the_table() -> None:
    mapped = _map({"labs": [{"term": "glucose", "comparator": "lt", "value": "4",
                             "unit": "mmol/L"}]})
    assert mapped.filter["labs"][0]["unit"] == "mmol/L"
