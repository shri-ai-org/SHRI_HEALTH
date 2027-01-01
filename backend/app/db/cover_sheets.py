"""Scan cover sheets and the Media tab's list (#635 W11; contract #839; migration 0059).

The storage the documents service's repository calls, on the same rules as
``app.db.fhir_store``: the request's session (``tenant_db``, as shri_app), never commits.

**The code** (contract ``createCoverSheet``): eight characters from ``ALPHABET`` (no 0, 1, I,
L, O or U): seven random, then a Luhn mod 30 check character. ``new_code()`` draws one;
``canonical_code(typed)`` reads what staff typed (either case, with or without the hyphen,
spaces trimmed by the screen) and returns the eight canonical characters, or raises
``InvalidInput`` at ``code`` for a malformed one or a wrong check character, without any
lookup. The code is a pointer to a patient: never put it in a URL or a log.

- ``create_cover_sheet(db, CoverSheetIn, code) -> CoverSheetRow``: the PDF is made and stored
  first by the caller (purpose ``cover-sheet``, ``store_generated``), since it prints the code.
  The visit and order must be the patient's (``InvalidInput`` at ``encounterId`` or
  ``orderId``), the category not ``after-visit-summary`` (at ``category``); a merged chart is
  ``PatientMerged``. ``CodeTaken`` when the clinic already has the code: draw again.
- ``look_up_cover_sheet(db, code) -> CoverSheetRow | None``: by canonical code, in the
  session's clinic; a used or expired sheet is returned with its status. Who may see the
  patient is the caller's chart check.
- ``file_cover_sheet_scan(db, sheet_id, FilingIn) -> uuid``: in one transaction, under the
  sheet's row lock, so two filings can't both pass: ``InvalidTransition('used')`` or
  ``InvalidTransition('expired')``; the scan must be a clean ``document`` file uploaded by
  this user and not yet attached (``InvalidInput`` at ``fileId``). It writes the document (a
  ``DocumentReference``, origin ``scan``, LOINC ``11503-0`` with the Media category as a
  ``SHRI_DOCUMENT_CATEGORY`` coding, the visit and order when the sheet names them) and its
  content, and sets the sheet used. Returns the document's ID.
- ``patient_documents(db, patient_ids, ...) -> list[DocumentRow]``: the Media tab's list:
  ``current`` documents only, newest ``documentDate`` first, then the newest filed, then
  ``id``; ``hidden_labels`` leaves out a document carrying one (the caller's
  ``labelled_records`` answer). Chart access and audit are the caller's.
- ``document_labels(db, patient_ids, ...) -> list[str]``: the labels those ``current``
  documents carry (of the visit, when one is named), for ``labelled_records.hidden_labels``,
  so core is asked only about labels the list could show.

Days are the clinic's (D40): a document's date, the "not in the future" check and the list's
date filters use ``clinic_zone(db)``, so a scan filed at 17:00 in San Jose is listed under
that day, not UTC's next one.
"""
from __future__ import annotations

import secrets
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import fhir_store as fs
from app.db.models import MAPPERS, systems
from app.db.models.admin.comms import COVER_SHEET_ALPHABET, CoverSheet
from app.db.models.enums import DocumentCategory

ALPHABET = COVER_SHEET_ALPHABET
LIFETIME = timedelta(days=30)
#: Every scan is filed as "Medical records"; the Media tab's category says what it is.
TYPE_CODE = ("11503-0", "Medical records")
CATEGORIES = frozenset(c.value for c in DocumentCategory) - {"after-visit-summary"}
_TITLES = {"consent": "Consent", "outside-record": "Outside record",
           "lab-report": "Lab report", "imaging-report": "Imaging report",
           "referral": "Referral", "identity": "Identity document",
           "insurance": "Insurance paperwork", "correspondence": "Correspondence",
           "clinical-photo": "Clinical photo", "other": "Document"}
M = MAPPERS


async def clinic_zone(db: AsyncSession) -> ZoneInfo:
    """The session clinic's IANA zone (``admin.tenant.timezone``), UTC if it is unknown."""
    name = (await db.execute(text("SELECT timezone FROM admin.tenant"))).scalar_one_or_none()
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def title_of(category: str) -> str:
    """A category's name, as a document's default title and on the printed sheet."""
    return _TITLES.get(category, "Document")


class CodeTaken(Exception):
    """The clinic already has a sheet with this code: draw another."""


def _check_char(payload: str) -> str:
    """Luhn mod N over ``payload``, N = 30: the character that makes the whole code valid."""
    n = len(ALPHABET)
    factor, total = 2, 0
    for ch in reversed(payload):
        addend = factor * ALPHABET.index(ch)
        factor = 1 if factor == 2 else 2
        total += addend // n + addend % n
    return ALPHABET[(n - total % n) % n]


def _valid(code: str) -> bool:
    n = len(ALPHABET)
    factor, total = 1, 0
    for ch in reversed(code):
        addend = factor * ALPHABET.index(ch)
        factor = 2 if factor == 1 else 1
        total += addend // n + addend % n
    return total % n == 0


def new_code() -> str:
    payload = "".join(secrets.choice(ALPHABET) for _ in range(7))
    return payload + _check_char(payload)


def canonical_code(typed: str) -> str:
    code = typed.strip().upper()
    if len(code) == 9 and code[4] == "-":
        code = code[:4] + code[5:]
    if len(code) != 8 or any(ch not in ALPHABET for ch in code) or not _valid(code):
        raise fs.InvalidInput("not a cover sheet code", field="code")
    return code


@dataclass(frozen=True)
class CoverSheetIn:
    patient_id: uuid.UUID
    file_id: uuid.UUID
    encounter_id: uuid.UUID | None = None
    order_id: uuid.UUID | None = None
    category: str | None = None


@dataclass(frozen=True)
class CoverSheetRow:
    id: uuid.UUID
    code: str
    status: str             # active, used or expired
    patient_id: uuid.UUID
    file_id: uuid.UUID
    expires_at: datetime
    created_by: uuid.UUID | None
    created_at: datetime
    encounter_id: uuid.UUID | None = None
    order_id: uuid.UUID | None = None
    category: str | None = None
    used_at: datetime | None = None
    document_id: uuid.UUID | None = None
    version: int = 1


@dataclass(frozen=True)
class FilingIn:
    file_id: uuid.UUID
    title: str | None = None
    description: str | None = None
    document_date: date | None = None
    category: str | None = None


@dataclass(frozen=True)
class DocumentRow:
    id: uuid.UUID
    patient_id: uuid.UUID
    category: str
    title: str
    origin: str
    document_date: date
    file_id: uuid.UUID
    content_type: str
    size_bytes: int | None
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    version: int
    description: str | None = None
    encounter_id: uuid.UUID | None = None
    order_id: uuid.UUID | None = None
    cover_sheet_id: uuid.UUID | None = None


_SHEET = """
SELECT s.id, s.code, s.patient_id, s.binary_object_id, s.expires_at, s.created_by_user_id,
       s.created_at, s.encounter_id, s.service_request_id, s.category, s.used_at,
       s.document_reference_id, s.version,
       CASE WHEN s.used_at IS NOT NULL THEN 'used'
            WHEN s.expires_at <= now() THEN 'expired' ELSE 'active' END AS status
FROM admin.cover_sheet s
"""


def _row(r: Any) -> CoverSheetRow:
    return CoverSheetRow(id=r.id, code=r.code, status=r.status, patient_id=r.patient_id,
                         file_id=r.binary_object_id, expires_at=r.expires_at,
                         created_by=r.created_by_user_id, created_at=r.created_at,
                         encounter_id=r.encounter_id, order_id=r.service_request_id,
                         category=r.category, used_at=r.used_at,
                         document_id=r.document_reference_id, version=r.version)


async def _sheet(db: AsyncSession, where: str, params: dict[str, Any], *,
                 lock: bool = False) -> CoverSheetRow | None:
    sql = _SHEET + where + (" FOR UPDATE OF s" if lock else "")
    r = (await db.execute(text(sql), params)).one_or_none()
    return None if r is None else _row(r)


async def _same_patient(db: AsyncSession, table: str, row_id: uuid.UUID,
                        patient_id: uuid.UUID) -> bool:
    return (await db.execute(text(
        f"SELECT 1 FROM clinical.{table} WHERE id = :i "  # noqa: S608 (fixed table)
        "AND subject_patient_id = :p"), {"i": row_id, "p": patient_id})).first() is not None


async def create_cover_sheet(db: AsyncSession, data: CoverSheetIn, code: str) -> CoverSheetRow:
    if data.category is not None and data.category not in CATEGORIES:
        raise fs.InvalidInput("not a category a sheet may name", field="category")
    await fs._not_merged(db, data.patient_id)
    if (await db.execute(text("SELECT 1 FROM clinical.patient WHERE id = :p"),
                         {"p": data.patient_id})).first() is None:
        raise fs.ResourceNotFound
    if data.encounter_id is not None and not await _same_patient(
            db, "encounter", data.encounter_id, data.patient_id):
        raise fs.InvalidInput("the visit is this patient's", field="encounterId")
    if data.order_id is not None and not await _same_patient(
            db, "service_request", data.order_id, data.patient_id):
        raise fs.InvalidInput("the order is this patient's", field="orderId")
    now = await fs._db_now(db)
    sheet = CoverSheet(patient_id=data.patient_id, encounter_id=data.encounter_id,
                       service_request_id=data.order_id, category=data.category, code=code,
                       binary_object_id=data.file_id, expires_at=now + LIFETIME,
                       created_by_user_id=await fs._user_id(db))
    try:
        async with db.begin_nested():
            db.add(sheet)
            await db.flush()
    except IntegrityError as e:
        if "uq_cover_sheet_tenant_id_code" in str(e.orig):
            raise CodeTaken from None
        raise
    found = await _sheet(db, "WHERE s.id = :i", {"i": sheet.id})
    if found is None:       # never: the row was just written in this transaction
        raise fs.ResourceNotFound
    return found


async def look_up_cover_sheet(db: AsyncSession, code: str) -> CoverSheetRow | None:
    return await _sheet(db, "WHERE s.code = :c", {"c": canonical_code(code)})


async def cover_sheet(db: AsyncSession, sheet_id: uuid.UUID) -> CoverSheetRow | None:
    return await _sheet(db, "WHERE s.id = :i", {"i": sheet_id})


_SCAN = text("""
SELECT b.content_type, b.size_bytes, b.created_by_user_id,
       EXISTS (SELECT 1 FROM clinical.document_reference_content c
                WHERE c.attachment_binary_object_id = b.id) AS attached
FROM admin.binary_object b
WHERE b.id = :f AND b.state = 'clean' AND b.purpose = 'document'
FOR UPDATE OF b
""")


async def file_cover_sheet_scan(db: AsyncSession, sheet_id: uuid.UUID,
                                data: FilingIn) -> uuid.UUID:
    sheet = await _sheet(db, "WHERE s.id = :i", {"i": sheet_id}, lock=True)
    if sheet is None:
        raise fs.ResourceNotFound
    if sheet.status != "active":
        raise fs.InvalidTransition(sheet.status)
    await fs._not_merged(db, sheet.patient_id)
    category = sheet.category or data.category or "other"
    if category not in CATEGORIES:
        raise fs.InvalidInput("not a category a scan may be filed as", field="category")
    title = (data.title or "").strip() or _TITLES[category]
    if len(title) > 200:
        raise fs.InvalidInput("a title is at most 200 characters", field="title")
    description = (data.description or "").strip() or None
    if description is not None and len(description) > 1000:
        raise fs.InvalidInput("a description is at most 1000 characters", field="description")
    now = await fs._db_now(db)
    zone = await clinic_zone(db)
    if data.document_date is not None and data.document_date > now.astimezone(zone).date():
        raise fs.InvalidInput("the document's date is not in the future", field="documentDate")
    scan = (await db.execute(_SCAN, {"f": data.file_id})).one_or_none()
    user = await fs._user_id(db)
    if scan is None or scan.attached or scan.created_by_user_id != user:
        raise fs.InvalidInput("the scan is a clean document this user uploaded, not yet filed",
                              field="fileId")
    when = (datetime.combine(data.document_date, datetime.min.time(), tzinfo=zone)
            if data.document_date is not None else now)
    doc = M["document_reference"](
        status="current", type_system=systems.LOINC, type_code=TYPE_CODE[0],
        type_display=TYPE_CODE[1], subject_patient_id=sheet.patient_id, date=when,
        description=description, context_encounter_id=sheet.encounter_id,
        ext_service_request_id=sheet.order_id, ext_origin="scan", created_by_user_id=user)
    doc.category = [M["document_reference_category"](
        category_system=systems.SHRI_DOCUMENT_CATEGORY, category_code=category,
        category_display=_TITLES[category] if category != "other" else "Other")]
    doc.content = [M["document_reference_content"](
        attachment_content_type=scan.content_type, attachment_binary_object_id=data.file_id,
        attachment_title=title, attachment_creation=now)]
    db.add(doc)
    await db.flush()
    await db.execute(text(
        "UPDATE admin.cover_sheet SET used_at = :now, document_reference_id = :d, "
        "updated_at = :now, updated_by_user_id = :u WHERE id = :i"),
        {"now": now, "d": doc.id, "u": user, "i": sheet_id})
    written = await fs._written(db, doc)
    await fs._provenance(db, "DocumentReference", written,
                         (systems.V3_DATA_OPERATION, "CREATE", "create"))
    document_id: uuid.UUID = doc.id
    return document_id


_DOCUMENTS = text("""
SELECT d.id, d.subject_patient_id, d.description, d.ext_origin, d.date, d.created_by_user_id,
       d.created_at, d.updated_at, d.meta_version_id, d.context_encounter_id,
       d.ext_service_request_id,
       (SELECT s.id FROM admin.cover_sheet s WHERE s.document_reference_id = d.id) AS sheet,
       coalesce((SELECT k.category_code FROM clinical.document_reference_category k
                  WHERE k.document_reference_id = d.id AND k.category_system = :cat
                  ORDER BY k.id LIMIT 1),
                CASE WHEN d.ext_origin = 'generated' THEN 'after-visit-summary'
                     ELSE 'other' END) AS category,
       c.attachment_title, c.attachment_content_type, c.attachment_binary_object_id,
       b.size_bytes
FROM clinical.document_reference d
JOIN LATERAL (SELECT x.* FROM clinical.document_reference_content x
               WHERE x.document_reference_id = d.id ORDER BY x.id LIMIT 1) c ON true
LEFT JOIN admin.binary_object b ON b.id = c.attachment_binary_object_id
WHERE d.subject_patient_id = ANY(:patients) AND d.status = 'current'
  AND NOT (d.meta_security && CAST(:hidden AS varchar[]))
  AND (CAST(:encounter AS uuid) IS NULL OR d.context_encounter_id = CAST(:encounter AS uuid))
""")


_DOCUMENT_LABELS = text("""
SELECT DISTINCT s.label FROM clinical.document_reference d, unnest(d.meta_security) AS s(label)
WHERE d.subject_patient_id = ANY(:patients) AND d.status = 'current'
  AND (CAST(:encounter AS uuid) IS NULL OR d.context_encounter_id = CAST(:encounter AS uuid))
""")


async def document_labels(db: AsyncSession, patient_ids: Sequence[uuid.UUID], *,
                          encounter_id: uuid.UUID | None = None) -> list[str]:
    return list((await db.execute(_DOCUMENT_LABELS, {
        "patients": list(patient_ids), "encounter": encounter_id})).scalars().all())


async def patient_documents(db: AsyncSession, patient_ids: Sequence[uuid.UUID], *,
                            hidden_labels: Sequence[str] = ("PSY",),
                            categories: Sequence[str] | None = None,
                            encounter_id: uuid.UUID | None = None,
                            date_from: date | None = None,
                            date_to: date | None = None) -> list[DocumentRow]:
    rows = (await db.execute(_DOCUMENTS, {
        "patients": list(patient_ids), "hidden": list(hidden_labels),
        "cat": systems.SHRI_DOCUMENT_CATEGORY, "encounter": encounter_id})).all()
    zone = await clinic_zone(db)
    out = []
    for r in rows:
        day = (r.date or r.created_at).astimezone(zone).date()
        if categories is not None and r.category not in categories:
            continue
        if (date_from is not None and day < date_from) or (date_to is not None and
                                                           day > date_to):
            continue
        out.append(DocumentRow(
            id=r.id, patient_id=r.subject_patient_id, category=r.category,
            title=r.attachment_title or r.description or _TITLES.get(r.category, "Document"),
            origin=r.ext_origin, document_date=day, file_id=r.attachment_binary_object_id,
            content_type=r.attachment_content_type, size_bytes=r.size_bytes,
            created_by=r.created_by_user_id, created_at=r.created_at, updated_at=r.updated_at,
            version=r.meta_version_id, description=r.description,
            encounter_id=r.context_encounter_id, order_id=r.ext_service_request_id,
            cover_sheet_id=r.sheet))
    out.sort(key=lambda d: (-d.document_date.toordinal(), -d.created_at.timestamp(),
                            str(d.id)))
    return out
