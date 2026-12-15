"""The radiology report from dictation (#635 W13): its own prompt, its sections as an ordinary
draft, and the fixed check that names a number or a side nobody dictated. Synthetic data only."""

from __future__ import annotations

import json
from typing import Any, cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.ai import radiology
from app.modules.ai.schemas import TemplateSection
from app.modules.ai.service import DICTATION_RATIONALE, Gateway

from .fakes import FakeAIRepository, FakeNoteDrafts, StubModelClient, request

DB = cast(AsyncSession, object())
REPORT = (TemplateSection("55111-9", "Exam", True), TemplateSection("18785-6", "Reason for study"),
          TemplateSection("18834-2", "Comparison"), TemplateSection("18782-3", "Findings", True),
          TemplateSection("19005-8", "Impression", True))
DICTATION = ("Noncontrast head CT. There is a hyperdense collection in the left temporal lobe, "
             "four point two by 3 centimeters. Five millimeters of midline shift to the right.")
FINDINGS = ("Hyperdense collection in the left temporal lobe, 4.2 x 3 cm. Midline shift to the "
            "right, 5 mm.")


async def _draft(findings: str, impression: str) -> tuple[StubModelClient, dict[str, Any]]:
    repo, drafts = FakeAIRepository(), FakeNoteDrafts()
    model = StubModelClient([json.dumps({"sections": [
        {"code": "55111-9", "text": "CT head without contrast."},
        {"code": "18782-3", "text": findings}, {"code": "19005-8", "text": impression}],
        "unknowns": []})])
    await Gateway(repo=repo, model=model, drafts=drafts).draft_note(DB, request(
        sections=REPORT, note_type_loinc=radiology.NOTE_TYPE, title="Radiology report",
        transcript=DICTATION, dictated=True, sources=()))
    return model, {s.content["code"]: s for s in repo.suggestions.values()}


async def test_a_report_is_drafted_with_its_own_rules() -> None:
    model, found = await _draft(FINDINGS, "1. Left temporal hemorrhage, 4.2 cm.\n2. 5 mm shift.")
    system = model.sent[0][0]["content"]
    assert "structured radiology report" in system and "18782-3: Findings (required)" in system
    assert set(found) == {"55111-9", "18782-3", "19005-8"}  # nothing dictated, nothing drafted
    for section in found.values():
        assert section.confidence == "medium" and section.rationale == DICTATION_RATIONALE


async def test_what_was_not_dictated_is_named_and_low() -> None:
    _, found = await _draft(FINDINGS, "1. Right temporal hemorrhage, 42 mm, stable over 24 hours.")
    impression = found["19005-8"]
    assert impression.confidence == "low"
    assert impression.rationale.startswith("Not in the dictation: 24, 42. ")
    assert found["18782-3"].confidence == "medium"
    _, found = await _draft("Bleed in the left frontal lobe, 4.2 cm.", "Left bleed.")
    assert found["19005-8"].confidence == "medium"


async def test_other_notes_keep_the_ordinary_prompt() -> None:
    model = StubModelClient()
    await Gateway(repo=FakeAIRepository(), model=model, drafts=FakeNoteDrafts()).draft_note(
        DB, request(dictated=True))
    assert "radiology" not in model.sent[0][0]["content"]


@pytest.mark.parametrize(("text", "expected"), [
    ("2.50 cm and 07 mm", {"2.5", "7"}), ("two point five centimeters", {"2.5"}),
    ("thirty-seven millilitres", {"37"}), ("one hundred and twelve", {"112"}),
    ("two hundred", {"200"}), ("sixty five", {"65"}), ("zero point zero five", {"0.05"}),
    ("point of care", set()), ("segment three and four", {"3", "4"}), ("no numbers", set())])
def test_numbers_in_digits_or_words(text: str, expected: set[str]) -> None:
    assert radiology.numbers(text) == expected


@pytest.mark.parametrize(("section", "dictation", "extra"), [
    ("Left effusion.", "left pleural effusion", ()),
    ("Left effusion.", "pleural effusion", ("left",)),
    ("Bilateral effusions.", "effusions on both sides", ()),
    ("Left and right effusions.", "bilateral effusions", ()),
    ("Bilateral effusions.", "left effusion", ("both sides",)),
    ("1. Stable.\n2. No change.", "stable, no change", ()),
    ("2.5 cm nodule.", "a 25 millimeter nodule", ("2.5",))])
def test_what_is_not_in_the_dictation(section: str, dictation: str, extra: tuple[str, ...]) -> None:
    assert radiology.undictated(section, dictation) == extra
