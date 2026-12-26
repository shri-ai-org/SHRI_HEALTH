"""Results comparison (#635 W5, getResultsComparison): a patient's results as a grid, one column
per collection date and one row per analyte or imaging study type, by group.

**Visibility** is the lab and imaging lists' (repository.py): reports that are final, amended,
corrected or appended; analytes that are final, amended or corrected (D24). The chart check (D37)
runs first, in the service.

**Columns** are the collection dates in the facility's time zone (D40): the report's encounter
facility, else UTC. Newest first, paged with an offset cursor. A column is a date with any report
in the requested groups' categories (LAB for the lab groups, RAD for imaging), so a column can be
empty in one group.

**Groups** come from each LOINC code's class (LOINC's ``CLASS`` property, in
``admin.concept_property``), fixed in ``GROUP_BY_CLASS`` with a test. A code with no class on file
is ``other-lab``. Imaging is every RAD report, whatever its code.

**Cells:** the day's latest result for the row; ``moreOnDay`` counts the others that day. A row's
unit and reference range are its newest cell's. A cell in another unit says so
(``unitDiffers``); units are never converted (D69). An imaging cell carries the impression (cut
to 200 characters) and how many illustrative images the report has (at most 3, #386). The study
link (``imagingStudyId``, D132) is added when the imaging study storage is on main.

Nothing here logs a value, an impression or a code.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal, Protocol
from uuid import UUID

from sqlalchemy import RowMapping, text
from sqlalchemy.ext.asyncio import AsyncSession

from ..encounters.schemas import Coding, Quantity
from . import schemas
from .repository import INTERPRETATIONS, V2_0074

GroupKind = Literal["hematology", "chemistry", "other-lab", "imaging"]
GROUPS: tuple[GroupKind, ...] = ("hematology", "chemistry", "other-lab", "imaging")
LABELS: dict[GroupKind, str] = {"hematology": "Hematology", "chemistry": "Chemistry",
                                "other-lab": "Other lab", "imaging": "Imaging"}
LOINC = "http://loinc.org"
# LOINC CLASS values (LOINC table, CLASS column) and their group. Anything else is other-lab.
GROUP_BY_CLASS: dict[str, GroupKind] = {
    "HEM/BC": "hematology", "COAG": "hematology", "BLDBK": "hematology", "CELLMARK": "hematology",
    "CHEM": "chemistry", "CHAL": "chemistry", "DRUG/TOX": "chemistry", "SERO": "other-lab",
    "UA": "other-lab", "MICRO": "other-lab", "ABXBACT": "other-lab",
}
MAX_IMPRESSION = 200
MAX_MORE_ON_DAY = 50
MAX_ROWS = 500


def group_of(loinc_class: str | None) -> GroupKind:
    return GROUP_BY_CLASS.get((loinc_class or "").strip().upper(), "other-lab")


@dataclass(frozen=True)
class Result:
    """One result: an analyte of a lab report, or an imaging report itself."""
    report_id: UUID
    observation_id: UUID | None
    group: GroupKind
    system: str | None
    code: str | None
    display: str | None
    collected_at: datetime
    collected_on: date
    status: str
    value: float | None = None
    unit: str | None = None
    value_text: str | None = None
    interpretation: str | None = None
    low: float | None = None
    low_unit: str | None = None
    high: float | None = None
    high_unit: str | None = None
    range_text: str | None = None
    impression: str | None = None
    image_count: int = 0


def _key(r: Result) -> tuple[str, str]:
    return (r.system or "", r.code or "")


def _range(r: Result) -> schemas.ReferenceRange | None:
    if r.low is None and r.high is None and not r.range_text:
        return None
    return schemas.ReferenceRange(
        low=Quantity(value=r.low, unit=r.low_unit or "1") if r.low is not None else None,
        high=Quantity(value=r.high, unit=r.high_unit or "1") if r.high is not None else None,
        text=r.range_text)


def _cell(r: Result, column: str, row_unit: str | None, more: int) -> schemas.ResultCell:
    imaging = r.group == "imaging"
    impression = (r.impression or "").strip()
    return schemas.ResultCell(
        column_key=column, report_id=r.report_id, observation_id=r.observation_id,
        value=Quantity(value=r.value, unit=r.unit or "1") if r.value is not None else None,
        value_text=(r.value_text[:200] if r.value_text and r.value is None else None),
        interpretation=r.interpretation if r.interpretation in INTERPRETATIONS else None,
        status=r.status,
        unit_differs=(None if imaging else (r.value is not None and (r.unit or None) != row_unit)),
        more_on_day=min(more, MAX_MORE_ON_DAY) or None,  # the schema caps it; 50 means 50 or more
        impression=(impression[:MAX_IMPRESSION] or None) if imaging else None,
        image_count=min(r.image_count, 3) if imaging else None)


def build(patient_id: UUID, days: Sequence[tuple[date, datetime]], results: Iterable[Result],
          groups: Sequence[GroupKind], next_columns: str | None) -> schemas.ResultsComparison:
    """The grid from the chosen columns (newest first) and every visible result on those days."""
    keys = {day: f"c{i + 1}" for i, (day, _) in enumerate(days)}
    columns = [schemas.ResultColumn(key=keys[day], collected_on=day, collected_at=at)
               for day, at in days]
    rows: dict[GroupKind, dict[tuple[str, str], list[Result]]] = defaultdict(dict)
    for r in results:  # a result with no code can't make a row (the contract's Coding)
        if r.group in groups and r.collected_on in keys and r.system and r.code:
            rows[r.group].setdefault(_key(r), []).append(r)
    out: list[schemas.ResultGroup] = []
    for group in GROUPS:
        if group not in groups or not rows.get(group):
            continue
        built: list[schemas.ResultRow] = []
        for found in rows[group].values():
            found.sort(key=lambda r: (r.collected_at, str(r.report_id)), reverse=True)
            newest = found[0]
            row_unit = newest.unit or None if group != "imaging" else None
            by_day: dict[date, list[Result]] = defaultdict(list)
            for r in found:
                by_day[r.collected_on].append(r)
            cells = [_cell(day_results[0], keys[day], row_unit, len(day_results) - 1)
                     for day, day_results in sorted(by_day.items(), reverse=True)]
            built.append(schemas.ResultRow(
                code=Coding(system=newest.system or "", code=newest.code or "",
                            display=newest.display),
                unit=row_unit, reference_range=_range(newest) if group != "imaging" else None,
                cells=cells))
        built.sort(key=lambda row: ((row.code.display or row.code.code or "").lower(),
                                    row.code.code or ""))
        out.append(schemas.ResultGroup(group=group, label=LABELS[group], rows=built[:MAX_ROWS]))
    return schemas.ResultsComparison(patient_id=patient_id, columns=columns, groups=out,
                                     next_columns=next_columns)


# ---------------------------------------------------------------------------------- storage
_LOCAL = ("((coalesce(r.effective_date_time, r.issued)) AT TIME ZONE "
          "coalesce(f.timezone, 'UTC'))::date")
_FROM = f"""
FROM clinical.diagnostic_report r
LEFT JOIN clinical.encounter e ON e.id = r.encounter_id
LEFT JOIN admin.facility f ON f.id = e.ext_facility_id
JOIN clinical.diagnostic_report_category c ON c.diagnostic_report_id = r.id
 AND c.category_system = '{V2_0074}' AND c.category_code = ANY(CAST(:categories AS text[]))
"""
_WHERE = """
WHERE r.subject_patient_id = :patient AND r.status IN ('final', 'amended', 'corrected', 'appended')
  AND coalesce(r.effective_date_time, r.issued) IS NOT NULL
"""
_DAYS = text(f"""
SELECT {_LOCAL} AS day, max(coalesce(r.effective_date_time, r.issued)) AS at
{_FROM}{_WHERE}
GROUP BY day ORDER BY day DESC LIMIT :limit OFFSET :offset
""")  # noqa: S608  (fixed text only; values are bound)
_LAB = text(f"""
SELECT r.id AS report_id, o.id AS observation_id, o.status, o.code_system, o.code_code,
       coalesce(o.code_display, o.code_text) AS display,
       coalesce(o.effective_date_time, r.effective_date_time, r.issued) AS at, {_LOCAL} AS day,
       o.value_quantity_value, o.value_quantity_unit, o.value_string,
       rr.low_value, rr.low_unit, rr.high_value, rr.high_unit, rr.text AS range_text,
       (SELECT i.interpretation_code FROM clinical.observation_interpretation i
         WHERE i.observation_id = o.id ORDER BY i.id LIMIT 1) AS interpretation,
       (SELECT p.value FROM admin.code_system s
          JOIN admin.concept k ON k.code_system_id = s.id AND k.code = o.code_code
          JOIN admin.concept_property p ON p.concept_id = k.id AND p.property = 'class'
         WHERE s.uri = o.code_system ORDER BY p.value LIMIT 1) AS loinc_class
{_FROM}
JOIN clinical.diagnostic_report_result l ON l.diagnostic_report_id = r.id
JOIN clinical.observation o ON o.id = l.observation_id
 AND o.status IN ('final', 'amended', 'corrected')
LEFT JOIN LATERAL (SELECT * FROM clinical.observation_reference_range x
                    WHERE x.observation_id = o.id ORDER BY x.id LIMIT 1) rr ON true
{_WHERE}
  AND c.category_code = 'LAB' AND {_LOCAL} = ANY(CAST(:days AS date[]))
""")  # noqa: S608
_IMAGING = text(f"""
SELECT r.id AS report_id, r.status, r.code_system, r.code_code,
       coalesce(r.code_display, r.code_text) AS display,
       coalesce(r.effective_date_time, r.issued) AS at, {_LOCAL} AS day, r.conclusion,
       (SELECT count(*) FROM clinical.diagnostic_report_presented_form pf
         WHERE pf.diagnostic_report_id = r.id) AS images
{_FROM}{_WHERE}
  AND c.category_code = 'RAD' AND {_LOCAL} = ANY(CAST(:days AS date[]))
""")  # noqa: S608


def categories(groups: Iterable[GroupKind]) -> list[str]:
    wanted = set(groups)
    return ([*(["LAB"] if wanted - {"imaging"} else []), *(["RAD"] if "imaging" in wanted else [])])


class ComparisonRepository(Protocol):
    async def days(self, db: AsyncSession, patient_id: UUID, groups: Sequence[GroupKind], *,
                   limit: int, offset: int) -> list[tuple[date, datetime]]: ...

    async def results(self, db: AsyncSession, patient_id: UUID, groups: Sequence[GroupKind],
                      days: Sequence[date]) -> list[Result]: ...


def _number(value: Any) -> float | None:
    return float(value) if value is not None else None


def _lab(row: RowMapping) -> Result:
    return Result(
        report_id=row["report_id"], observation_id=row["observation_id"],
        group=group_of(row["loinc_class"]) if row["code_system"] == LOINC else "other-lab",
        system=row["code_system"], code=row["code_code"], display=row["display"],
        collected_at=row["at"], collected_on=row["day"], status=row["status"],
        value=_number(row["value_quantity_value"]), unit=row["value_quantity_unit"],
        value_text=row["value_string"], interpretation=row["interpretation"],
        low=_number(row["low_value"]), low_unit=row["low_unit"], high=_number(row["high_value"]),
        high_unit=row["high_unit"], range_text=row["range_text"])


def _imaging(row: RowMapping) -> Result:
    return Result(
        report_id=row["report_id"], observation_id=None, group="imaging",
        system=row["code_system"], code=row["code_code"], display=row["display"],
        collected_at=row["at"], collected_on=row["day"], status=row["status"],
        impression=row["conclusion"], image_count=int(row["images"] or 0))


class SqlComparisonRepository:
    async def days(self, db: AsyncSession, patient_id: UUID, groups: Sequence[GroupKind], *,
                   limit: int, offset: int) -> list[tuple[date, datetime]]:
        rows = await db.execute(_DAYS, {"patient": patient_id, "categories": categories(groups),
                                        "limit": limit, "offset": offset})
        return [(r.day, r.at) for r in rows]

    async def results(self, db: AsyncSession, patient_id: UUID, groups: Sequence[GroupKind],
                      days: Sequence[date]) -> list[Result]:
        if not days:
            return []
        kinds = categories(groups)
        params: dict[str, Any] = {"patient": patient_id, "categories": kinds, "days": list(days)}
        found: list[Result] = []
        if "LAB" in kinds:
            found += [_lab(r) for r in (await db.execute(_LAB, params)).mappings()]
        if "RAD" in kinds:
            found += [_imaging(r) for r in (await db.execute(_IMAGING, params)).mappings()]
        return found
