"""The Media tab and scan cover sheets (documents.yaml, #635 W11; the storage is
``app.db.cover_sheets``, migration 0057).

- ``list_documents``: the patient's chart check first (404, or 403 ``break-glass-required``,
  audited by core), then the chart's current documents (a merged chart reads as one, D103),
  newest first, a page at a time. PSY-labelled documents are never listed.
- ``create_cover_sheet``: the chart check, then a code that is free in the clinic, the PDF
  (``render_sheet``, stored through the file service as ``cover-sheet``) and the sheet, in one
  transaction. Its patient is the path's (x-audit ``patient: patientId``).
- ``look_up_cover_sheet``: the typed code is read without any lookup first (422
  ``invalid-format`` at ``/code``). A sheet whose patient the user may not open (another
  facility, D138, or a restricted chart without a grant or care-team place) is the same 404 as
  an unknown code: core gives no public way to tell those apart, so this fails closed. The
  patient is named in the audit row (``patient: result``).
- ``file_cover_sheet_scan``: the sheet's chart check (403 ``break-glass-required`` for a
  restricted chart), then the filing (409 ``invalid-state-transition`` with ``currentState``
  ``used`` or ``expired``; 422 ``file-not-ready`` for a scan that isn't a clean document this
  user uploaded and not yet filed).

Every write commits once, with core's audit row.
"""
from __future__ import annotations

import base64
import binascii
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import audit
from app.core.access import ChartAccess, sees_labelled_records
from app.core.deps import CurrentUser
from app.core.errors import Conflict, InvalidCursor, NotFound, ValidationFailed, field_error
from app.db import cover_sheets as cs
from app.db import fhir_store as fs
from app.db.fhir_store import chart_patient_ids
from app.db.models.enums import SecurityLabel

from ..files.crypto import FileCrypto
from ..files.storage import FileStore, store_generated
from . import pdf, schemas

ChartCheck = Callable[[AsyncSession, CurrentUser, UUID], Awaitable[ChartAccess]]
PURPOSE = "cover-sheet"
#: Tries for a free code before giving up; a clash among 30^7 codes is already rare.
CODE_TRIES = 5
#: The record-level sensitivity labels (D86). A document carrying one is listed only for
#: whom core opens it (D141: the care team or a break-glass grant; never PSY, SUD or ETH).
SENSITIVITY_LABELS = tuple(label.value for label in (
    SecurityLabel.PSYCHOTHERAPY, SecurityLabel.SUBSTANCE_USE, SecurityLabel.ETHANOL,
    SecurityLabel.HIV, SecurityLabel.SEXUAL_ABUSE, SecurityLabel.SOCIAL_SERVICES,
    SecurityLabel.CELEBRITY))


def etag(version: int) -> str:
    return f'"{version}"'


def encode_cursor(offset: int) -> str:
    return base64.urlsafe_b64encode(f"o:{offset}".encode()).decode().rstrip("=")


def decode_cursor(cursor: str | None) -> int:
    if cursor is None:
        return 0
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode()
    except (binascii.Error, UnicodeDecodeError) as bad:
        raise InvalidCursor() from bad
    kind, _, number = raw.partition(":")
    if kind != "o" or not number.isdigit():
        raise InvalidCursor()
    return int(number)


def _invalid(where: str, code: str, *, problem: str = "validation-failed",
             location: str = "body") -> ValidationFailed:
    return ValidationFailed(code=problem, errors=[field_error(location, where, code)])


# ------------------------------------------------------------------------------- the list
async def hidden_labels(db: AsyncSession, user: CurrentUser, patient_id: UUID
                        ) -> tuple[str, ...]:
    """The labels whose documents this user may not see on this chart (core's answer)."""
    return tuple([label for label in SENSITIVITY_LABELS
                  if not await sees_labelled_records(db, user, patient_id, label)])


async def list_documents(db: AsyncSession, check: ChartCheck, user: CurrentUser,
                         patient_id: UUID, *, categories: list[str] | None,
                         encounter_id: UUID | None, date_from: date | None,
                         date_to: date | None, limit: int, cursor: str | None
                         ) -> schemas.DocumentList:
    if date_from is not None and date_to is not None and date_from > date_to:
        raise _invalid("dateFrom", "out-of-range", location="query")
    offset = decode_cursor(cursor)
    await check(db, user, patient_id)
    rows = await cs.patient_documents(
        db, await chart_patient_ids(db, patient_id),
        hidden_labels=await hidden_labels(db, user, patient_id), categories=categories,
        encounter_id=encounter_id, date_from=date_from, date_to=date_to)
    items = [document(r) for r in rows[offset:offset + limit]]
    more = len(rows) > offset + limit
    return schemas.DocumentList(items=items,
                                next_cursor=encode_cursor(offset + limit) if more else None)


def document(r: cs.DocumentRow) -> schemas.Document:
    return schemas.Document(
        id=r.id, patient_id=r.patient_id, encounter_id=r.encounter_id, order_id=r.order_id,
        cover_sheet_id=r.cover_sheet_id, category=r.category,
        title=r.title, description=r.description, origin=r.origin,
        document_date=r.document_date, file_id=r.file_id, content_type=r.content_type,
        size_bytes=r.size_bytes, created_by=r.created_by, created_at=r.created_at,
        updated_at=r.updated_at)


# ---------------------------------------------------------------------------- the sheets
_PATIENT = text("""
SELECT p.id, p.birth_date, p.meta_security && ARRAY['R', 'V']::varchar[] AS restricted,
       (SELECT i.value FROM clinical.identifier i
         WHERE i.patient_id = p.id AND i.type_code = 'MR' ORDER BY i.id LIMIT 1) AS mrn,
       n.family, n.given, n.prefix, n.suffix
FROM clinical.patient p
LEFT JOIN LATERAL (SELECT x.family, x.given, x.prefix, x.suffix FROM clinical.human_name x
                    WHERE x.patient_id = p.id
                    ORDER BY (x.use = 'official') DESC, x.created_at, x.id LIMIT 1) n ON true
WHERE p.id = :p
""")


@dataclass(frozen=True)
class SheetPatient:
    summary: schemas.CoverSheetPatient
    display_name: str


async def sheet_patient(db: AsyncSession, patient_id: UUID) -> SheetPatient:
    r = (await db.execute(_PATIENT, {"p": patient_id})).one_or_none()
    if r is None:
        raise NotFound()
    name = schemas.HumanName(family=r.family, given=list(r.given or ()),
                             prefix=(r.prefix or [None])[0], suffix=(r.suffix or [None])[0])
    shown = " ".join([*name.given, name.family or ""]).strip() or "Patient"
    return SheetPatient(schemas.CoverSheetPatient(
        id=r.id, name=name, birth_date=r.birth_date, mrn=r.mrn or "",
        restricted=bool(r.restricted)), shown)


def formatted(code: str) -> str:
    return f"{code[:4]}-{code[4:]}"


def us_date(day: date) -> str:
    """``03/14/1958``, as U.S. staff read a date."""
    return f"{day:%m/%d/%Y}"


def render_sheet(patient: SheetPatient, code: str, *, category: str | None,
                 visit_day: date | None, expires: date) -> bytes:
    """The one-page sheet: who, what for, until when, and the code in large characters. It
    names no clinician and no reason for the visit."""
    summary = patient.summary
    born = us_date(summary.birth_date) if summary.birth_date else "-"
    lines: list[pdf.Line] = [
        ("F2", 18, "Scan cover sheet"),
        ("F1", 11, "Put this sheet on top of the pages, then scan them together."),
        ("F1", 11, ""),
        ("F2", 12, f"Patient: {patient.display_name}"),
        ("F1", 12, f"Date of birth: {born}"),
        ("F1", 12, f"MRN: {summary.mrn or '-'}"),
    ]
    if visit_day is not None:
        lines.append(("F1", 12, f"Visit: {us_date(visit_day)}"))
    if category is not None:
        lines.append(("F1", 12, f"Document: {cs.title_of(category)}"))
    lines += [("F1", 12, f"Use by: {us_date(expires)}"), ("F1", 11, ""),
              ("F1", 11, "Code to type when filing the scan:"),
              ("F2", 40, formatted(code)), ("F1", 11, ""),
              ("F1", 9, "This code files one scan, once. Print a new sheet for the next one.")]
    return pdf.render(lines)


async def _visit_day(db: AsyncSession, encounter_id: UUID | None) -> date | None:
    if encounter_id is None:
        return None
    found: date | None = (await db.execute(text(
        "SELECT (coalesce(e.period_start, e.created_at) "
        "        AT TIME ZONE coalesce(f.timezone, t.timezone, 'UTC'))::date "
        "FROM clinical.encounter e LEFT JOIN admin.facility f ON f.id = e.ext_facility_id "
        "JOIN admin.tenant t ON t.id = e.tenant_id WHERE e.id = :e"),
        {"e": encounter_id})).scalar_one_or_none()
    return found


async def _free_code(db: AsyncSession) -> str:
    for _ in range(CODE_TRIES):
        code = cs.new_code()
        if (await db.execute(text("SELECT 1 FROM admin.cover_sheet WHERE code = :c"),
                             {"c": code})).first() is None:
            return code
    raise RuntimeError("no free cover-sheet code after several tries")


def _map(error: Exception) -> Exception:
    if isinstance(error, fs.PatientMerged):
        return Conflict(code="patient-merged")
    if isinstance(error, fs.InvalidTransition):
        return Conflict(currentState=error.current_state)
    if isinstance(error, fs.InvalidInput):
        where = f"/{error.field}" if error.field else "/"
        code = ("invalid-reference" if error.field in ("encounterId", "orderId")
                else "not-allowed-value")
        return _invalid(where, code)
    if isinstance(error, fs.ResourceNotFound):
        return NotFound()
    return error


async def sheet_out(db: AsyncSession, row: cs.CoverSheetRow) -> schemas.CoverSheet:
    patient = await sheet_patient(db, row.patient_id)
    return schemas.CoverSheet(
        id=row.id, code=row.code, status=row.status,
        patient=patient.summary, encounter_id=row.encounter_id, order_id=row.order_id,
        category=row.category,
        file_id=row.file_id, expires_at=row.expires_at, created_by=row.created_by,
        created_at=row.created_at, used_at=row.used_at, document_id=row.document_id)


async def create_cover_sheet(db: AsyncSession, store: FileStore, crypto: FileCrypto,
                             check: ChartCheck, user: CurrentUser, patient_id: UUID,
                             body: schemas.CoverSheetCreate) -> cs.CoverSheetRow:
    await check(db, user, patient_id)
    if body.category == "after-visit-summary":
        raise _invalid("/category", "not-allowed-value")
    patient = await sheet_patient(db, patient_id)
    now = await fs._db_now(db)
    visit_day = await _visit_day(db, body.encounter_id)
    expires = (now + cs.LIFETIME).astimezone(await cs.clinic_zone(db)).date()
    for _ in range(CODE_TRIES):
        code = await _free_code(db)
        data = render_sheet(patient, code, category=body.category, visit_day=visit_day,
                            expires=expires)
        try:
            file_id = await store_generated(db, store, crypto, purpose=PURPOSE,
                                            content_type=pdf.CONTENT_TYPE, data=data)
            row = await cs.create_cover_sheet(db, cs.CoverSheetIn(
                patient_id=patient_id, file_id=file_id, encounter_id=body.encounter_id,
                order_id=body.order_id, category=body.category), code)
        except cs.CodeTaken:
            # Another sheet took the same code since _free_code looked: draw again (the
            # PDF prints the code, so it is made again too).
            continue
        except (fs.InvalidInput, fs.InvalidTransition, fs.ResourceNotFound) as error:
            raise _map(error) from error
        await db.commit()
        return row
    raise RuntimeError("no free cover-sheet code after several tries")


async def look_up_cover_sheet(request: Request, db: AsyncSession, chart: ChartCheck,
                              user: CurrentUser, typed: str) -> cs.CoverSheetRow:
    try:
        code = cs.canonical_code(typed)
    except fs.InvalidInput as error:
        raise _invalid("/code", "invalid-format") from error
    row = await cs.look_up_cover_sheet(db, code)
    if row is None or not (await chart(db, user, row.patient_id)).allowed:
        raise NotFound()
    audit.audit_patients(request, [row.patient_id])
    return row


async def file_cover_sheet_scan(request: Request, db: AsyncSession, check: ChartCheck,
                                user: CurrentUser, sheet_id: UUID,
                                body: schemas.CoverSheetFiling) -> cs.DocumentRow:
    sheet = await cs.cover_sheet(db, sheet_id)
    if sheet is None:
        raise NotFound()
    await check(db, user, sheet.patient_id)
    audit.audit_patients(request, [sheet.patient_id])
    try:
        document_id = await cs.file_cover_sheet_scan(db, sheet_id, cs.FilingIn(
            file_id=body.file_id, title=body.title, description=body.description,
            document_date=body.document_date, category=body.category))
    except fs.InvalidInput as error:
        if error.field == "fileId":
            raise ValidationFailed(code="file-not-ready",
                                   errors=[field_error("body", "/fileId", "not-allowed-value")]
                                   ) from error
        raise _map(error) from error
    except (fs.InvalidTransition, fs.ResourceNotFound) as error:
        raise _map(error) from error
    (filed,) = [d for d in await cs.patient_documents(db, [sheet.patient_id],
                                                      hidden_labels=())
                if d.id == document_id]
    await db.commit()
    return filed
