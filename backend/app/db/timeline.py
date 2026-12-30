"""Read-only facts about one patient for the clinician AI (and later screens): every item names
its resource type, its ID and its date, so each statement the AI makes can cite a chart item.

Rules for both helpers:
- They take the request's ``AsyncSession`` from ``tenant_db`` (as ``shri_app``) and the signed-in
  ``CurrentUser``; they never open a session, write or commit. Row security keeps every read to
  the session's clinic.
- The chart is opened through core's ``ensure_chart_access`` first: ``NotFound`` (404) for a
  patient the clinic doesn't have, ``Forbidden`` ``break-glass-required`` (403, audited by core)
  for a restricted chart (R or V) unless the user is on the care team or holds a current
  break-glass grant (D37). Reading the chart is audited by the calling operation's x-audit;
  these helpers write no audit row of their own.
- A merged chart reads as one (D103, ``fhir_store.chart_patient_ids``): the surviving patient's
  timeline includes the records of every patient merged into it.
- Never returned: entered-in-error records of any kind; drafts (an unsigned prescription, a
  refill request); results that aren't ``final``, ``amended``, ``corrected`` or ``appended``
  (the portal's set, ``gen_db_rules.PORTAL_RESULT_STATUSES``), or that belong to a report that
  isn't.
- Every kind reads the one sensitivity-label list (``app.core.sensitivity``): a visit (with its
  reasons), problem, medication, allergy, lab result (or its report), vital sign or vaccine
  that carries a label shows only to a user who may see that label on this chart
  (``labelled_records.sees_label``: the care team or a break-glass grant, D141, and never PSY,
  SUD or ETH).
- The whole chart, across all of the clinic's facilities (D138 (2)): whether the user may open
  the patient at all is the chart check's (D138 (1), core's ``ensure_chart_access``), never a
  filter here, and no record is left out because it was made at another facility. Only the
  sensitivity rules above and the chart check limit what is read (D138 (3)).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ARRAY, Boolean, String, cast, not_, select, text
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import chart_access, ensure_chart_access
from app.core.deps import CurrentUser
from app.core.errors import Forbidden
from app.db import labelled_records
from app.db.fhir_store import Coded, chart_patient_ids, problem_dates
from app.db.models import systems
from app.db.models.fhir.clinical import Condition, ConditionCategory

#: Results shown: final ones only, the portal's set (``gen_db_rules.PORTAL_RESULT_STATUSES``;
#: ``tests/test_timeline.py`` fails if they differ).
RESULT_STATUSES = ("final", "amended", "corrected", "appended")

#: Each kind of item, the permission it needs (a kind the user may not read is left out and
#: named in ``Timeline.left_out``), oldest-first order within the same moment. The names are
#: the contract's ``TimelineEntryType`` where it has one.
KINDS: dict[str, str] = {
    "encounter": "encounters:read", "problem": "problems:read", "allergy": "allergies:read",
    "medication": "medications:read", "result": "results:read", "vital": "vitals:read",
    "immunization": "timeline:read",   # no immunizations:read yet
}

#: LOINC codes for the same analyte in the same unit: a series asked for by one of them finds
#: the others. HbA1c (%): 4548-4 (Hemoglobin A1c/Hemoglobin.total in Blood), 17856-6 (the same,
#: by HPLC) and 4549-2 (by electrophoresis). Never a code in another unit (59261-8, mmol/mol).
_HBA1C = frozenset({"4548-4", "17856-6", "4549-2"})
LOINC_ALIASES: dict[str, frozenset[str]] = dict.fromkeys(_HBA1C, _HBA1C)
_ALIAS_DISPLAY = {_HBA1C: "Hemoglobin A1c/Hemoglobin.total in Blood"}

_EIE = "entered-in-error"


# ------------------------------------------------------------------------------- data types
@dataclass(frozen=True, kw_only=True)
class Visit:
    """An encounter: ``date`` its start (or when it was opened), ``end_date`` its end."""
    kind: str = "encounter"
    resource_type: str = "Encounter"
    resource_id: uuid.UUID
    date: datetime
    end_date: datetime | None
    status: str
    class_code: str  # v3 ActCode: AMB, VR …
    reasons: tuple[str, ...]  # each reason's text, else its display or code
    facility_id: uuid.UUID | None
    facility_name: str | None
    practitioner_id: uuid.UUID | None  # the primary performer (PPRF)
    practitioner_name: str | None
    entry_source: str


@dataclass(frozen=True, kw_only=True)
class Problem:
    """A problem-list Condition. ``onset`` and ``abatement`` are ``PartialDate``s as given
    (``YYYY``, ``YYYY-MM``, ``YYYY-MM-DD``); ``date`` is the onset's first day, else when it was
    recorded, and ``end_date`` the abatement's last day."""
    kind: str = "problem"
    resource_type: str = "Condition"
    resource_id: uuid.UUID
    date: datetime
    end_date: datetime | None
    code: Coded  # ICD-10-CM or SNOMED CT
    clinical_status: str | None
    verification_status: str | None
    onset: str | None
    abatement: str | None
    recorded_date: datetime | None
    encounter_id: uuid.UUID | None
    entry_source: str


@dataclass(frozen=True, kw_only=True)
class Medication:
    """A medication on the list (D28): a signed prescription (``source`` ``prescription``) or one
    the patient reported (``reported``). ``date`` is the start (``authoredOn``, else its first
    version); ``end_date`` when it became stopped, completed or cancelled, from its history,
    or None when that isn't known (recorded already stopped)."""
    kind: str = "medication"
    resource_type: str = "MedicationRequest"
    resource_id: uuid.UUID
    date: datetime
    end_date: datetime | None
    medication: Coded  # RxNorm, or text alone
    sig: str | None
    status: str
    source: str  # prescription | reported
    encounter_id: uuid.UUID | None
    entry_source: str


@dataclass(frozen=True, kw_only=True)
class Allergy:
    """An AllergyIntolerance: ``date`` when it was recorded."""
    kind: str = "allergy"
    resource_type: str = "AllergyIntolerance"
    resource_id: uuid.UUID
    date: datetime
    end_date: datetime | None = None
    code: Coded
    clinical_status: str | None
    verification_status: str | None
    criticality: str | None
    categories: tuple[str, ...]
    reactions: tuple[str, ...]  # each manifestation's text, else display or code
    onset: datetime | None
    encounter_id: uuid.UUID | None
    entry_source: str


@dataclass(frozen=True, kw_only=True)
class LabResult:
    """A laboratory Observation: ``date`` when it was collected (``effective``). ``value`` is the
    quantity, ``value_text`` a text or coded result; ``low``, ``high`` and ``range_text`` the
    reference range; ``flag`` the interpretation (H, L, N, A, HH, LL …)."""
    kind: str = "result"
    resource_type: str = "Observation"
    resource_id: uuid.UUID
    date: datetime
    end_date: datetime | None = None
    code: Coded  # LOINC
    status: str
    value: Decimal | None
    value_text: str | None
    unit: str | None
    low: Decimal | None
    high: Decimal | None
    range_text: str | None
    flag: str | None
    report_id: uuid.UUID | None  # the DiagnosticReport it was reported in
    encounter_id: uuid.UUID | None
    entry_source: str


@dataclass(frozen=True)
class VitalPart:
    """A part of a vital sign (blood pressure's systolic and diastolic)."""
    code: Coded
    value: Decimal | None
    unit: str | None


@dataclass(frozen=True, kw_only=True)
class Vital:
    """A vital-signs Observation: one value, or ``parts`` (blood pressure)."""
    kind: str = "vital"
    resource_type: str = "Observation"
    resource_id: uuid.UUID
    date: datetime
    end_date: datetime | None = None
    code: Coded  # LOINC
    value: Decimal | None
    unit: str | None
    parts: tuple[VitalPart, ...]
    encounter_id: uuid.UUID | None
    entry_source: str


@dataclass(frozen=True, kw_only=True)
class Immunization:
    """An Immunization (history only): ``date`` when it was given, else recorded."""
    kind: str = "immunization"
    resource_type: str = "Immunization"
    resource_id: uuid.UUID
    date: datetime
    end_date: datetime | None = None
    vaccine: Coded  # CVX or NDC
    status: str  # completed | not-done
    occurrence_text: str | None
    primary_source: bool | None
    encounter_id: uuid.UUID | None
    entry_source: str


TimelineItem = Visit | Problem | Medication | Allergy | LabResult | Vital | Immunization


@dataclass(frozen=True)
class Timeline:
    """The patient's items, oldest first. ``chart_patient_ids`` are the patients read (the one
    asked for and any merged into it); ``left_out`` the kinds the user may not read."""
    patient_id: uuid.UUID
    chart_patient_ids: tuple[uuid.UUID, ...]
    items: tuple[TimelineItem, ...]
    left_out: tuple[str, ...] = ()


@dataclass(frozen=True)
class LabPoint:
    """One value of a series, as ``LabResult`` gives it; ``code`` is its own LOINC code."""
    observation_id: uuid.UUID
    report_id: uuid.UUID | None
    date: datetime
    code: str
    value: Decimal | None
    value_text: str | None
    unit: str | None
    low: Decimal | None
    high: Decimal | None
    range_text: str | None
    flag: str | None
    status: str


@dataclass(frozen=True)
class LabSeries:
    """One analyte over time, oldest first. ``codes`` are the LOINC codes read (the one asked
    for and its aliases); ``display`` the newest result's name, else the alias group's."""
    patient_id: uuid.UUID
    loinc_code: str
    codes: tuple[str, ...]
    display: str | None
    points: tuple[LabPoint, ...]


# ------------------------------------------------------------------------------------ reads
_PARAMS = {"results": list(RESULT_STATUSES)}

_VISITS = text("""
SELECT e.id, e.status, e.class, e.entry_source, e.ext_facility_id AS facility_id,
       f.name AS facility_name, coalesce(e.period_start, e.created_at) AS started_at,
       e.period_end, rp.practitioner_id, rp.name AS practitioner_name,
       ARRAY(SELECT coalesce(r.reason_code_text, r.reason_code_display, r.reason_code_code)
               FROM clinical.encounter_reason r WHERE r.encounter_id = e.id
                AND coalesce(r.reason_code_text, r.reason_code_display, r.reason_code_code)
                    IS NOT NULL
              ORDER BY r.created_at, r.id) AS reasons
FROM clinical.encounter e
LEFT JOIN admin.facility f ON f.id = e.ext_facility_id
LEFT JOIN LATERAL (
  SELECT p.individual_practitioner_id AS practitioner_id,
         (SELECT nullif(btrim(concat_ws(' ', array_to_string(n.prefix, ' '),
                                        array_to_string(n.given, ' '), n.family,
                                        array_to_string(n.suffix, ' '))), '')
            FROM clinical.human_name n WHERE n.practitioner_id = p.individual_practitioner_id
           ORDER BY (n.use = 'official') DESC, n.created_at, n.id LIMIT 1) AS name
    FROM clinical.encounter_participant p
   WHERE p.encounter_id = e.id AND p.type_code = 'PPRF'
     AND p.individual_practitioner_id IS NOT NULL
   ORDER BY p.created_at, p.id LIMIT 1) rp ON true
WHERE e.subject_patient_id = ANY(:patients) AND e.status <> 'entered-in-error'
  AND NOT (e.meta_security && CAST(:hidden AS varchar[]))
""")

# On the list (D28): reported (intent plan) or prescribed and signed here (intent order); never
# a draft, a refill request (intent proposal) or entered-in-error. The stop date is the first
# version with the final status, when an earlier version had another one.
_MEDICATIONS = text("""
SELECT m.id, m.intent, m.status, m.encounter_id, m.entry_source,
       m.medication_codeable_concept_system AS system, m.medication_codeable_concept_code AS code,
       m.medication_codeable_concept_display AS display,
       m.medication_codeable_concept_text AS text,
       (SELECT d.text FROM clinical.dosage d WHERE d.medication_request_id = m.id
         ORDER BY d.sequence NULLS LAST, d.id LIMIT 1) AS sig,
       coalesce(m.authored_on, m.ext_signed_at,
                (SELECT min(h.recorded_at) FROM clinical.fhir_resource_history h
                  WHERE h.resource_type = 'MedicationRequest' AND h.resource_id = m.id),
                m.created_at) AS started_at,
       CASE WHEN m.status IN ('stopped', 'completed', 'cancelled') THEN
         (SELECT min(h.recorded_at) FROM clinical.fhir_resource_history h
           WHERE h.resource_type = 'MedicationRequest' AND h.resource_id = m.id
             AND h.snapshot ->> 'status' = m.status
             AND EXISTS (SELECT 1 FROM clinical.fhir_resource_history b
                          WHERE b.resource_type = 'MedicationRequest' AND b.resource_id = m.id
                            AND b.version_id < h.version_id
                            AND b.snapshot ->> 'status' <> m.status)) END AS stopped_at
FROM clinical.medication_request m
WHERE m.subject_patient_id = ANY(:patients) AND m.status NOT IN ('draft', 'entered-in-error')
  AND ((m.intent = 'plan' AND m.reported_boolean)
       OR (m.intent = 'order' AND m.ext_signed_at IS NOT NULL))
  AND NOT (m.meta_security && CAST(:hidden AS varchar[]))
""")

_ALLERGIES = text("""
SELECT a.id, a.code_system, a.code_code, a.code_display, a.code_text, a.clinical_status,
       a.verification_status, a.criticality, a.category, a.onset_date_time, a.encounter_id,
       a.entry_source, coalesce(a.recorded_date, a.created_at) AS recorded_at,
       ARRAY(SELECT coalesce(m.manifestation_text, m.manifestation_display, m.manifestation_code)
               FROM clinical.allergy_intolerance_reaction r
               JOIN clinical.allergy_reaction_manifestation m ON m.reaction_id = r.id
              WHERE r.allergy_intolerance_id = a.id
              ORDER BY r.created_at, r.id, m.created_at, m.id) AS reactions
FROM clinical.allergy_intolerance a
WHERE a.patient_id = ANY(:patients)
  AND a.verification_status IS DISTINCT FROM 'entered-in-error'
  AND NOT (a.meta_security && CAST(:hidden AS varchar[]))
""")

# A result is shown when it and every report it is in are final (RESULT_STATUSES) and unlabelled.
_LABS = text("""
SELECT o.id, o.status, o.encounter_id, o.entry_source, o.code_system, o.code_code,
       o.code_display, o.code_text,
       coalesce(o.effective_date_time, o.effective_period_start, o.effective_instant) AS at,
       o.value_quantity_value AS value, o.value_quantity_unit AS unit,
       coalesce(o.value_string, o.value_codeable_concept_text, o.value_codeable_concept_display)
         AS value_text,
       rr.low_value, rr.high_value, rr.text AS range_text,
       (SELECT i.interpretation_code FROM clinical.observation_interpretation i
         WHERE i.observation_id = o.id ORDER BY i.id LIMIT 1) AS flag,
       (SELECT l.diagnostic_report_id FROM clinical.diagnostic_report_result l
         WHERE l.observation_id = o.id ORDER BY l.created_at, l.id LIMIT 1) AS report_id
FROM clinical.observation o
LEFT JOIN LATERAL (SELECT x.low_value, x.high_value, x.text
                     FROM clinical.observation_reference_range x
                    WHERE x.observation_id = o.id ORDER BY x.id LIMIT 1) rr ON true
WHERE o.subject_patient_id = ANY(:patients) AND o.status = ANY(CAST(:results AS text[]))
  AND NOT (o.meta_security && CAST(:hidden AS varchar[]))
  AND EXISTS (SELECT 1 FROM clinical.observation_category k
               WHERE k.observation_id = o.id AND k.category_code = 'laboratory')
  AND NOT EXISTS (SELECT 1 FROM clinical.diagnostic_report_result l
                    JOIN clinical.diagnostic_report r ON r.id = l.diagnostic_report_id
                   WHERE l.observation_id = o.id
                     AND (r.status <> ALL(CAST(:results AS text[]))
                          OR r.meta_security && CAST(:hidden AS varchar[])))
  AND (CAST(:codes AS text[]) IS NULL
       OR (o.code_system = :loinc AND o.code_code = ANY(CAST(:codes AS text[]))))
  AND (CAST(:since AS timestamptz) IS NULL
       OR coalesce(o.effective_date_time, o.effective_period_start, o.effective_instant)
          >= CAST(:since AS timestamptz))
""")

_VITALS = text("""
SELECT o.id, o.encounter_id, o.entry_source, o.code_system, o.code_code, o.code_display,
       o.code_text, coalesce(o.effective_date_time, o.effective_period_start,
                             o.effective_instant) AS at,
       o.value_quantity_value AS value, o.value_quantity_unit AS unit
FROM clinical.observation o
WHERE o.subject_patient_id = ANY(:patients) AND o.status = ANY(CAST(:results AS text[]))
  AND NOT (o.meta_security && CAST(:hidden AS varchar[]))
  AND EXISTS (SELECT 1 FROM clinical.observation_category k
               WHERE k.observation_id = o.id AND k.category_code = 'vital-signs')
""")
_VITAL_PARTS = text("""
SELECT c.observation_id, c.code_system, c.code_code, c.code_display, c.code_text,
       c.value_quantity_value AS value, c.value_quantity_unit AS unit
FROM clinical.observation_component c
WHERE c.observation_id = ANY(CAST(:ids AS uuid[]))
ORDER BY c.observation_id, c.sequence, c.id
""")

_IMMUNIZATIONS = text("""
SELECT i.id, i.status, i.vaccine_code_system, i.vaccine_code_code, i.vaccine_code_display,
       i.vaccine_code_text, i.occurrence_string, i.primary_source, i.encounter_id,
       i.entry_source, coalesce(i.occurrence_date_time, i.recorded, i.created_at) AS at
FROM clinical.immunization i
WHERE i.patient_id = ANY(:patients) AND i.status <> 'entered-in-error'
  AND NOT (i.meta_security && CAST(:hidden AS varchar[]))
""")


# The labels on the chart's records the timeline reads: visits, problems and diagnoses,
# medications, allergies, observations (results and vitals) and their reports, and vaccines.
_CHART_LABELS = text("""
SELECT s.label FROM clinical.encounter x, unnest(x.meta_security) AS s(label)
 WHERE x.subject_patient_id = ANY(:patients)
UNION SELECT s.label FROM clinical.condition x, unnest(x.meta_security) AS s(label)
 WHERE x.subject_patient_id = ANY(:patients)
UNION SELECT s.label FROM clinical.medication_request x, unnest(x.meta_security) AS s(label)
 WHERE x.subject_patient_id = ANY(:patients)
UNION SELECT s.label FROM clinical.allergy_intolerance x, unnest(x.meta_security) AS s(label)
 WHERE x.patient_id = ANY(:patients)
UNION SELECT s.label FROM clinical.observation x, unnest(x.meta_security) AS s(label)
 WHERE x.subject_patient_id = ANY(:patients)
UNION SELECT s.label FROM clinical.diagnostic_report x, unnest(x.meta_security) AS s(label)
 WHERE x.subject_patient_id = ANY(:patients)
UNION SELECT s.label FROM clinical.immunization x, unnest(x.meta_security) AS s(label)
 WHERE x.patient_id = ANY(:patients)
""")


async def open_chart(db: AsyncSession, user: CurrentUser, patient_id: uuid.UUID
                     ) -> list[uuid.UUID]:
    """Core's chart check for the patient (404 unknown, 403 ``break-glass-required``,
    audited), then the patients its chart presents (D103). Any of them still restricted to
    this user is refused as well, through the same check."""
    await ensure_chart_access(db, user, patient_id)
    ids = await chart_patient_ids(db, patient_id)
    for other in ids:
        if other != patient_id and not (await chart_access(db, user, other)).allowed:
            await ensure_chart_access(db, user, other)
    return ids


async def patient_timeline(db: AsyncSession, patient_id: uuid.UUID, *, user: CurrentUser,
                           since: datetime | date | None = None,
                           until: datetime | date | None = None) -> Timeline:
    """The patient's visits, problems, medications, allergies, lab results, vitals and
    immunizations, oldest first, each with its resource type, ID and dates.

    ``since`` and ``until`` (a ``date`` is its midnight UTC; ``until`` is exclusive) keep the
    items that began before ``until`` and had not ended before ``since``. A problem, allergy or
    medication with no end date counts as ongoing. Kinds the user may not read (``KINDS``) are
    left out and named in ``left_out``."""
    ids = await open_chart(db, user, patient_id)
    params = {**_PARAMS, "patients": ids, "hidden": await _hidden(db, user, patient_id, ids)}
    readers = {"encounter": _visits, "problem": _problems, "medication": _medications,
               "allergy": _allergies, "result": _labs, "vital": _vitals,
               "immunization": _immunizations}
    items: list[TimelineItem] = []
    left_out = []
    for kind, permission in KINDS.items():
        if not user.can(permission):
            left_out.append(kind)
            continue
        items.extend(await readers[kind](db, params))
    start, end = _moment(since), _moment(until)
    order = list(KINDS)
    kept = sorted((i for i in items if _in_window(i, start, end)),
                  key=lambda i: (i.date, order.index(i.kind), str(i.resource_id)))
    return Timeline(patient_id, tuple(ids), tuple(kept), tuple(left_out))


async def lab_series(db: AsyncSession, patient_id: uuid.UUID, loinc_code: str, *,
                     user: CurrentUser, since: datetime | date | None = None) -> LabSeries:
    """One analyte's results over time, oldest first, under the timeline's rules, for the LOINC
    code and its aliases (``LOINC_ALIASES``). ``Forbidden`` without ``results:read``."""
    if not user.can(KINDS["result"]):
        raise Forbidden()
    ids = await open_chart(db, user, patient_id)
    codes = LOINC_ALIASES.get(loinc_code, frozenset({loinc_code}))
    hidden = await _hidden(db, user, patient_id, ids)
    rows = await _lab_rows(db, {**_PARAMS, "patients": ids, "hidden": hidden},
                           codes=sorted(codes), since=_moment(since))
    points = tuple(LabPoint(r["id"], r["report_id"], r["at"], r["code_code"], r["value"],
                            r["value_text"], r["unit"], r["low_value"], r["high_value"],
                            r["range_text"], r["flag"], r["status"]) for r in rows)
    newest = next((r["code_display"] or r["code_text"] for r in reversed(rows)
                   if r["code_display"] or r["code_text"]), None)
    return LabSeries(patient_id, loinc_code, tuple(sorted(codes)),
                     newest or _ALIAS_DISPLAY.get(codes), points)


async def _hidden(db: AsyncSession, user: CurrentUser, patient_id: uuid.UUID,
                  ids: list[uuid.UUID]) -> list[str]:
    """The labels that keep a record off the timeline for this user: every sensitivity label,
    but those on the chart's records that ``labelled_records.sees_label`` opens to them."""
    found = (await db.execute(_CHART_LABELS, {"patients": ids})).scalars().all()
    return list(await labelled_records.hidden_labels(db, user, patient_id, found))


# ---------------------------------------------------------------------------------- per kind
async def _visits(db: AsyncSession, params: Mapping[str, Any]) -> list[TimelineItem]:
    rows = (await db.execute(_VISITS, params)).mappings().all()
    return [Visit(resource_id=r["id"], date=r["started_at"], end_date=r["period_end"],
                  status=r["status"], class_code=r["class"], reasons=tuple(r["reasons"]),
                  facility_id=r["facility_id"], facility_name=r["facility_name"],
                  practitioner_id=r["practitioner_id"],
                  practitioner_name=r["practitioner_name"], entry_source=r["entry_source"])
            for r in rows]


async def _problems(db: AsyncSession, params: Mapping[str, Any]) -> list[TimelineItem]:
    hidden = cast(array(list(params["hidden"])), ARRAY(String))
    found = (await db.execute(select(Condition).where(
        Condition.subject_patient_id.in_(params["patients"]),
        Condition.verification_status.is_distinct_from(_EIE),
        not_(Condition.meta_security.op("&&", return_type=Boolean)(hidden)),
        Condition.id.in_(select(ConditionCategory.condition_id).where(
            ConditionCategory.category_code == "problem-list-item"))))).scalars().all()
    items: list[TimelineItem] = []
    for c in found:
        onset, abatement = problem_dates(c)
        began = c.onset_date_time or c.onset_period_start or c.recorded_date or c.created_at
        items.append(Problem(
            resource_id=c.id, date=began,
            end_date=c.abatement_date_time or c.abatement_period_end,
            code=Coded(c.code_system, c.code_code, c.code_display, c.code_text),
            clinical_status=c.clinical_status, verification_status=c.verification_status,
            onset=onset, abatement=abatement, recorded_date=c.recorded_date,
            encounter_id=c.encounter_id, entry_source=c.entry_source))
    return items


async def _medications(db: AsyncSession, params: Mapping[str, Any]) -> list[TimelineItem]:
    rows = (await db.execute(_MEDICATIONS, params)).mappings().all()
    return [Medication(resource_id=r["id"], date=r["started_at"], end_date=r["stopped_at"],
                       medication=Coded(r["system"], r["code"], r["display"], r["text"]),
                       sig=r["sig"], status=r["status"],
                       source="reported" if r["intent"] == "plan" else "prescription",
                       encounter_id=r["encounter_id"], entry_source=r["entry_source"])
            for r in rows]


async def _allergies(db: AsyncSession, params: Mapping[str, Any]) -> list[TimelineItem]:
    rows = (await db.execute(_ALLERGIES, params)).mappings().all()
    return [Allergy(resource_id=r["id"], date=r["recorded_at"],
                    code=Coded(r["code_system"], r["code_code"], r["code_display"],
                               r["code_text"]),
                    clinical_status=r["clinical_status"],
                    verification_status=r["verification_status"],
                    criticality=r["criticality"], categories=tuple(r["category"] or ()),
                    reactions=tuple(x for x in r["reactions"] if x), onset=r["onset_date_time"],
                    encounter_id=r["encounter_id"], entry_source=r["entry_source"])
            for r in rows]


async def _lab_rows(db: AsyncSession, params: Mapping[str, Any], *,
                    codes: Sequence[str] | None = None, since: datetime | None = None
                    ) -> list[dict[str, Any]]:
    rows = [dict(r) for r in (await db.execute(_LABS, {
        **params, "codes": codes, "loinc": systems.LOINC, "since": since})).mappings()]
    return sorted(rows, key=lambda r: (r["at"], str(r["id"])))


async def _labs(db: AsyncSession, params: Mapping[str, Any]) -> list[TimelineItem]:
    return [LabResult(resource_id=r["id"], date=r["at"],
                      code=Coded(r["code_system"], r["code_code"], r["code_display"],
                                 r["code_text"]),
                      status=r["status"], value=r["value"], value_text=r["value_text"],
                      unit=r["unit"], low=r["low_value"], high=r["high_value"],
                      range_text=r["range_text"], flag=r["flag"], report_id=r["report_id"],
                      encounter_id=r["encounter_id"], entry_source=r["entry_source"])
            for r in await _lab_rows(db, params)]


async def _vitals(db: AsyncSession, params: Mapping[str, Any]) -> list[TimelineItem]:
    rows = (await db.execute(_VITALS, params)).mappings().all()
    parts: dict[uuid.UUID, list[VitalPart]] = {}
    if rows:
        for p in (await db.execute(_VITAL_PARTS, {"ids": [r["id"] for r in rows]})).mappings():
            parts.setdefault(p["observation_id"], []).append(VitalPart(
                Coded(p["code_system"], p["code_code"], p["code_display"], p["code_text"]),
                p["value"], p["unit"]))
    return [Vital(resource_id=r["id"], date=r["at"],
                  code=Coded(r["code_system"], r["code_code"], r["code_display"],
                             r["code_text"]),
                  value=r["value"], unit=r["unit"], parts=tuple(parts.get(r["id"], ())),
                  encounter_id=r["encounter_id"], entry_source=r["entry_source"])
            for r in rows]


async def _immunizations(db: AsyncSession, params: Mapping[str, Any]) -> list[TimelineItem]:
    rows = (await db.execute(_IMMUNIZATIONS, params)).mappings().all()
    return [Immunization(resource_id=r["id"], date=r["at"],
                         vaccine=Coded(r["vaccine_code_system"], r["vaccine_code_code"],
                                       r["vaccine_code_display"], r["vaccine_code_text"]),
                         status=r["status"], occurrence_text=r["occurrence_string"],
                         primary_source=r["primary_source"], encounter_id=r["encounter_id"],
                         entry_source=r["entry_source"])
            for r in rows]


# ---------------------------------------------------------------------------------- the window
_ONGOING = ("problem", "allergy", "medication")


def _moment(value: datetime | date | None) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return datetime(value.year, value.month, value.day, tzinfo=UTC)


def _in_window(item: TimelineItem, since: datetime | None, until: datetime | None) -> bool:
    if until is not None and item.date >= until:
        return False
    if since is None:
        return True
    if item.end_date is None:
        return item.kind in _ONGOING or item.date >= since
    return item.end_date >= since
