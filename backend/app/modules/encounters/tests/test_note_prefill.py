"""The smart H&P (#635 W14): a new note's history sections start from the chart, by fixed rules.

The line rules on their own, then createNote with in-memory fakes (notes_fakes.py): a success, a
permission-denied test and the rules the service owns (only with the flag and a template, only
empty sections, filled ones marked imported). The live database's run is test_notes_live.py's.
Synthetic data only."""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace as NS
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.deps import DEV_USERS

from .. import api, note_prefill, notes_api, notes_service
from ..note_prefill import ChartParts, section_texts
from ..notes_service import TemplateIn
from .fakes import DOCTOR, World
from .notes_fakes import TEMPLATE, FakeClinicalStore, FakeNoteRepository, NotesWorld

API = "/api/v1"
Client = Callable[[str], TestClient]


def concept(display: str, code: str | None = None, text: str | None = None) -> NS:
    return NS(text=text, codings=[NS(code=code, display=display)])


DIABETES = NS(code=concept("Type 2 diabetes mellitus", "E11.9"), clinical_status="active",
              verification_status="confirmed", onset_date="2019")
OLD_FRACTURE = NS(code=concept("Fracture of radius", "S52.5"), clinical_status="resolved",
                  verification_status="confirmed", onset_date="2001")
WRONG = NS(code=concept("Asthma", "J45"), clinical_status="active",
           verification_status="entered-in-error", onset_date=None)
APPENDIX = NS(code=concept("Appendectomy"), status="completed", performed_date="2010",
              body_site=None)
MOTHER = NS(relationship=concept("Mother"), status="completed", deceased=True,
            conditions=[NS(code=concept("Breast cancer"), onset_age=52)])
FATHER = NS(relationship=concept("Father"), status="health-unknown", deceased=None,
            conditions=None)
SMOKING = NS(code=concept("Tobacco smoking status"), status="final", effective_date="2026-11",
             value=NS(codeable_concept=concept("Never smoker"), quantity=None, text=None))
DRINKS = NS(code=concept("Alcoholic drinks per week"), status="final", effective_date=None,
            value=NS(codeable_concept=None, quantity=NS(value=2, unit="/wk", code=None),
                     text=None))
METFORMIN = NS(medication=concept("Metformin 500 mg oral tablet"), status="active",
               dosage_text="1 tablet twice daily")
STOPPED = NS(medication=concept("Lisinopril 10 mg oral tablet"), status="stopped",
             dosage_text=None)
PENICILLIN = NS(code=concept("Penicillin G", "7980"), clinical_status="active",
                verification_status="confirmed", criticality="high",
                reactions=[NS(manifestations=[concept("Hives")])])
REFUTED = NS(code=concept("Latex"), clinical_status="active", verification_status="refuted",
             criticality=None, reactions=None)


def test_each_part_is_one_line_per_record_by_fixed_rules() -> None:
    texts = section_texts(ChartParts(
        problems=[DIABETES, OLD_FRACTURE, WRONG], surgeries=[APPENDIX], family=[MOTHER, FATHER],
        social=[SMOKING, DRINKS], medications=[METFORMIN, STOPPED],
        allergies=[PENICILLIN, REFUTED]))
    assert texts["11348-0"] == ("Type 2 diabetes mellitus (E11.9), since 2019\n"
                                "Surgery: Appendectomy, 2010")
    assert texts["10157-6"] == ("Mother: Breast cancer (onset age 52), deceased\n"
                                "Father: health unknown")
    assert texts["29762-2"] == ("Tobacco smoking status: Never smoker (2026-11)\n"
                                "Alcoholic drinks per week: 2 /wk")
    assert texts["10160-0"] == "Metformin 500 mg oral tablet, 1 tablet twice daily"
    assert texts["48765-2"] == texts["10155-0"] == "Penicillin G: Hives (high criticality)"


def test_a_part_not_read_or_empty_fills_nothing() -> None:
    assert section_texts(ChartParts()) == {}
    assert section_texts(ChartParts(problems=[], allergies=[REFUTED], medications=[STOPPED])) == {}
    assert section_texts(ChartParts(surgeries=[APPENDIX])) == {
        "11348-0": "Surgery: Appendectomy, 2010"}


def test_labelled_records_are_left_out() -> None:
    a, b = NS(id=uuid4(), **vars(DIABETES)), NS(id=uuid4(), **vars(PENICILLIN))
    c = NS(id=uuid4(), **vars(METFORMIN))
    parts = ChartParts(problems=[a], allergies=[b], medications=[c])
    assert set(note_prefill.ids(parts)) == {a.id, b.id, c.id}
    kept = note_prefill.without(parts, {a.id, c.id})
    assert kept.problems == [] and kept.allergies == [b] and kept.medications == []
    assert kept.family is None and note_prefill.without(parts, set()) is parts
    assert section_texts(kept) == {"48765-2": "Penicillin G: Hives (high criticality)",
                                   "10155-0": "Penicillin G: Hives (high criticality)"}


HP_SECTIONS = ((1, "10154-3", "Chief complaint", None),
               (2, "11348-0", "Past medical history", None),
               (3, "10160-0", "Medications", None),
               (4, "48765-2", "Allergies", None),
               (5, "29762-2", "Social history", "Lives alone."))


@pytest.fixture
def notes(world: World, fake_app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> NotesWorld:
    w = NotesWorld(world, practitioners={DEV_USERS["md"].id: DOCTOR})
    fake_app.dependency_overrides[api.fhir_store] = lambda: FakeClinicalStore(w)
    fake_app.dependency_overrides[notes_api.note_repository] = lambda: FakeNoteRepository(w)

    async def publish(db: Any, kind: str, subject: str, *args: Any, **kw: Any) -> None:
        return None

    monkeypatch.setattr(notes_service, "publish", publish)
    return w


@pytest.fixture
def hp(notes: NotesWorld, fake_app: FastAPI) -> list[UUID]:
    """An H&P template and a chart reader that records whom it read for."""
    async def template(db: Any, template_id: UUID) -> TemplateIn | None:
        return TemplateIn(id=TEMPLATE, name="New patient visit", note_type_loinc="34117-2",
                          active=True, owner_user_id=None, sections=HP_SECTIONS) \
            if template_id == TEMPLATE else None

    read_for: list[UUID] = []

    async def history(db: Any, user: Any, patient_id: UUID) -> ChartParts:
        read_for.append(patient_id)
        return ChartParts(problems=[DIABETES], medications=[METFORMIN], allergies=[PENICILLIN],
                          social=[SMOKING])

    fake_app.dependency_overrides[notes_api.template_reader] = lambda: template
    fake_app.dependency_overrides[notes_api.chart_history] = lambda: history
    return read_for


def _create(as_user: Client, encounter: UUID, user: str = "md", **body: Any) -> Any:
    return as_user(user).post(f"{API}/encounters/{encounter}/notes",
                              json={"templateId": str(TEMPLATE), **body})


def test_an_h_and_p_starts_its_history_sections_from_the_chart(
        as_user: Client, world: World, notes: NotesWorld, hp: list[UUID]) -> None:
    encounter = world.add_encounter(status="in-progress")
    created = _create(as_user, encounter, prefillFromChart=True)
    assert created.status_code == 201, created.text
    sections = {s["code"]: s for s in created.json()["sections"]}
    assert sections["11348-0"]["text"] == "Type 2 diabetes mellitus (E11.9), since 2019"
    assert sections["10160-0"]["text"] == "Metformin 500 mg oral tablet, 1 tablet twice daily"
    assert sections["48765-2"]["text"] == "Penicillin G: Hives (high criticality)"
    for code in ("11348-0", "10160-0", "48765-2"):
        assert sections[code]["entrySource"] == "imported"
    # The template's own text wins; a section the chart has nothing for stays empty.
    assert sections["29762-2"]["text"] == "Lives alone."
    assert sections["29762-2"]["entrySource"] == "clinician"
    assert sections["10154-3"]["text"] == "" and sections["10154-3"]["entrySource"] == "clinician"
    assert hp == [world.encounters[encounter].patient_id]


def test_without_the_flag_the_chart_is_not_read(as_user: Client, world: World,
                                                notes: NotesWorld, hp: list[UUID]) -> None:
    encounter = world.add_encounter(status="in-progress")
    created = _create(as_user, encounter)
    assert created.status_code == 201, created.text
    assert all(s["entrySource"] == "clinician" and s["text"] in ("", "Lives alone.")
               for s in created.json()["sections"])
    assert hp == []


def test_the_prefill_is_refused_with_the_note(as_user: Client, world: World,
                                              notes: NotesWorld, hp: list[UUID]) -> None:
    encounter = world.add_encounter(status="in-progress")
    assert _create(as_user, encounter, "fd", prefillFromChart=True).status_code == 403
    assert hp == []
    assert note_prefill.wanted(["10154-3", "51847-2"]) is False
