"""History-search translation without a database (D125): the model sees only the text, codes come
only from our code tables, unmapped terms are returned, and the reply is pruned to the schema.
Synthetic data only."""

from __future__ import annotations

import asyncio
import datetime as dt

from app.modules.ai import history_translation as ht
from app.modules.ai.schemas import HistorySearchTranslation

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
    assert ht.PROMPT_VERSION >= 3
    assert "'over 65' is ageFrom 66" in ht.TRANSLATE_V1
    assert "'under 18' is ageTo 17" in ht.TRANSLATE_V1


# --- Typos and loose wording (D125; Vimal, 11 Dec) -------------------------------------------

def test_the_prompt_corrects_spelling_and_says_what_it_changed() -> None:
    assert ht.PROMPT_VERSION == 4
    assert "Correct obvious spelling mistakes" in ht.TRANSLATE_V1
    assert '"typed": "HP a1c"' in ht.TRANSLATE_V1
    kept = ht.terms({"labs": [{"term": "hemoglobin A1c", "typed": "HP a1c"}]})
    assert kept == {"labs": [{"term": "hemoglobin A1c", "typed": "HP a1c"}]}


def test_a_swap_of_two_letters_is_one_edit() -> None:
    assert ht._edits("metfromin", "metformin") == 1
    assert ht._edits("diabtes", "diabetes") == 1
    assert ht._edits("hypertention", "hypertension") == 1


def test_names_we_list_match_however_they_are_spaced_or_capitalised() -> None:
    labs, conditions = ht._LAB_INDEX, ht._CONDITION_INDEX
    for typed in ("HP a1c", "hba1c", "A1C", "hemoglobin a1c", "HbA1c", "Hb A1c", "glycated",
                  "sugar levels"):
        assert ht.closest(typed, labs) == (("4548-4", "%"), True), typed
    for typed in ("diabtes", "DM2", "DM 2", "type 2 sugar", "type2 diabetes", "diabetis"):
        assert ht.closest(typed, conditions) == ("E11", True), typed
    for typed in ("BP", "hypertention", "high bp", "HTN"):
        assert ht.closest(typed, conditions) == ("I10", True), typed
    for typed in ("egfr", "eGFR", "kidney function"):
        found = ht.closest(typed, labs)
        assert found is not None and found[0][0] == "98979-8", typed
    assert ht.closest("metfromin", ht._MEDICINE_INDEX) == ("metformin", True)


def test_short_names_match_only_exactly_and_ties_and_far_misses_match_nothing() -> None:
    labs, conditions = ht._LAB_INDEX, ht._CONDITION_INDEX
    assert ht.closest("ldl", labs) == (("13457-7", "mg/dL"), True)
    assert ht.closest("hdl", labs) == (("2085-9", "mg/dL"), True)
    assert ht.closest("xdl", labs) is None                       # short: never by spelling
    assert ht.closest("type 3 diabetes", conditions) is None     # type 1 or type 2: a tie
    assert ht.closest("pneumonia", conditions) is None           # not listed: the table's job
    assert ht.closest("astma", conditions) == ("J45", True)      # one edit: sure
    assert ht.closest("asthmma", conditions) == ("J45", True)
    assert ht.closest("azthmo", conditions) == ("J45", False)    # two edits, short: ask first


def test_a_corrected_term_says_what_it_was_read_as() -> None:
    hits = {("loinc", "hemoglobin A1c"): ht.CodeHit("4548-4", "Hemoglobin A1c/Hemoglobin.total",
                                                    ("%",), name="HbA1c"),
            ("icd-10-cm", "diabtes"): ht.CodeHit("E11", "Type 2 diabetes mellitus",
                                                 name="Type 2 diabetes"),
            ("icd-10-cm", "type 2 diabetes"): ht.CodeHit("E11", "Type 2 diabetes mellitus",
                                                         name="Type 2 diabetes")}

    async def lookup(system: str, term: str) -> ht.CodeHit | None:
        return hits.get((system, term))

    kept = ht.terms({"labs": [{"term": "hemoglobin A1c", "typed": "HP a1c", "comparator": "gt",
                               "value": "9"}],
                     "conditions": [{"term": "diabtes"}, {"term": "type 2 diabetes"}]})
    assert kept is not None
    mapped = asyncio.run(ht.map_terms(kept, lookup))
    assert mapped.filter["labs"] == [{"code": "4548-4",
                                      "display": "Hemoglobin A1c/Hemoglobin.total",
                                      "comparator": "gt", "value": "9", "unit": "%"}]
    assert mapped.corrections == [
        {"term": "diabtes", "understoodAs": "Type 2 diabetes", "kind": "condition", "code": "E11"},
        {"term": "HP a1c", "understoodAs": "HbA1c", "kind": "lab", "code": "4548-4"}]
    assert mapped.suggestions == [] and mapped.unmapped == []


def test_a_near_miss_is_asked_never_searched() -> None:
    hits = {("icd-10-cm", "asmta"): ht.CodeHit("J45", "Asthma", name="Asthma", sure=False),
            ("rxnorm-ingredient", "metfornim"): ht.CodeHit("6809", "metformin", name="metformin",
                                                            sure=False)}

    async def lookup(system: str, term: str) -> ht.CodeHit | None:
        return hits.get((system, term))

    kept = ht.terms({"conditions": [{"term": "asmta"}],
                     "medications": [{"term": "metfornim", "activeOnly": True}]})
    assert kept is not None
    mapped = asyncio.run(ht.map_terms(kept, lookup))
    assert mapped.filter == {}
    assert mapped.suggestions == [
        {"term": "asmta", "didYouMean": "Asthma", "kind": "condition",
         "condition": {"code": "J45", "display": "Asthma", "includeDescendants": True}},
        {"term": "metfornim", "didYouMean": "metformin", "kind": "medication",
         "medication": {"code": "6809", "display": "metformin", "activeOnly": True}}]
    assert mapped.corrections == []


def test_a_translation_reads_its_corrections_and_suggestions() -> None:
    body = HistorySearchTranslation.model_validate({
        "id": "6f7a8b9c-0d1e-4f2a-9b3c-5d6e7f8a9b0d", "filter": {}, "unmapped": [],
        "corrections": [{"term": "HP a1c", "understoodAs": "HbA1c", "kind": "lab",
                         "code": "4548-4"}],
        "suggestions": [{"term": "asmta", "didYouMean": "Asthma", "kind": "condition",
                         "condition": {"code": "J45", "display": "Asthma",
                                       "includeDescendants": True}}],
        "suggestedQuestions": ["Patients with uncontrolled diabetes"],
        "generatedBy": {"modelName": "claude-sonnet-5-5", "pipelineVersion": "1"},
        "createdAt": "2026-12-11T09:00:00Z"})
    out = body.model_dump(by_alias=True, exclude_none=True, mode="json")
    assert out["corrections"][0]["understoodAs"] == "HbA1c"
    assert set(out["suggestions"][0]) == {"term", "didYouMean", "kind", "condition"}
    # #635 0.1: questions that work are their own list, never mixed with "Did you mean ...?".
    assert out["suggestedQuestions"] == ["Patients with uncontrolled diabetes"]
