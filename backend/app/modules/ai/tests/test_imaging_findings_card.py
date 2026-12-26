"""The findings card (#635 Stage 3): fixed templates, measured values only, large vessel
occlusion never assessed, and no card when a measured value is missing."""

from __future__ import annotations

import pytest

from ..imaging_findings_card import CREDITS, TEMPLATES, CardKind, findings_card
from ..imaging_schemas import ImagingFindings


@pytest.mark.parametrize(("kind", "findings", "texts", "template"), [
    ("bleed", ImagingFindings(bleed_volume_ml=37.55), ["Bleed volume: 37.5 mL"], "ct-bleed-1"),
    ("bleed", ImagingFindings(bleed_volume_ml=0.0), ["Bleed volume: 0.0 mL"], "ct-bleed-1"),
    ("perfusion", ImagingFindings(core_volume_ml=12.0, at_risk_volume_ml=88.25),
     ["Core volume: 12.0 mL", "At-risk volume: 88.2 mL"], "ct-perfusion-1"),
    ("ischemic", ImagingFindings(lesion_volume_ml=4.04), ["Lesion volume: 4.0 mL"],
     "mri-ischemic-1"),
])
def test_each_template_shows_only_what_was_measured(
        kind: CardKind, findings: ImagingFindings, texts: list[str], template: str) -> None:
    card = findings_card(kind, findings, None)
    assert card is not None and card.template == template
    assert [line.text for line in card.lines] == texts
    for line in card.lines:  # each value is the measured one, unrounded
        field = {"bleed-volume": "bleed_volume_ml", "core-volume": "core_volume_ml",
                 "at-risk-volume": "at_risk_volume_ml", "lesion-volume": "lesion_volume_ml"}
        assert line.value_ml == getattr(findings, field[line.measure])
    assert card.large_vessel_occlusion == "not-assessed"
    assert card.limits == list(TEMPLATES[kind].limits) and card.credits == []


@pytest.mark.parametrize(("kind", "findings"), [
    ("bleed", ImagingFindings()), ("perfusion", ImagingFindings(core_volume_ml=12.0)),
    ("ischemic", ImagingFindings(bleed_volume_ml=3.0))])
def test_a_missing_value_gives_no_card(kind: CardKind, findings: ImagingFindings) -> None:
    assert findings_card(kind, findings, "TotalSegmentator cerebral_bleed") is None


@pytest.mark.parametrize("model", sorted(CREDITS))
def test_each_model_keeps_its_credit_line(model: str) -> None:
    card = findings_card("bleed", ImagingFindings(bleed_volume_ml=1.0), model)
    assert card is not None and card.credits == [CREDITS[model]]


def test_the_wire_shape_matches_the_contract() -> None:
    card = findings_card("bleed", ImagingFindings(bleed_volume_ml=2.0), "BLAST-CT")
    assert card is not None
    assert card.model_dump(by_alias=True) == {
        "template": "ct-bleed-1", "title": "Shri AI Stroke Pathway: CT bleed",
        "lines": [{"measure": "bleed-volume", "label": "Bleed volume", "valueMl": 2.0,
                   "text": "Bleed volume: 2.0 mL"}],
        "largeVesselOcclusion": "not-assessed", "limits": list(TEMPLATES["bleed"].limits),
        "credits": ["Bleed segmentation: BLAST-CT, open source"]}


def test_every_name_a_result_can_carry_has_a_credit_line() -> None:
    from ..imaging_jobs import MODEL_NAMES, PACKAGE_NAMES  # noqa: PLC0415

    assert set(MODEL_NAMES.values()) | set(PACKAGE_NAMES.values()) <= set(CREDITS)
