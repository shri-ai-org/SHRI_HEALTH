"""How the dashboard assistant says a history filter's alternative (#694, #787)."""
from __future__ import annotations

from app.modules.ai.api import _alternative_words


def test_a_diagnosis_alone() -> None:
    alt = {"conditions": [{"code": "E11.65", "display": "Type 2 diabetes with hyperglycemia"}]}
    assert _alternative_words(alt) == "Type 2 diabetes with hyperglycemia (E11.65)"


def test_a_diagnosis_with_its_reading() -> None:
    alt = {"conditions": [{"code": "I10", "display": "Essential (primary) hypertension"}],
           "labs": [{"code": "8462-4", "display": "Diastolic blood pressure",
                     "comparator": "ge", "value": "90", "unit": "mm[Hg]", "latestOnly": True}]}
    assert _alternative_words(alt) == ("Essential (primary) hypertension (I10) with the latest "
                                       "Diastolic blood pressure of 90 mm[Hg] or more")


def test_any_reading_and_a_strict_comparison() -> None:
    alt = {"conditions": [{"code": "I10"}],
           "labs": [{"code": "8480-6", "comparator": "gt", "value": "160", "unit": "mm[Hg]"}]}
    assert _alternative_words(alt) == "I10 (I10) with a 8480-6 over 160 mm[Hg]"


def test_a_group_says_its_codes_once() -> None:
    alt = {"conditions": [{"code": "I10", "display": "Hypertension (I10-I16)",
                           "anyOf": [{"code": "I10"}, {"code": "I11"}]}]}
    assert _alternative_words(alt) == "Hypertension (I10-I16)"
