"""The findings card (#635 Stage 3; contracts/openapi/modules/ai.yaml: ImagingFindingsCard).

One fixed template per model, filled only with the volumes the model measured: nothing is
inferred, ranked or summarized, and no AI writes any of it (D133, D137). Large vessel occlusion is
always "not assessed", because no angiography model exists. A result missing a volume its
template needs gets no card, so a gap is never shown as a value. Research use only."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .schemas import Out

Measure = Literal["bleed-volume", "core-volume", "at-risk-volume", "lesion-volume"]
TemplateName = Literal["ct-bleed-1", "ct-perfusion-1", "mri-ischemic-1"]
CardKind = Literal["bleed", "perfusion", "ischemic"]


class ImagingFindingsLine(Out):
    measure: Measure
    label: str
    value_ml: float
    text: str


class ImagingFindingsCard(Out):
    template: TemplateName
    title: str
    lines: list[ImagingFindingsLine]
    large_vessel_occlusion: Literal["not-assessed"] = "not-assessed"
    limits: list[str]
    credits: list[str]


@dataclass(frozen=True)
class Template:
    name: TemplateName
    title: str
    #: (measure, the findings field it reads, label), in the card's order.
    lines: tuple[tuple[Measure, str, str], ...]
    limits: tuple[str, ...]


NOT_YET_VALIDATED = "Not yet checked against expert outlines on our own validation cases."

#: Provisional wording (Vimal to confirm, #717); any change to a template is a new version.
TEMPLATES: dict[CardKind, Template] = {
    "bleed": Template(
        "ct-bleed-1", "Shri AI Stroke Pathway: CT bleed",
        (("bleed-volume", "bleed_volume_ml", "Bleed volume"),),
        # W12: good on solid bleeds, poor on thin, spread-out ones.
        ("Thin or spread-out bleeds, such as subarachnoid bleeds, may be missed or "
         "under-measured.",)),
    "perfusion": Template(
        "ct-perfusion-1", "Shri AI Stroke Pathway: CT perfusion",
        (("core-volume", "core_volume_ml", "Core volume"),
         ("at-risk-volume", "at_risk_volume_ml", "At-risk volume")),
        (NOT_YET_VALIDATED,)),
    "ischemic": Template(
        "mri-ischemic-1", "Shri AI Stroke Pathway: MRI ischemic lesion",
        (("lesion-volume", "lesion_volume_ml", "Lesion volume"),),
        (NOT_YET_VALIDATED,)),
}

#: The credit line shown with each model's output (``model.name``, as MODEL_NAMES gives it).
CREDITS = {
    "TotalSegmentator cerebral_bleed": "Bleed segmentation: TotalSegmentator, open source",
    "BLAST-CT": "Bleed segmentation: BLAST-CT, open source",
    "PyPeT": "Perfusion maps: PyPeT, open source",
    "Shri AI perfusion (oSVD)": "Perfusion maps: Shri AI's own deconvolution (oSVD), open source",
    "DeepISLES": "Lesion segmentation powered by DeepISLES, open source",
}


def findings_card(kind: CardKind, findings: object, model_name: str | None
                  ) -> ImagingFindingsCard | None:
    """The card for a succeeded result's findings, or None when a volume the template needs is
    missing (never a guessed or zero value in its place)."""
    template = TEMPLATES[kind]
    lines = []
    for measure, field, label in template.lines:
        value = getattr(findings, field, None)
        if value is None:
            return None
        lines.append(ImagingFindingsLine(measure=measure, label=label, value_ml=value,
                                         text=f"{label}: {value:.1f} mL"))
    credit = CREDITS.get(model_name or "")
    return ImagingFindingsCard(template=template.name, title=template.title, lines=lines,
                               limits=list(template.limits),
                               credits=[credit] if credit else [])
