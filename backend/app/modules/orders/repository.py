"""The orders module's reads of a patient's lab reports and imaging reports, over the FHIR-shaped
tables (clinical.diagnostic_report and its children, clinical.observation), through the
request's tenant_db session only, so forced row security shows the session's clinic only. Shown:
reports that are final, amended, corrected or appended, and analytes that are final, amended or
corrected; never registered, partial, preliminary, cancelled or entered-in-error (D24).

Lab results: DiagnosticReport category LAB (v2-0074) with its Observations through
diagnostic_report_result, in the lab's order. Imaging reports: DiagnosticReport category RAD: the
impression is `conclusion`; the full text is the linked narrative Observations' valueString (for
example LOINC 18782-3 findings), in order, then the impression. Its illustrative images (#386)
are the report's presented forms whose file is a clean `imaging` file within the contract's
512 KiB, at most three, in the order they were written; `images` is left out when it has none.

The letterhead (#954, #957): `facility` is the performer organization's name with its address and
phone, left out when neither is on file or valid for the contract (a U.S. address with every part;
an E.164 phone, or a U.S. number in another layout made E.164); `orderingProvider` is the
clinician on the order the report answers (diagnostic_report_based_on, the order's requester), as
"Given Family, Suffix" (the official name first). `accessionNumber` and `signedBy` are the report's
own (migration 0062: `ext_accession_number`, `ext_interpreter_name`), left out when not on file;
an accession number longer than the contract's 60 characters is left out, never cut, since a
shortened identifier would name another study. These are staff and organization details and
the department's study number, never patient data.
"""
from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from ..encounters.schemas import CodeableConcept, Coding, Quantity
from . import schemas

V2_0074 = "http://terminology.hl7.org/CodeSystem/v2-0074"

_REPORTS = text("""
SELECT r.id, r.subject_patient_id, r.encounter_id, r.status, r.code_system, r.code_code,
       r.code_display, r.code_text, r.effective_date_time, r.issued, r.conclusion,
       r.ext_accession_number, r.ext_interpreter_name,
       (SELECT o.name FROM clinical.diagnostic_report_performer p
          JOIN clinical.organization o ON o.id = p.organization_id
         WHERE p.diagnostic_report_id = r.id ORDER BY p.id LIMIT 1) AS performer,
       (SELECT p.organization_id FROM clinical.diagnostic_report_performer p
          JOIN clinical.organization o ON o.id = p.organization_id
         WHERE p.diagnostic_report_id = r.id ORDER BY p.id LIMIT 1) AS performer_id,
       (SELECT nullif(concat_ws(', ', nullif(concat_ws(' ', array_to_string(n.given, ' '),
                                                       n.family), ''),
                                nullif(array_to_string(n.suffix, ', '), '')), '')
          FROM clinical.diagnostic_report_based_on b
          JOIN clinical.service_request s ON s.id = b.service_request_id
          JOIN clinical.human_name n ON n.practitioner_id = s.requester_practitioner_id
         WHERE b.diagnostic_report_id = r.id
         ORDER BY b.id, (n.use = 'official') DESC NULLS LAST, n.created_at, n.id
         LIMIT 1) AS ordering_provider
FROM clinical.diagnostic_report r
WHERE r.subject_patient_id = :patient AND r.status IN ('final', 'amended', 'corrected', 'appended')
  AND EXISTS (SELECT 1 FROM clinical.diagnostic_report_category c
               WHERE c.diagnostic_report_id = r.id AND c.category_system = :system
                 AND c.category_code = :category)
ORDER BY r.effective_date_time DESC NULLS LAST, r.issued DESC NULLS LAST, r.id
LIMIT :limit OFFSET :offset
""")

_OBSERVATIONS = text("""
SELECT l.diagnostic_report_id, o.id, o.status, o.code_system, o.code_code, o.code_display,
       o.code_text, o.value_quantity_value, o.value_quantity_unit, o.value_string,
       rr.low_value, rr.low_unit, rr.high_value, rr.high_unit, rr.text AS range_text,
       (SELECT i.interpretation_code FROM clinical.observation_interpretation i
         WHERE i.observation_id = o.id ORDER BY i.id LIMIT 1) AS interpretation
FROM clinical.diagnostic_report_result l
JOIN clinical.observation o ON o.id = l.observation_id
LEFT JOIN LATERAL (SELECT * FROM clinical.observation_reference_range x
                    WHERE x.observation_id = o.id ORDER BY x.id LIMIT 1) rr ON true
WHERE l.diagnostic_report_id = ANY(:reports) AND o.status IN ('final', 'amended', 'corrected')
ORDER BY l.diagnostic_report_id, l.sequence, o.id
""")

INTERPRETATIONS = {"H", "L", "N", "A", "HH", "LL"}

_FACILITIES = text("""
SELECT o.id, o.name, a.line, a.city, a.state, a.postal_code, a.country, t.value AS phone
FROM clinical.organization o
LEFT JOIN LATERAL (SELECT x.line, x.city, x.state, x.postal_code, x.country
                     FROM clinical.address x WHERE x.organization_id = o.id
                    ORDER BY (x.use = 'work') DESC NULLS LAST, x.created_at, x.id LIMIT 1) a ON true
LEFT JOIN LATERAL (SELECT x.value FROM clinical.contact_point x
                    WHERE x.organization_id = o.id AND x.system = 'phone'
                      AND (x.period_end IS NULL OR x.period_end > now())
                    ORDER BY x.rank NULLS LAST, x.created_at, x.id LIMIT 1) t ON true
WHERE o.id = ANY(:organizations)
""")
_STATE = re.compile(r"^[A-Z]{2}$")
_ZIP = re.compile(r"^\d{5}(-\d{4})?$")
_PHONE = re.compile(r"^\+[1-9]\d{6,14}$")


def _address(row: Mapping[str, Any]) -> schemas.ReportAddress | None:
    """The contract's U.S. address, or None when a part is missing or doesn't fit it."""
    lines = [line for line in (row["line"] or []) if line][:3]
    if (not lines or any(len(line) > 100 for line in lines) or not row["city"]
            or len(row["city"]) > 60 or not _STATE.fullmatch(row["state"] or "")
            or not _ZIP.fullmatch(row["postal_code"] or "") or (row["country"] or "US") != "US"):
        return None
    return schemas.ReportAddress(lines=lines, city=row["city"], state=row["state"],
                                 postal_code=row["postal_code"], country="US")


def _phone(value: str | None) -> str | None:
    """E.164 for the contract: as stored when it already is, a U.S. number written with spaces,
    dots, dashes or brackets made +1…, anything else left out."""
    if not value:
        return None
    if _PHONE.fullmatch(value):
        return value
    digits = re.sub(r"[ ().-]", "", value)
    if digits.isdigit() and len(digits) == 10:
        digits = "1" + digits
    return f"+{digits}" if digits.isdigit() and len(digits) == 11 and digits[0] == "1" else None


def _accession(row: Mapping[str, Any]) -> str | None:
    """The report's accession number, or None when absent or longer than the contract allows."""
    value = row["ext_accession_number"]
    return value if value and len(value) <= 60 else None


def _facility(row: Mapping[str, Any]) -> schemas.ReportFacility | None:
    """The letterhead, or None when only the name is known (the contract leaves it out)."""
    address = _address(row)
    phone = _phone(row["phone"])
    if address is None and phone is None:
        return None
    return schemas.ReportFacility(name=row["name"][:200], address=address, phone=phone)


def _code(row: Mapping[str, Any]) -> CodeableConcept:
    codings = ([Coding(system=row["code_system"], code=row["code_code"],
                       display=row["code_display"])] if row["code_code"] else [])
    return CodeableConcept(codings=codings, text=row["code_text"])


def _quantity(value: Any, unit: str | None) -> Quantity | None:
    return Quantity(value=float(value), unit=unit or "1") if value is not None else None


class ResultsRepository(Protocol):
    async def lab_results(self, db: AsyncSession, patient_id: UUID, *, limit: int,
                          offset: int) -> list[schemas.LabResult]: ...

    async def imaging_reports(self, db: AsyncSession, patient_id: UUID, *, limit: int,
                              offset: int) -> list[schemas.ImagingReport]: ...


_IMAGES = text("""
SELECT f.diagnostic_report_id, b.id, f.title, b.content_type, b.size_bytes
FROM clinical.diagnostic_report_presented_form f
JOIN admin.binary_object b ON b.id = f.binary_object_id
WHERE f.diagnostic_report_id = ANY(:reports) AND b.purpose = 'imaging' AND b.state = 'clean'
  AND b.size_bytes BETWEEN 1 AND 524288     -- the contract's limit; a larger file is left out
ORDER BY f.diagnostic_report_id, f.created_at, f.id
""")


class SqlResultsRepository:
    async def _reports(self, db: AsyncSession, patient_id: UUID, category: str, limit: int,
                       offset: int) -> tuple[Sequence[Mapping[str, Any]],
                                             dict[UUID, list[Mapping[str, Any]]]]:
        reports = [dict(row) for row in (await db.execute(_REPORTS, {
            "patient": patient_id, "system": V2_0074, "category": category,
            "limit": limit, "offset": offset})).mappings().all()]
        observations: dict[UUID, list[Mapping[str, Any]]] = {}
        if reports:
            rows = (await db.execute(_OBSERVATIONS, {
                "reports": [r["id"] for r in reports]})).mappings().all()
            for row in rows:
                observations.setdefault(row["diagnostic_report_id"], []).append(dict(row))
        return reports, observations

    async def _facilities(self, db: AsyncSession, reports: Sequence[Mapping[str, Any]]
                          ) -> dict[UUID, schemas.ReportFacility]:
        ids = list({r["performer_id"] for r in reports if r["performer_id"]})
        if not ids:
            return {}
        rows = (await db.execute(_FACILITIES, {"organizations": ids})).mappings().all()
        return {row["id"]: found for row in rows
                if (found := _facility(dict(row))) is not None}

    async def lab_results(self, db: AsyncSession, patient_id: UUID, *, limit: int,
                          offset: int) -> list[schemas.LabResult]:
        reports, observations = await self._reports(db, patient_id, "LAB", limit, offset)
        facilities = await self._facilities(db, reports)
        out = []
        for r in reports:
            items = []
            for o in observations.get(r["id"], []):
                low = _quantity(o["low_value"], o["low_unit"])
                high = _quantity(o["high_value"], o["high_unit"])
                rng = (schemas.ReferenceRange(low=low, high=high, text=o["range_text"])
                       if low or high or o["range_text"] else None)
                items.append(schemas.LabObservation(
                    id=o["id"], code=_code(o), status=o["status"],
                    value=_quantity(o["value_quantity_value"], o["value_quantity_unit"]),
                    value_text=o["value_string"], reference_range=rng,
                    interpretation=(o["interpretation"] if o["interpretation"] in INTERPRETATIONS
                                    else None)))
            out.append(schemas.LabResult(
                id=r["id"], patient_id=r["subject_patient_id"], encounter_id=r["encounter_id"],
                code=_code(r), status=r["status"], collected_at=r["effective_date_time"],
                issued_at=r["issued"], performer=r["performer"], conclusion=r["conclusion"],
                facility=facilities.get(r["performer_id"]),
                accession_number=_accession(r),
                ordering_provider=(r["ordering_provider"] or "")[:200] or None,
                observations=items))
        return out

    async def imaging_reports(self, db: AsyncSession, patient_id: UUID, *, limit: int,
                              offset: int) -> list[schemas.ImagingReport]:
        reports, observations = await self._reports(db, patient_id, "RAD", limit, offset)
        facilities = await self._facilities(db, reports)
        images: dict[UUID, list[schemas.ImagingReportImage]] = {}
        if reports:
            for row in (await db.execute(_IMAGES, {"reports": [r["id"] for r in reports]})
                        ).mappings():
                images.setdefault(row["diagnostic_report_id"], []).append(
                    schemas.ImagingReportImage(id=row["id"],
                                               caption=(row["title"] or "Image")[:200],
                                               content_type=row["content_type"],
                                               size_bytes=row["size_bytes"]))
        out = []
        for r in reports:
            parts = [o["value_string"] for o in observations.get(r["id"], []) if o["value_string"]]
            if r["conclusion"]:
                parts.append(f"Impression: {r['conclusion']}")
            out.append(schemas.ImagingReport(
                id=r["id"], patient_id=r["subject_patient_id"], encounter_id=r["encounter_id"],
                code=_code(r), status=r["status"], studied_at=r["effective_date_time"],
                issued_at=r["issued"], performer=r["performer"], impression=r["conclusion"],
                facility=facilities.get(r["performer_id"]),
                accession_number=_accession(r),
                ordering_provider=(r["ordering_provider"] or "")[:200] or None,
                signed_by=r["ext_interpreter_name"] or None,
                text="\n\n".join(parts) or None, images=images.get(r["id"], [])[:3] or None))
        return out
