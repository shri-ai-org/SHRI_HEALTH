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
                               {"term": "seen by Dr. Halvorsen (not understood)",
                                "kind": "other"}]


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


def test_a_drug_class_becomes_any_of_its_ingredients_or_goes_back() -> None:
    """#635 0.1: a class in the reviewed concept table is searched as any of its ingredients;
    here the table has none of the statins or insulins, so each class goes back, named."""
    mapped = _map({"medications": [{"term": "statin"}, {"term": "Insulin"},
                                   {"term": "metformin"}]})
    assert mapped.filter["medications"] == [{"code": "6809", "display": "metformin",
                                             "activeOnly": False}]
    assert mapped.unmapped == [{"term": "statins", "kind": "medication"},
                               {"term": "insulin", "kind": "medication"}]
    assert mapped.concepts == ["statins", "insulin"]


def test_a_class_with_two_ingredients_in_our_tables_is_any_of_them() -> None:
    TABLE[("rxnorm-ingredient", "atorvastatin")] = ht.CodeHit("83367", "atorvastatin")
    TABLE[("rxnorm-ingredient", "rosuvastatin")] = ht.CodeHit("301542", "rosuvastatin")
    try:
        mapped = _map({"medications": [{"term": "statins"}]})
    finally:
        del TABLE[("rxnorm-ingredient", "atorvastatin")]
        del TABLE[("rxnorm-ingredient", "rosuvastatin")]
    assert mapped.filter["medications"] == [{
        "code": "83367", "display": "statins (any of: atorvastatin, rosuvastatin)",
        "activeOnly": True, "anyOf": [{"code": "83367", "display": "atorvastatin"},
                                      {"code": "301542", "display": "rosuvastatin"}]}]
    assert mapped.unmapped == []


def test_a_medication_term_must_name_the_ingredient() -> None:
    assert not ht._names_ingredient("statin", "nystatin")
    assert not ht._names_ingredient("insulin", "insulin lispro")
    assert ht._names_ingredient("metformin hydrochloride", "metformin")
    assert ht._names_ingredient("metfromin", "metformin")          # a near-miss spelling
    assert not ht._names_ingredient("metoprolol", "metformin")


def test_visit_reasons_keep_their_dates() -> None:
    mapped = _map({"visitReasons": ["chest pain"], "visitReasonsFrom": "2026-11-30",
                   "visitReasonsTo": "2026-11-01"})
    assert mapped.filter == {"visitReasons": ["chest pain"], "visitReasonsFrom": "2026-11-01",
                             "visitReasonsTo": "2026-11-30"}
    alone = _map({"visitReasonsFrom": "2026-11-01", "conditions": [{"term": "type 2 diabetes"}]})
    assert "visitReasonsFrom" not in alone.filter     # no reason, no visit window


def test_what_the_search_cannot_do_yet_says_so_in_plain_words() -> None:
    mapped = _map({"conditions": [{"term": "type 2 diabetes"}],
                   "other": ["over 65", "women", "not on a statin", "no eye exam this year",
                             "missed appointments", "lives near the clinic"]})
    assert mapped.filter["conditions"][0]["code"] == "E11"
    assert [u["term"] for u in mapped.unmapped] == [
        "over 65 (age)", "women (sex)",
        "not on a statin (not on)", "no eye exam this year (absence)",
        "missed appointments (appointments)",
        "lives near the clinic (not understood)"]


def test_unit_spellings_become_ucum() -> None:
    mapped = _map({"labs": [{"term": "creatinine", "comparator": "gt", "value": "1.5",
                             "unit": "mg/dl"}]})
    assert mapped.filter["labs"][0]["unit"] == "mg/dL"
    assert ht._ucum("lbs") == "[lb_av]" and ht._ucum("mmol/L") == "mmol/L"


def test_age_and_legal_sex_become_filter_fields() -> None:
    """#577: the database search applies them (#584; test_age_and_legal_sex_narrow_the_search),
    so they go in the filter, whole years and inclusive. A reversed range is put in order; a
    value outside 0..130, a fraction, or a sex other than female or male is left out."""
    mapped = _map({"conditions": [{"term": "type 2 diabetes"}], "ageFrom": 66, "sex": "female"})
    assert mapped.filter["ageFrom"] == 66 and "ageTo" not in mapped.filter
    assert mapped.filter["gender"] == "female" and mapped.unmapped == []
    assert {"ageFrom": 40, "ageTo": 60}.items() <= _map(
        {"conditions": [{"term": "type 2 diabetes"}], "ageFrom": 60, "ageTo": 40}).filter.items()
    assert "ageFrom" not in (ht.terms({"ageFrom": 131}) or {})
    assert "ageFrom" not in (ht.terms({"conditions": [{"term": "type 2 diabetes"}],
                                       "ageFrom": 65.5}) or {})
    assert "sex" not in (ht.terms({"conditions": [{"term": "type 2 diabetes"}],
                                   "sex": "unknown"}) or {})


def test_the_prompt_asks_for_ages_in_whole_inclusive_years() -> None:
    assert ht.PROMPT_VERSION == 3
    assert "'over 65' is ageFrom 66" in ht.TRANSLATE_V1
    assert "'under 18' is ageTo 17" in ht.TRANSLATE_V1
