"""The smart H&P (#635 W14): a new note's history sections start from the chart.

With ``prefillFromChart``, ``createNote`` fills the template's history sections from what the
chart already holds, **by fixed rules, never AI**, one line per record:

- past medical history (LOINC 11348-0): the problem list, then surgical history;
- family history (10157-6); social history (29762-2);
- medications (10160-0): the active medication list; allergies (48765-2 or 10155-0): the active
  allergies.

Each part is read through its own module's service as the clinician (``ChartHistory``, built in
``notes_api``), only with its read permission and under the chart rules (D37, D138); a part the
clinician may not read, or with nothing recorded, leaves its section as the template has it.
Entered-in-error, refuted and inactive entries are never used, nor a record labelled to stay off
the timeline (PSY, D86), whose label a note's text would lose. Only sections whose template text is
empty are filled, and a filled section is stored ``imported``: ordinary draft text that the
clinician edits and signs. Nothing here logs.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser

PAST_MEDICAL = "11348-0"
FAMILY = "10157-6"
SOCIAL = "29762-2"
MEDICATIONS = "10160-0"
ALLERGIES = ("48765-2", "10155-0")
#: Every section code the prefill can fill.
SECTIONS = frozenset((PAST_MEDICAL, FAMILY, SOCIAL, MEDICATIONS, *ALLERGIES))
#: At most this many records per part (the same bound as the AI's chart context).
LIMIT = 50


@dataclass(frozen=True)
class ChartParts:
    """What the clinician may read of each part; ``None`` for a part they may not read."""
    problems: Sequence[Any] | None = None
    surgeries: Sequence[Any] | None = None
    family: Sequence[Any] | None = None
    social: Sequence[Any] | None = None
    medications: Sequence[Any] | None = None
    allergies: Sequence[Any] | None = None


#: Reads the parts for one patient as the clinician (notes_api).
ChartHistory = Callable[[AsyncSession, CurrentUser, UUID], Awaitable[ChartParts]]


def label(concept: Any) -> str | None:
    """A coded concept's name: its text, else its first coding's display."""
    if concept is None:
        return None
    if getattr(concept, "text", None):
        return str(concept.text)
    for coding in getattr(concept, "codings", None) or []:
        if getattr(coding, "display", None):
            return str(coding.display)
    return None


def _code(concept: Any) -> str | None:
    return next((c.code for c in getattr(concept, "codings", None) or [] if c.code), None)


def problem_lines(found: Sequence[Any]) -> list[str]:
    """Problems still current (active, recurrence, relapse, or no status), with code and onset;
    resolved and inactive ones are history and stay on the problem list, not in the H&P."""
    lines = []
    for p in found:
        if p.verification_status in ("entered-in-error", "refuted"):
            continue
        if p.clinical_status not in (None, "active", "recurrence", "relapse"):
            continue
        name = label(p.code)
        if name is None:
            continue
        code = _code(p.code)
        line = f"{name} ({code})" if code and code not in name else name
        if p.onset_date:
            line += f", since {p.onset_date}"
        lines.append(line)
    return lines


def surgery_lines(found: Sequence[Any]) -> list[str]:
    lines = []
    for s in found:
        name = label(s.code)
        if s.status == "entered-in-error" or name is None:
            continue
        site = label(s.body_site)
        lines.append(f"Surgery: {name}{f', {site}' if site else ''}, {s.performed_date}")
    return lines


def family_lines(found: Sequence[Any]) -> list[str]:
    lines = []
    for f in found:
        who = label(f.relationship)
        if f.status == "entered-in-error" or who is None:
            continue
        if f.status == "health-unknown":
            lines.append(f"{who}: health unknown")
            continue
        conditions = []
        for c in f.conditions or []:
            name = label(c.code)
            if name is None:
                continue
            conditions.append(f"{name} (onset age {c.onset_age})" if c.onset_age is not None
                              else name)
        said = "; ".join(conditions) if conditions else "no conditions recorded"
        lines.append(f"{who}: {said}{', deceased' if f.deceased else ''}")
    return lines


def _value(v: Any) -> str | None:
    if v is None:
        return None
    if getattr(v, "codeable_concept", None) is not None:
        return label(v.codeable_concept)
    q = getattr(v, "quantity", None)
    if q is not None and getattr(q, "value", None) is not None:
        unit = getattr(q, "unit", None) or getattr(q, "code", None) or ""
        return f"{q.value} {unit}".strip()
    return getattr(v, "text", None)


def social_lines(found: Sequence[Any]) -> list[str]:
    lines = []
    for s in found:
        name, value = label(s.code), _value(s.value)
        if s.status == "entered-in-error" or name is None or value is None:
            continue
        lines.append(f"{name}: {value}{f' ({s.effective_date})' if s.effective_date else ''}")
    return lines


def medication_lines(found: Sequence[Any]) -> list[str]:
    lines = []
    for m in found:
        name = label(m.medication)
        if m.status != "active" or name is None:
            continue
        lines.append(f"{name}, {m.dosage_text}" if m.dosage_text else name)
    return lines


def allergy_lines(found: Sequence[Any]) -> list[str]:
    lines = []
    for a in found:
        name = label(a.code)
        if a.verification_status in ("entered-in-error", "refuted") or a.clinical_status not in (
                None, "active") or name is None:
            continue
        reactions = sorted({r for x in getattr(a, "reactions", None) or []
                            for r in (label(m) for m in getattr(x, "manifestations", None) or [])
                            if r})
        line = f"{name}: {', '.join(reactions)}" if reactions else name
        lines.append(f"{line} ({a.criticality} criticality)" if a.criticality else line)
    return lines


def section_texts(parts: ChartParts) -> dict[str, str]:
    """The text for each section code the chart has something for: one line per record."""
    texts: dict[str, list[str]] = {}
    if parts.problems is not None or parts.surgeries is not None:
        texts[PAST_MEDICAL] = (problem_lines(parts.problems or ())
                               + surgery_lines(parts.surgeries or ()))
    if parts.family is not None:
        texts[FAMILY] = family_lines(parts.family)
    if parts.social is not None:
        texts[SOCIAL] = social_lines(parts.social)
    if parts.medications is not None:
        texts[MEDICATIONS] = medication_lines(parts.medications)
    if parts.allergies is not None:
        for code in ALLERGIES:
            texts[code] = allergy_lines(parts.allergies)
    return {code: "\n".join(lines) for code, lines in texts.items() if lines}


_PARTS = ("problems", "surgeries", "family", "social", "medications", "allergies")


def ids(parts: ChartParts) -> list[UUID]:
    """Every record read, for the label check."""
    return [r.id for name in _PARTS for r in getattr(parts, name) or ()]


def without(parts: ChartParts, hidden: set[UUID]) -> ChartParts:
    """The parts without the records whose labels keep them out of a note's text."""
    if not hidden:
        return parts
    kept = {name: [r for r in found if r.id not in hidden]
            for name in _PARTS if (found := getattr(parts, name)) is not None}
    return ChartParts(**kept)


def wanted(section_codes: Sequence[str]) -> bool:
    """Whether a template has any section the prefill can fill (so the chart is read at all)."""
    return any(code in SECTIONS for code in section_codes)
