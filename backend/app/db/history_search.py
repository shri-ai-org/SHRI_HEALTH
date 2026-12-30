"""Patient search by history (D125, contract #525's ``searchPatientsByHistory``): the database
side. The API layer turns ``HistorySearchRequest`` into a ``HistoryFilter`` and calls
``search_by_history``; nothing here knows about AI, the typed text or HTTP.

The filter (every item must match, AND):
- ``conditions``: an ICD-10-CM code; with ``include_descendants`` every code under it as well
  (E11 matches E11.9 and E11.65; E11.6 matches E11.65, not E11.9). ICD-10-CM's hierarchy is
  its code prefix (``admin.concept`` has no parent links), and codes are stored with their dot,
  as FHIR writes them. ``any_of`` adds codes to the item, which then matches any one of them,
  each with ``include_descendants`` (hypertension, I10 to I16, is one item and one query); a
  match names the item's codes its records met. Only **active problem-list entries** (clinical
  status ``active``, or its kinds ``recurrence`` and ``relapse``) and **diagnoses of finished
  visits** (category ``encounter-diagnosis``, the visit ``finished``). Never a ``refuted`` or
  ``entered-in-error`` one. SNOMED CT-coded problems don't match (no map yet).
- ``medications``: an RxNorm ingredient (IN). A record matches when it is coded with that
  ingredient, or with a product or precise ingredient whose RxNorm ``ingredient`` (or
  ``precise_ingredient``, for a PIN criterion) property is it (``admin.concept_property``, the
  RxNorm loader's). A product not loaded in ``admin.concept`` matches only by its own code. Only
  the medication list (D28): a signed prescription (intent ``order``) or a reported medication
  (intent ``plan``), never a draft, refill request, cancelled or entered-in-error one.
  ``active_only``: status ``active``.
- ``labs``: a LOINC code, a laboratory result or a vital sign (BMI, 39156-5; #694), ``final``,
  ``amended`` or ``corrected`` only (the observation statuses the schema has; ``appended`` is a
  report status and is accepted on the report), and never one in a report that isn't final.
  The code is the observation's own or one of its components': systolic (8480-6) and
  diastolic (8462-4) blood pressure are the components of the blood-pressure panel (85354-9),
  so the record cited is the panel, the value compared is the component's, and with
  ``latest_only`` each patient's latest panel decides. "140/90 or more" is two searches,
  systolic 140 or more and diastolic 90 or more, joined by the caller (one filter's items are
  AND). ``date_from``/``date_to`` (the
  contract's ``from``/``to``) are the clinic's local dates (``admin.tenant.timezone``), both
  inclusive. A comparison needs ``comparator``, ``value`` and ``unit`` together; it compares
  the result's quantity, and a result given as a bound (``>60``) matches only when the bound
  guarantees the comparison. ``unit`` (UCUM, alone or with a comparison) keeps results in that
  unit (the quantity's code or unit): a result in another unit never matches.
  ``latest_only``: each patient's latest result within the window decides (a latest result in
  another unit doesn't match, even if an older one would).
- ``age_from``/``age_to`` (#577) and ``gender``: they narrow the items above and never stand
  alone (an empty filter is refused either way). Age is whole years on today's date in the
  clinic's time zone (``admin.tenant.timezone``, D40), from the chart's ``birth_date``
  (PostgreSQL's ``age()``); both bounds inclusive. ``gender`` is the chart's legal sex
  (``patient.gender``, administrative gender): ``unknown`` matches only ``unknown``. Both read
  the chart a merged record counts for.
- ``visit_reasons``: literal text (no wildcards: ``%``, ``_`` and ``\\`` are escaped) found,
  ignoring case, in a reason of one visit, at any facility of the clinic (D138 (2)), that isn't
  cancelled or entered-in-error. Each word may match a different visit. ``visit_reasons_from`` and
  ``visit_reasons_to`` (inclusive) bound the visits by their start's date in the visit
  facility's time zone (D40).

Scope, always:
- the caller's clinic, through row security on the caller's session (``tenant_db``, as
  ``shri_app``); this module opens no session, writes nothing and never commits;
- active patients only (an inactive or merged chart is never listed, as the patient search's
  default; a deceased patient who is still active is listed, as there). A merged chart reads as
  one (D103): records of a patient merged into a surviving one count for the surviving one;
- patients at the user's facilities: the patient (or one merged into it) has a visit or an
  appointment, not entered-in-error, at one of them. A user with no facility finds nobody;
- restricted charts (``R`` or ``V``, ``app.core.sensitivity``'s ``RESTRICTED_LABELS``) are left
  out of the page and of the count (D125), whoever asks, care team included;
- a record that carries a sensitivity label (``app.core.sensitivity``'s ``SENSITIVE_LABELS``;
  for a lab result, its own or its report's) matches only for a user who may see that label on
  its chart (``labelled_records.sees_label``: the care team or a break-glass grant, D141, and
  never PSY, SUD or ETH); otherwise it is left out as if it weren't there. The labels found on
  the charts that could match are read first, and the function is asked once per chart and
  label;
- ``entered-in-error`` records never match;
- every criterion reads the chart's records at every facility of the clinic (D138 (2)): only
  which patients are listed keeps to the user's facilities (D138 (4)).

Output: ``HistoryPage``: the count, one page (at most 50) of patient IDs by family name then
given name (the patient search's order), and for each patient the record IDs that met each
criterion. Audit is core's: ``HistoryPage.audit_criteria`` (codes and parameters) and
``HistoryPage.patient_ids`` are what the operation's ``phi-read`` row needs; nothing here
writes an audit row.

Values only ever travel as bind parameters. The statement is assembled from fixed fragments
(one per criterion, its parameter names numbered), never from a value.
"""

# ruff: noqa: S608
# S608: statements are joined from the fixed fragments below, with numbered bind-parameter names;
# no value is ever formatted into SQL (they all travel as parameters).
from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.sensitivity import RESTRICTED_LABELS, SENSITIVE_LABELS
from app.db import labelled_records
from app.db.models import systems

#: The contract's limits (#504: HistorySearchFilter, HistorySearchRequest).
MAX_ITEMS = 10
MAX_VISIT_REASONS = 5
MAX_PAGE = 50
#: Codes in one condition item, its ``code`` included: the contract's ``anyOf`` holds at most 12
#: (``HistorySearchCondition``), enough for a group such as hypertension's six, small enough
#: that one item stays one short array.
MAX_CONDITION_CODES = 12
#: Results that count (the observation statuses the schema has of the portal's set,
#: ``gen_db_rules.PORTAL_RESULT_STATUSES``); a report may also be ``appended``.
RESULT_STATUSES = ("final", "amended", "corrected")
REPORT_STATUSES = ("final", "amended", "corrected", "appended")
#: The observations a lab criterion reads (#694): lab results, and vital signs (BMI, and blood
#: pressure by its systolic and diastolic components).
LAB_CATEGORIES = ("laboratory", "vital-signs")
COMPARATORS = ("gt", "ge", "lt", "le", "eq")
#: Legal sex, administrative gender (``ck_patient_gender_codes``; the contract's
#: ``AdministrativeGender``).
GENDERS = ("male", "female", "other", "unknown")
MAX_AGE = 130

_ICD10CM = re.compile(r"^[A-TV-Z][0-9][0-9A-Z](\.[0-9A-Z]{1,4})?$")
_RXCUI = re.compile(r"^[0-9]{1,10}$")
_LOINC = re.compile(r"^[0-9]{1,7}-[0-9]$")
_UNIT = 32


class InvalidHistoryFilter(ValueError):
    """The filter breaks the contract's rules (the API answers 422 ``validation-failed`` or
    ``business-rule-violation``; the request validation should have caught it first)."""


# ------------------------------------------------------------------------------- the filter
@dataclass(frozen=True)
class ConditionCriterion:
    code: str                         # ICD-10-CM, with its dot: E11, E11.65
    include_descendants: bool = True
    any_of: tuple[str, ...] = ()      # or these codes, as ``code``: any one matches

    @property
    def codes(self) -> tuple[str, ...]:
        """Every code of the item, ``code`` first."""
        return (self.code, *self.any_of)


@dataclass(frozen=True)
class MedicationCriterion:
    code: str                         # RxNorm ingredient RxCUI
    active_only: bool = False


@dataclass(frozen=True)
class LabCriterion:
    code: str                         # LOINC
    comparator: str | None = None     # gt | ge | lt | le | eq, with value
    value: Decimal | None = None
    unit: str | None = None           # UCUM
    date_from: date | None = None     # the clinic's local dates, inclusive
    date_to: date | None = None
    latest_only: bool = False


@dataclass(frozen=True)
class HistoryFilter:
    conditions: tuple[ConditionCriterion, ...] = ()
    medications: tuple[MedicationCriterion, ...] = ()
    labs: tuple[LabCriterion, ...] = ()
    visit_reasons: tuple[str, ...] = ()
    visit_reasons_from: date | None = None    # the visit facility's local dates (D40)
    visit_reasons_to: date | None = None
    age_from: int | None = None               # whole years on the clinic's date (#577)
    age_to: int | None = None
    gender: str | None = None                 # GENDERS

    def criteria(self) -> list[tuple[str, Any]]:
        """Each item with its key, ``conditions[0]`` and so on, in the filter's order."""
        out: list[tuple[str, Any]] = []
        for kind in ("conditions", "medications", "labs", "visit_reasons"):
            out.extend((f"{kind}[{i}]", item) for i, item in enumerate(getattr(self, kind)))
        return out


# ------------------------------------------------------------------------------- the result
@dataclass(frozen=True)
class Match:
    """The records that met one criterion for one patient (``criterion`` as
    ``HistoryFilter.criteria`` names it)."""
    criterion: str
    resource_type: str                # Condition | MedicationRequest | Observation | Encounter
    resource_ids: tuple[uuid.UUID, ...]
    codes: tuple[str, ...] = ()       # a condition item's codes its records met, in its order


@dataclass(frozen=True)
class HistoryHit:
    patient_id: uuid.UUID
    matches: tuple[Match, ...]


@dataclass(frozen=True)
class HistoryPage:
    count: int                        # every match, restricted charts left out
    items: tuple[HistoryHit, ...]     # by family name, then given name
    offset: int
    limit: int
    audit_criteria: dict[str, Any] = field(default_factory=dict)

    @property
    def patient_ids(self) -> tuple[uuid.UUID, ...]:
        return tuple(h.patient_id for h in self.items)

    @property
    def next_offset(self) -> int | None:
        """The next page's offset, or None on the last page (the API's ``nextCursor``)."""
        following = self.offset + self.limit
        return following if following < self.count else None


@dataclass(frozen=True)
class UnknownCode:
    kind: str                         # condition | medication | lab
    code: str


# -------------------------------------------------------------------------------- validation
def validate(f: HistoryFilter) -> None:
    """The contract's rules, again (defence in depth): ``InvalidHistoryFilter`` otherwise."""
    if not (f.conditions or f.medications or f.labs or f.visit_reasons):
        raise InvalidHistoryFilter("the filter is empty")
    for kind in ("conditions", "medications", "labs"):
        if len(getattr(f, kind)) > MAX_ITEMS:
            raise InvalidHistoryFilter(f"at most {MAX_ITEMS} {kind}")
    if len(f.visit_reasons) > MAX_VISIT_REASONS:
        raise InvalidHistoryFilter(f"at most {MAX_VISIT_REASONS} visit reasons")
    for c in f.conditions:
        if len(c.codes) > MAX_CONDITION_CODES:
            raise InvalidHistoryFilter(f"at most {MAX_CONDITION_CODES} codes in a condition")
        if any(not isinstance(x, str) or not _ICD10CM.fullmatch(x) for x in c.codes):
            raise InvalidHistoryFilter("a condition is not an ICD-10-CM code")
        if len(set(c.codes)) != len(c.codes):
            raise InvalidHistoryFilter("a condition names a code twice")
    for m in f.medications:
        if not isinstance(m.code, str) or not _RXCUI.fullmatch(m.code):
            raise InvalidHistoryFilter("a medication is not an RxNorm RxCUI")
    for lab in f.labs:
        _validate_lab(lab)
    for word in f.visit_reasons:
        if not isinstance(word, str) or not 2 <= len(word) <= 100 or not word.strip():
            raise InvalidHistoryFilter("a visit reason must have 2 to 100 characters")
    if (f.visit_reasons_from and f.visit_reasons_to
            and f.visit_reasons_from > f.visit_reasons_to):
        raise InvalidHistoryFilter("the visit window ends before it starts")
    for age in (f.age_from, f.age_to):
        if age is not None and (isinstance(age, bool) or not isinstance(age, int)
                                or not 0 <= age <= MAX_AGE):
            raise InvalidHistoryFilter(f"an age is 0 to {MAX_AGE} whole years")
    if f.age_from is not None and f.age_to is not None and f.age_from > f.age_to:
        raise InvalidHistoryFilter("the age range ends before it starts")
    if f.gender is not None and f.gender not in GENDERS:
        raise InvalidHistoryFilter("unknown legal sex")


def _validate_lab(lab: LabCriterion) -> None:
    if not isinstance(lab.code, str) or not _LOINC.fullmatch(lab.code):
        raise InvalidHistoryFilter("a lab is not a LOINC code")
    if (lab.comparator is None) != (lab.value is None) or (
            lab.value is not None and lab.unit is None):
        raise InvalidHistoryFilter("a lab's comparator, value and unit come together")
    if lab.comparator is not None and lab.comparator not in COMPARATORS:
        raise InvalidHistoryFilter("unknown comparator")
    if lab.value is not None and not (isinstance(lab.value, Decimal) and lab.value.is_finite()
                                      and abs(lab.value) < Decimal("1e9")):
        raise InvalidHistoryFilter("a lab's value is not a decimal number")
    if lab.unit is not None and not (0 < len(lab.unit) <= _UNIT):
        raise InvalidHistoryFilter("a lab's unit is too long")
    if lab.date_from and lab.date_to and lab.date_from > lab.date_to:
        raise InvalidHistoryFilter("a lab's window ends before it starts")


def audit_criteria(f: HistoryFilter) -> dict[str, Any]:
    """The criteria as codes and parameters, for core's ``phi-read`` row (D125). No display
    names (the chips' text is not the search)."""
    return {
        "conditions": [{"code": c.code, "includeDescendants": c.include_descendants}
                       | ({"anyOf": list(c.codes)} if c.any_of else {}) for c in f.conditions],
        "medications": [{"code": m.code, "activeOnly": m.active_only} for m in f.medications],
        "labs": [{"code": x.code, "comparator": x.comparator,
                  "value": None if x.value is None else str(x.value), "unit": x.unit,
                  "from": x.date_from and x.date_from.isoformat(),
                  "to": x.date_to and x.date_to.isoformat(), "latestOnly": x.latest_only}
                 for x in f.labs],
        "visitReasons": list(f.visit_reasons),
        "visitReasonsFrom": f.visit_reasons_from and f.visit_reasons_from.isoformat(),
        "visitReasonsTo": f.visit_reasons_to and f.visit_reasons_to.isoformat(),
        "ageFrom": f.age_from, "ageTo": f.age_to, "gender": f.gender,
    }


# ------------------------------------------------------------------------------- SQL pieces
# merged(chart_id, member_id): each active patient's chart and the patients merged into it,
# through earlier merges too (D103; fhir_store.chart_patient_ids, for every chart at once).
# Only merges are listed (few rows); a record of anyone else counts for its own patient.
_WITH = """
WITH RECURSIVE merged(chart_id, member_id) AS (
  SELECT l.patient_id, l.other_patient_id FROM clinical.patient_link l
    JOIN clinical.patient p ON p.id = l.patient_id AND p.active
   WHERE l.type = 'replaces'
  UNION
  SELECT g.chart_id, l.other_patient_id FROM merged g
    JOIN clinical.patient_link l ON l.patient_id = g.member_id AND l.type = 'replaces'
),
zone(name) AS (
  SELECT coalesce((SELECT t.timezone FROM admin.tenant t
                    WHERE t.id = CAST(nullif(current_setting('app.current_tenant_id', true), '')
                                      AS uuid)), 'UTC')
)"""

# Each criterion's rows: ``chart_id`` (the record's patient, or the chart it was merged into)
# and the record. ``{only}`` limits them to the page's patients for the matched-records read.
_CHART = "coalesce((SELECT g.chart_id FROM merged g WHERE g.member_id = {col}), {col})"
_ONLY = "AND {col} = ANY(CAST(:subjects AS uuid[]))"

# A record is left out when it carries a label of ``:hidden`` (the sensitivity labels) that the
# user may not see on its chart: ``:shown`` holds the ("<chart>:<label>") pairs they may.
# Each criterion's rows also carry ``labels`` (a result's own and its reports'), read first
# with nothing hidden (``_shown``).
_SHOWN = """NOT EXISTS (SELECT 1 FROM unnest({labels}) AS s(label)
                 WHERE s.label = ANY(CAST(:hidden AS varchar[]))
                   AND NOT (CAST({chart} AS text) || ':' || s.label)
                           = ANY(CAST(:shown AS text[])))"""
_RESULT_LABELS = """(o.meta_security || ARRAY(
  SELECT unnest(d.meta_security) FROM clinical.diagnostic_report_result l
    JOIN clinical.diagnostic_report d ON d.id = l.diagnostic_report_id
   WHERE l.observation_id = o.id))"""

_CONDITION = """
SELECT {chart} AS chart_id, c.id AS record_id, c.meta_security AS labels
FROM clinical.condition c
WHERE c.code_system = :icd10cm
  AND (c.code_code = ANY(CAST(:{p}_codes AS text[]))
       OR (:{p}_desc AND EXISTS (SELECT 1 FROM unnest(CAST(:{p}_codes AS text[])) AS k(code)
                                  WHERE starts_with(c.code_code, k.code))))
  AND c.verification_status IS DISTINCT FROM 'entered-in-error'
  AND c.verification_status IS DISTINCT FROM 'refuted'
  AND {shown}
  AND ((c.clinical_status IN ('active', 'recurrence', 'relapse')
        AND EXISTS (SELECT 1 FROM clinical.condition_category k WHERE k.condition_id = c.id
                      AND k.category_code = 'problem-list-item'))
       OR (EXISTS (SELECT 1 FROM clinical.condition_category k WHERE k.condition_id = c.id
                     AND k.category_code = 'encounter-diagnosis')
           AND EXISTS (SELECT 1 FROM clinical.encounter v WHERE v.id = c.encounter_id
                         AND v.status = 'finished'))) {only}"""

_MEDICATION = """
SELECT {chart} AS chart_id, r.id AS record_id, r.meta_security AS labels
FROM clinical.medication_request r
WHERE r.medication_codeable_concept_system = :rxnorm
  AND (r.medication_codeable_concept_code = :{p}_code OR EXISTS (
        SELECT 1 FROM admin.concept k
          JOIN admin.concept_property kp ON kp.concept_id = k.id
         WHERE k.code_system_id = (SELECT s.id FROM admin.code_system s WHERE s.uri = :rxnorm)
           AND k.code = r.medication_codeable_concept_code
           AND kp.property IN ('ingredient', 'precise_ingredient') AND kp.value = :{p}_code))
  AND r.status NOT IN ('draft', 'entered-in-error', 'cancelled')
  AND (NOT :{p}_active OR r.status = 'active')
  AND ((r.intent = 'plan' AND r.reported_boolean)
       OR (r.intent = 'order' AND r.ext_signed_at IS NOT NULL))
  AND {shown} {only}"""

# The lab rows of one criterion: its code, a final result or vital sign, in the window. The
# code is the observation's own (``m`` from the observation) or one of its components' (from
# ``observation_component``: systolic 8480-6 in a blood-pressure panel); either way the record
# is the observation, and its value the coded part's.
_LAB_ROWS = """
SELECT {chart} AS chart_id, o.id AS record_id, {labels} AS labels, m.v, m.vc, m.ucum, m.unit,
       coalesce(o.effective_date_time, o.effective_period_start, o.effective_instant) AS at
FROM clinical.observation o
JOIN (SELECT x.id AS observation_id, x.value_quantity_value AS v,
             x.value_quantity_comparator AS vc, x.value_quantity_code AS ucum,
             x.value_quantity_unit AS unit
        FROM clinical.observation x WHERE x.code_system = :loinc AND x.code_code = :{p}_code
      UNION ALL
      SELECT c.observation_id, c.value_quantity_value, c.value_quantity_comparator,
             c.value_quantity_code, c.value_quantity_unit
        FROM clinical.observation_component c
       WHERE c.code_system = :loinc AND c.code_code = :{p}_code) m ON m.observation_id = o.id
WHERE o.status = ANY(CAST(:results AS text[]))
  AND {shown}
  AND EXISTS (SELECT 1 FROM clinical.observation_category k
               WHERE k.observation_id = o.id
                 AND k.category_code = ANY(CAST(:categories AS text[])))
  AND NOT EXISTS (SELECT 1 FROM clinical.diagnostic_report_result l
                    JOIN clinical.diagnostic_report d ON d.id = l.diagnostic_report_id
                   WHERE l.observation_id = o.id
                     AND d.status <> ALL(CAST(:reports AS text[])))
  AND (CAST(:{p}_from AS date) IS NULL
       OR coalesce(o.effective_date_time, o.effective_period_start, o.effective_instant)
          >= (CAST(:{p}_from AS date)::timestamp AT TIME ZONE (SELECT name FROM zone)))
  AND (CAST(:{p}_to AS date) IS NULL
       OR coalesce(o.effective_date_time, o.effective_period_start, o.effective_instant)
          < ((CAST(:{p}_to AS date) + 1)::timestamp AT TIME ZONE (SELECT name FROM zone)))
  {only}"""

# A result matches the comparison when its value does, or when its bound (">60") guarantees it.
_COMPARE = {
    "gt": "((x.vc IS NULL AND x.v > {v}) OR (x.vc = '>' AND x.v >= {v}) "
          "OR (x.vc = '>=' AND x.v > {v}))",
    "ge": "((x.vc IS NULL OR x.vc IN ('>', '>=')) AND x.v >= {v})",
    "lt": "((x.vc IS NULL AND x.v < {v}) OR (x.vc = '<' AND x.v <= {v}) "
          "OR (x.vc = '<=' AND x.v < {v}))",
    "le": "((x.vc IS NULL OR x.vc IN ('<', '<=')) AND x.v <= {v})",
    "eq": "(x.vc IS NULL AND x.v = {v})",
}

# A visit at any facility of the clinic counts (D138 (2)), and so does one with no facility (an
# unscheduled telephone or documentation-only visit, D16), whose window is in the clinic's zone;
# the chart is still scoped by the user's facilities (_SCOPED, D138 (4)).
_VISIT = """
SELECT {chart} AS chart_id, e.id AS record_id, e.meta_security AS labels
FROM clinical.encounter e LEFT JOIN admin.facility vf ON vf.id = e.ext_facility_id
WHERE e.status NOT IN ('entered-in-error', 'cancelled')
  AND (CAST(:visit_from AS date) IS NULL
       OR (coalesce(e.period_start, e.created_at)
           AT TIME ZONE coalesce(vf.timezone, (SELECT name FROM zone)))::date
          >= CAST(:visit_from AS date))
  AND (CAST(:visit_to AS date) IS NULL
       OR (coalesce(e.period_start, e.created_at)
           AT TIME ZONE coalesce(vf.timezone, (SELECT name FROM zone)))::date
          <= CAST(:visit_to AS date))
  AND {shown}
  AND EXISTS (SELECT 1 FROM clinical.encounter_reason r WHERE r.encounter_id = e.id
                AND (r.reason_code_text ILIKE :{p}_word ESCAPE '\\'
                     OR r.reason_code_display ILIKE :{p}_word ESCAPE '\\')) {only}"""

# Seen or booked (a visit or an appointment, not entered-in-error) at one of the facilities.
_AT_FACILITY = """(
  EXISTS (SELECT 1 FROM clinical.encounter e WHERE e.subject_patient_id = {col}
            AND e.status <> 'entered-in-error'
            AND e.ext_facility_id = ANY(CAST(:facilities AS uuid[])))
  OR EXISTS (SELECT 1 FROM clinical.appointment a WHERE a.subject_patient_id = {col}
               AND a.status <> 'entered-in-error'
               AND a.ext_facility_id = ANY(CAST(:facilities AS uuid[]))))"""

# The charts in scope: active, not restricted (nor any chart merged into it), seen or booked at
# a user's facility (it, or a chart merged into it), and of the age and legal sex asked for
# (age in whole years on the clinic's date).
_SCOPED = """
scoped AS (
  SELECT p.id FROM hits h JOIN clinical.patient p ON p.id = h.chart_id
  WHERE p.active
    AND NOT (p.meta_security && CAST(:restricted AS varchar[]))
    AND NOT EXISTS (SELECT 1 FROM merged g JOIN clinical.patient r ON r.id = g.member_id
                     WHERE g.chart_id = p.id
                       AND r.meta_security && CAST(:restricted AS varchar[]))
    AND ({here} OR EXISTS (SELECT 1 FROM merged g WHERE g.chart_id = p.id AND {there}))
    AND (CAST(:age_from AS integer) IS NULL
         OR extract(year FROM age((now() AT TIME ZONE (SELECT name FROM zone))::date,
                                  p.birth_date)) >= CAST(:age_from AS integer))
    AND (CAST(:age_to AS integer) IS NULL
         OR extract(year FROM age((now() AT TIME ZONE (SELECT name FROM zone))::date,
                                  p.birth_date)) <= CAST(:age_to AS integer))
    AND (CAST(:gender AS varchar) IS NULL OR p.gender = CAST(:gender AS varchar))
)""".format(here=_AT_FACILITY.format(col="p.id"), there=_AT_FACILITY.format(col="g.member_id"))

# The patient search's order (modules/patients/repository.py's _SEARCH).
_PAGE = """
SELECT t.total, pg.id FROM (SELECT count(*) AS total FROM scoped) t
LEFT JOIN LATERAL (
  SELECT s.id,
         (SELECT lower(n.family) FROM clinical.human_name n WHERE n.patient_id = s.id
           ORDER BY (n.use = 'official') DESC, n.id LIMIT 1) AS family,
         (SELECT lower(coalesce(n.given[1], '')) FROM clinical.human_name n
           WHERE n.patient_id = s.id ORDER BY (n.use = 'official') DESC, n.id LIMIT 1) AS given
  FROM scoped s
  ORDER BY family NULLS LAST, given, s.id
  LIMIT :limit OFFSET :offset) pg ON true
ORDER BY pg.family NULLS LAST, pg.given, pg.id"""

# The page's patients and every patient merged into them: whose records the matches read.
_SUBJECTS = _WITH + """
SELECT p.id FROM clinical.patient p WHERE p.id = ANY(CAST(:page AS uuid[]))
UNION SELECT g.member_id FROM merged g WHERE g.chart_id = ANY(CAST(:page AS uuid[]))"""

_KINDS = {"conditions": "Condition", "medications": "MedicationRequest",
          "labs": "Observation", "visit_reasons": "Encounter"}
# Each matched record's own code, read back for ``Match.codes`` (conditions only).
_RECORD_CODE = {
    "conditions": "(SELECT k.code_code FROM clinical.condition k WHERE k.id = z.record_id)",
    "medications": "CAST(NULL AS text)", "labs": "CAST(NULL AS text)",
    "visit_reasons": "CAST(NULL AS text)"}
_SUBJECT_COLUMN = {"conditions": "c.subject_patient_id", "medications": "r.subject_patient_id",
                   "labs": "o.subject_patient_id", "visit_reasons": "e.subject_patient_id"}
_LABELS = {"conditions": "c.meta_security", "medications": "r.meta_security",
           "labs": _RESULT_LABELS, "visit_reasons": "e.meta_security"}


def escape_like(word: str) -> str:
    """A literal ILIKE pattern for ``word`` anywhere in the text (ESCAPE '\\')."""
    escaped = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _fragment(kind: str, p: str, item: Any, params: dict[str, Any], *, page: bool,
              gather: bool = False) -> str:
    """One criterion's ``(chart_id, record_id, labels)`` rows; its values go into ``params``.
    ``gather`` (``_shown``): for a lab, every result of the code in the window, whatever its
    value or unit and latest or not, so the labels of whichever result decides are read."""
    col = _SUBJECT_COLUMN[kind]
    chart = _CHART.format(col=col)
    fixed = {"p": p, "chart": chart, "only": _ONLY.format(col=col) if page else "",
             "labels": _LABELS[kind], "shown": _SHOWN.format(labels=_LABELS[kind], chart=chart)}
    if kind == "conditions":
        params[f"{p}_codes"], params[f"{p}_desc"] = list(item.codes), bool(
            item.include_descendants)
        return _CONDITION.format(**fixed)
    if kind == "medications":
        params[f"{p}_code"], params[f"{p}_active"] = item.code, bool(item.active_only)
        return _MEDICATION.format(**fixed)
    if kind == "visit_reasons":
        params[f"{p}_word"] = escape_like(item.strip())
        return _VISIT.format(**fixed)
    params[f"{p}_code"] = item.code
    params[f"{p}_from"], params[f"{p}_to"] = item.date_from, item.date_to
    rows = _LAB_ROWS.format(**fixed)
    if gather:
        return f"SELECT x.chart_id, x.record_id, x.labels FROM ({rows}) x"
    if item.latest_only:
        rows = (f"SELECT DISTINCT ON (y.chart_id) y.* FROM ({rows}) y "
                "ORDER BY y.chart_id, y.at DESC, y.record_id DESC")
    keep = ["true"]
    if item.unit is not None:
        params[f"{p}_unit"] = item.unit
        keep.append(f"(x.ucum = :{p}_unit OR x.unit = :{p}_unit)")
    if item.comparator is not None:
        params[f"{p}_value"] = item.value
        keep.append("x.v IS NOT NULL AND " + _COMPARE[item.comparator].format(
            v=f"CAST(:{p}_value AS numeric)"))
    return (f"SELECT x.chart_id, x.record_id, x.labels FROM ({rows}) x "
            f"WHERE {' AND '.join(keep)}")


def _base_params(user: CurrentUser, f: HistoryFilter, shown: list[str]) -> dict[str, Any]:
    return {"icd10cm": systems.ICD10CM, "rxnorm": systems.RXNORM, "loinc": systems.LOINC,
            "visit_from": f.visit_reasons_from, "visit_to": f.visit_reasons_to,
            "hidden": list(SENSITIVE_LABELS), "shown": shown,
            "restricted": list(RESTRICTED_LABELS),
            "results": list(RESULT_STATUSES), "reports": list(REPORT_STATUSES),
            "categories": list(LAB_CATEGORIES),
            "facilities": sorted(user.facility_ids),
            "age_from": f.age_from, "age_to": f.age_to, "gender": f.gender}


def _fragments(f: HistoryFilter, params: dict[str, Any], *, page: bool = False,
               gather: bool = False) -> list[tuple[str, str, str]]:
    """(criterion key, kind, SQL) per criterion, parameters numbered q0, q1 ..."""
    out = []
    for n, (key, item) in enumerate(f.criteria()):
        kind = key.split("[", 1)[0]
        out.append((key, kind, _fragment(kind, f"q{n}", item, params, page=page,
                                         gather=gather)))
    return out


def _hits(parts: list[tuple[str, str, str]]) -> str:
    return "\nINTERSECT\n".join(f"SELECT DISTINCT chart_id FROM ({sql}) q{n}"
                                 for n, (_, _, sql) in enumerate(parts))


async def _shown(db: AsyncSession, f: HistoryFilter, user: CurrentUser) -> list[str]:
    """The ("<chart>:<label>") pairs this user may see among the sensitivity labels on the
    records that could match, on the charts in scope: read with nothing hidden, then each pair
    asked of ``labelled_records.sees_label``."""
    params = {**_base_params(user, f, []), "hidden": [], "sensitive": list(SENSITIVE_LABELS)}
    parts = _fragments(f, params, gather=True)
    found = "\nUNION ALL\n".join(f"SELECT g{n}.chart_id, g{n}.labels FROM ({sql}) g{n}"
                                  for n, (_, _, sql) in enumerate(parts))
    statement = (f"{_WITH},\nhits AS ({_hits(parts)}),\n{_SCOPED}\n"
                 f"SELECT DISTINCT u.chart_id, s.label FROM ({found}) u, "
                 "unnest(u.labels) AS s(label)\n"
                 "WHERE u.chart_id IN (SELECT id FROM scoped) "
                 "AND s.label = ANY(CAST(:sensitive AS varchar[]))")
    pairs = (await db.execute(text(statement), params)).all()
    return [f"{chart}:{label}" for chart, label in pairs
            if await labelled_records.sees_label(db, user, chart, label)]


# ------------------------------------------------------------------------------------ search
async def search_by_history(db: AsyncSession, f: HistoryFilter, *, user: CurrentUser,
                            limit: int = MAX_PAGE, offset: int = 0) -> HistoryPage:
    """The patients of the caller's clinic, at the user's facilities, who meet every item of
    the filter: the count and one page, each patient with the records that met each item.

    ``db`` is the request's ``tenant_db`` session (``shri_app``, the clinic set); ``user`` the
    signed-in ``CurrentUser`` (its facilities). Reads only. ``InvalidHistoryFilter`` for a
    filter or page outside the contract. Permission, the per-role switch, the rate limit and
    the audit are core's, before and after this call."""
    validate(f)
    if not 1 <= limit <= MAX_PAGE or offset < 0:
        raise InvalidHistoryFilter(f"limit is 1 to {MAX_PAGE} and offset at least 0")
    criteria = audit_criteria(f)
    if not user.facility_ids:
        return HistoryPage(0, (), offset, limit, criteria)
    shown = await _shown(db, f, user)
    params = _base_params(user, f, shown)
    parts = _fragments(f, params)
    statement = f"{_WITH},\nhits AS ({_hits(parts)}),\n{_SCOPED}\n{_PAGE}"
    rows = (await db.execute(text(statement), {**params, "limit": limit, "offset": offset})
            ).all()
    total = int(rows[0].total) if rows else 0
    ids = [r.id for r in rows if r.id is not None]
    matches = await _matches(db, f, user, ids, shown) if ids else {}
    items = tuple(HistoryHit(pid, matches.get(pid, ())) for pid in ids)
    return HistoryPage(total, items, offset, limit, criteria)


async def _matches(db: AsyncSession, f: HistoryFilter, user: CurrentUser,
                   page: list[uuid.UUID], shown: list[str]
                   ) -> dict[uuid.UUID, tuple[Match, ...]]:
    """The records behind each criterion, for the page's patients only (at most 50, and the
    patients merged into them), read through the patient indexes."""
    subjects = list((await db.execute(text(_SUBJECTS), {"page": page})).scalars())
    params = _base_params(user, f, shown)
    parts = _fragments(f, params, page=True)
    union = "\nUNION ALL\n".join(
        f"SELECT {n} AS criterion, z.chart_id, z.record_id, {_RECORD_CODE[kind]} AS code "
        f"FROM ({sql}) z" for n, (_, kind, sql) in enumerate(parts))
    rows = (await db.execute(text(f"{_WITH}\n{union}"), {**params, "subjects": subjects})
            ).all()
    found: dict[tuple[uuid.UUID, int], set[uuid.UUID]] = {}
    recorded: dict[tuple[uuid.UUID, int], set[str]] = {}
    for r in rows:
        found.setdefault((r.chart_id, r.criterion), set()).add(r.record_id)
        if r.code is not None:
            recorded.setdefault((r.chart_id, r.criterion), set()).add(r.code)
    items = [item for _, item in f.criteria()]
    return {pid: tuple(Match(key, _KINDS[kind], tuple(sorted(found.get((pid, n), ()), key=str)),
                             _met_codes(items[n], recorded.get((pid, n), set()))
                             if kind == "conditions" else ())
                       for n, (key, kind, _) in enumerate(parts))
            for pid in page}


def _met_codes(item: ConditionCriterion, recorded: set[str]) -> tuple[str, ...]:
    """The item's codes the records' own codes met, as ``_CONDITION`` matches them: the code
    itself, or with ``include_descendants`` a code under it."""
    return tuple(c for c in item.codes if any(
        r == c or (item.include_descendants and r.startswith(c)) for r in recorded))


# ------------------------------------------------------------------------------- code tables
_KNOWN = """
SELECT k.code FROM admin.concept k JOIN admin.code_system s ON s.id = k.code_system_id
WHERE s.uri = :system AND k.is_active AND k.code = ANY(CAST(:codes AS text[]))"""
_INGREDIENTS = """
SELECT k.code FROM admin.concept k JOIN admin.code_system s ON s.id = k.code_system_id
JOIN admin.concept_property t ON t.concept_id = k.id AND t.property = 'tty'
WHERE s.uri = :system AND k.is_active AND k.code = ANY(CAST(:codes AS text[]))
  AND t.value IN ('IN', 'PIN', 'MIN')"""


async def unknown_codes(db: AsyncSession, f: HistoryFilter) -> list[UnknownCode]:
    """The filter's codes that aren't in our code tables (``admin.concept``, active): an
    ICD-10-CM code, an RxNorm ingredient (IN, PIN or MIN), a LOINC code. The contract answers
    422 ``business-rule-violation`` for any. LOINC codes load only after LOINC's licence is
    recorded (D125), so until then every lab code is unknown here."""
    checks = (("condition", systems.ICD10CM, _KNOWN,
               [x for c in f.conditions for x in c.codes]),
              ("medication", systems.RXNORM, _INGREDIENTS, [m.code for m in f.medications]),
              ("lab", systems.LOINC, _KNOWN, [x.code for x in f.labs]))
    missing: list[UnknownCode] = []
    for kind, system, sql, codes in checks:
        if not codes:
            continue
        known = set((await db.execute(text(sql), {"system": system, "codes": codes})
                     ).scalars())
        missing.extend(UnknownCode(kind, c) for c in dict.fromkeys(codes) if c not in known)
    return missing
