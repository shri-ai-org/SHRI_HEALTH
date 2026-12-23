"""The reviewed concept table (#635 Plan v2 item 0.1): every concept becomes searchable criteria,
its thresholds are the ones Vimal set (18 Dec 2026, for the clinical advisors to confirm, Q38),
a phrase belongs to one concept, and a medicine class stays within the search's limit."""

from __future__ import annotations

import re

from app.modules.ai import clinical_concepts as cc


def test_the_table_is_versioned() -> None:
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}\.\d+", cc.CONCEPTS_VERSION)


def test_every_concept_has_criteria_and_unique_phrases() -> None:
    seen: dict[str, str] = {}
    for c in cc.CONCEPTS:
        assert c.conditions or c.labs or c.ingredients, c.key
        assert len(c.ingredients) <= 12, c.key
        for p in c.phrases:
            assert p == " ".join(p.casefold().split()), p
            assert seen.setdefault(p, c.key) == c.key, f"{p} in {seen[p]} and {c.key}"
    assert len(cc.BY_KEY) == len(cc.CONCEPTS)


def test_the_thresholds_are_the_agreed_ones() -> None:
    def lab(key: str) -> tuple[str, str, str, str, bool]:
        (rule,) = cc.BY_KEY[key].labs
        return rule.loinc, rule.comparator, rule.value, rule.unit, rule.latest_only
    assert cc.BY_KEY["uncontrolled-diabetes"].conditions == ("E11",)
    assert lab("uncontrolled-diabetes") == ("4548-4", "ge", "9", "%", True)
    assert lab("high-ldl") == ("13457-7", "ge", "160", "mg/dL", True)
    assert lab("low-egfr") == ("98979-8", "lt", "60", "mL/min/{1.73_m2}", True)
    assert lab("obese") == ("39156-5", "ge", "30", "kg/m2", True)
    assert cc.BY_KEY["ckd"].conditions == ("N18",)
    assert cc.BY_KEY["smokers"].conditions == ("F17",)
    # Either reading (#787): the latest systolic of 140 or more, or the latest diastolic of 90.
    assert lab("uncontrolled-hypertension") == ("8480-6", "ge", "140", "mm[Hg]", True)
    htn = cc.BY_KEY["uncontrolled-hypertension"]
    assert htn.any_conditions == ("I10", "I11", "I12", "I13", "I15", "I16")
    assert htn.conditions == () and htn.not_applied == ()
    assert [(r.loinc, r.comparator, r.value, r.unit, r.latest_only) for r in htn.or_labs] == [
        ("8462-4", "ge", "90", "mm[Hg]", True)]
    # What the search can't apply yet is said, never dropped.
    assert "eGFR" in cc.BY_KEY["ckd"].not_applied[0]


def test_a_phrase_finds_its_concept() -> None:
    assert cc.find("Uncontrolled  Diabetes").key == "uncontrolled-diabetes"   # type: ignore[union-attr]
    assert cc.find("blood thinners").key == "blood-thinners"                  # type: ignore[union-attr]
    assert cc.find("broken arm") is None
