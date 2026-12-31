"""Scan cover sheets and the Media tab's list (#635 W11, migration 0059) against a live database:
the helpers in ``app.db.cover_sheets`` and the table's own rules, as shri_app through the core's
tenant session.

What it proves: a code is eight characters of the alphabet with a check character that catches
any one wrong character, read in either case with or without the hyphen; a sheet names only its
own patient's visit and order; filing writes the document (origin scan, its category, visit and
order) and its CREATE Provenance and uses the sheet, once; a used or expired sheet files nothing;
the scan must be a clean document this user uploaded and not yet filed; the database keeps what
a sheet was made for and files it once, and nothing is deleted; the portal and other clinics see
no sheet; the list shows current documents newest first, by category and without a hidden
label; a document's day, and the list's filters, are the clinic's (D40). Every name and file
is synthetic.
"""
from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.core.db import Database
from app.db import cover_sheets as cs
from app.db import fhir_store as fs
from app.db.tests.conftest import SKIP_WITHOUT_DATABASE, make_tenant
from app.db.tests.test_fhir_store import _create, _rows, clinic, database, session
from app.db.tests.test_fhir_store_visits import _facility, _visit

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
__all__ = ["_facility", "clinic", "database"]   # fixtures, used by name


def _file(admin: Engine, clinic: dict[str, Any], purpose: str, *, state: str = "clean",
          user: uuid.UUID | None = None) -> uuid.UUID:
    file_id = uuid.uuid4()
    clean = state == "clean"
    scanned = clean and purpose != "cover-sheet"        # an upload is clean only once scanned
    with admin.begin() as c:
        c.execute(text(
            "INSERT INTO admin.binary_object (id, tenant_id, bucket, storage_key, content_type, "
            "size_bytes, sha256, purpose, state, scan_status, scanned_at, wrapped_data_key, "
            "created_by_user_id) VALUES (:i, :t, :b, :k, 'application/pdf', 2048, :h, :p, :s, "
            ":scan, CAST(:at AS timestamptz), :w, :u)"),
            {"i": file_id, "t": clinic["tenant"], "b": "clean" if clean else "quarantine",
             "k": f"{clinic['tenant']}/{file_id}", "h": "d" * 64, "p": purpose, "s": state,
             "scan": "clean" if scanned else "pending",
             "at": "2026-12-28T00:00:00Z" if scanned else None,
             "w": "vault:v1:test-wrapped-key" if clean else None,
             "u": user or clinic["user"]})
    return file_id


async def _order(database: Database, clinic: dict[str, Any], patient: uuid.UUID,
                 encounter: uuid.UUID) -> uuid.UUID:
    async with session(database, clinic) as s:
        order = await fs.SqlFhirStore().record_order(s, fs.OrderIn(
            patient_id=patient, encounter_id=encounter,
            code=fs.Coded(system="http://loinc.org", code="4548-4", display="Hemoglobin A1c"),
            category="laboratory", requester_practitioner_id=clinic["practitioner"],
            signed_at=dt.datetime(2026, 12, 1, 9, tzinfo=dt.UTC)))
        await s.commit()
    return order.id


async def _sheet(database: Database, clinic: dict[str, Any], admin: Engine,
                 data: cs.CoverSheetIn | None = None, **kw: Any) -> cs.CoverSheetRow:
    data = data or cs.CoverSheetIn(file_id=_file(admin, clinic, "cover-sheet"), **kw)
    async with session(database, clinic) as s:
        row = await cs.create_cover_sheet(s, data, cs.new_code())
        await s.commit()
    return row


def test_a_code_has_a_check_character_that_catches_one_wrong_character() -> None:
    for _ in range(200):
        code = cs.new_code()
        assert len(code) == 8 and set(code) <= set(cs.ALPHABET)
        assert cs.canonical_code(code) == code
        assert cs.canonical_code(f" {code[:4].lower()}-{code[4:].lower()} ") == code
        for place in range(8):
            for other in cs.ALPHABET:
                if other != code[place]:
                    wrong = code[:place] + other + code[place + 1:]
                    with pytest.raises(fs.InvalidInput):
                        cs.canonical_code(wrong)
    with pytest.raises(fs.InvalidInput):
        cs.canonical_code("K7PM-4XRO")        # O is not in the alphabet
    with pytest.raises(fs.InvalidInput):
        cs.canonical_code("K7PM4XR")          # too short


async def test_filing_writes_the_document_and_uses_the_sheet_once(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, visit = await _visit(database, clinic)
    order = await _order(database, clinic, patient.id, visit.id)
    sheet = await _sheet(database, clinic, admin_engine, None, patient_id=patient.id,
                         encounter_id=visit.id, order_id=order, category="lab-report")
    assert sheet.status == "active" and sheet.expires_at - sheet.created_at == cs.LIFETIME
    async with session(database, clinic) as s:
        found = await cs.look_up_cover_sheet(s, f"{sheet.code[:4]}-{sheet.code[4:]}".lower())
    assert found is not None and found.id == sheet.id

    scan = _file(admin_engine, clinic, "document")
    async with session(database, clinic) as s:
        doc_id = await cs.file_cover_sheet_scan(s, sheet.id, cs.FilingIn(
            file_id=scan, document_date=dt.date(2026, 12, 20), category="consent"))
        await s.commit()
    doc = _rows(admin_engine, "SELECT ext_origin, context_encounter_id, ext_service_request_id, "
                "subject_patient_id, type_code FROM clinical.document_reference WHERE id = :d",
                d=doc_id)[0]
    assert tuple(doc) == ("scan", visit.id, order, patient.id, "11503-0")
    prov = _rows(admin_engine, "SELECT activity_code FROM clinical.provenance "
                 "WHERE target_id = :d", d=doc_id)
    assert [p[0] for p in prov] == ["CREATE"]
    async with session(database, clinic) as s:
        used = await cs.cover_sheet(s, sheet.id)
        (listed,) = await cs.patient_documents(s, [patient.id])
    assert used is not None and (used.status, used.document_id) == ("used", doc_id)
    # The sheet's category wins over the body's; the title is the category's name.
    assert (listed.category, listed.title, listed.order_id, listed.cover_sheet_id,
            listed.document_date) == ("lab-report", "Lab report", order, sheet.id,
                                      dt.date(2026, 12, 20))

    again = _file(admin_engine, clinic, "document")
    async with session(database, clinic) as s:
        with pytest.raises(fs.InvalidTransition) as e:
            await cs.file_cover_sheet_scan(s, sheet.id, cs.FilingIn(file_id=again))
    assert e.value.current_state == "used"
    async with session(database, clinic) as s:
        with pytest.raises(DBAPIError, match="files one scan"):
            await s.execute(text("UPDATE admin.cover_sheet SET used_at = now() "
                                 "WHERE id = :i"), {"i": sheet.id})


async def test_a_scan_filed_in_the_clinic_afternoon_keeps_the_clinic_day(
        database: Database, clinic: dict[str, Any], admin_engine: Engine,
        monkeypatch: pytest.MonkeyPatch) -> None:
    """D40: at 17:00 in San Jose it is already the next day in UTC. The document's date, the
    "not in the future" check and the list's date filters keep the clinic's day."""
    with admin_engine.begin() as c:
        c.execute(text("UPDATE admin.tenant SET timezone = 'America/Los_Angeles' "
                       "WHERE id = :t"), {"t": clinic["tenant"]})
    patient, _ = await _visit(database, clinic)
    sheet = await _sheet(database, clinic, admin_engine, None, patient_id=patient.id)
    afternoon = dt.datetime(2026, 12, 21, 1, tzinfo=dt.UTC)      # 17:00 on 20 Dec there

    async def clock(db: Any) -> dt.datetime:
        return afternoon

    monkeypatch.setattr(fs, "_db_now", clock)
    async with session(database, clinic) as s:
        with pytest.raises(fs.InvalidInput) as e:
            await cs.file_cover_sheet_scan(s, sheet.id, cs.FilingIn(
                file_id=_file(admin_engine, clinic, "document"),
                document_date=dt.date(2026, 12, 21)))
    assert e.value.field == "documentDate"
    async with session(database, clinic) as s:
        doc_id = await cs.file_cover_sheet_scan(s, sheet.id, cs.FilingIn(
            file_id=_file(admin_engine, clinic, "document")))
        await s.commit()
    async with session(database, clinic) as s:
        day = await cs.patient_documents(s, [patient.id], date_from=dt.date(2026, 12, 20),
                                         date_to=dt.date(2026, 12, 20))
        after = await cs.patient_documents(s, [patient.id], date_from=dt.date(2026, 12, 21))
    assert [(d.id, d.document_date) for d in day] == [(doc_id, dt.date(2026, 12, 20))]
    assert after == []


async def test_an_expired_sheet_files_nothing(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, clinic)
    sheet = await _sheet(database, clinic, admin_engine, None, patient_id=patient.id)
    with admin_engine.begin() as c:
        c.execute(text("SET LOCAL session_replication_role = replica"))
        c.execute(text("UPDATE admin.cover_sheet SET created_at = now() - interval '31 days', "
                       "expires_at = now() - interval '1 day' WHERE id = :i"), {"i": sheet.id})
    async with session(database, clinic) as s:
        with pytest.raises(fs.InvalidTransition) as e:
            await cs.file_cover_sheet_scan(s, sheet.id, cs.FilingIn(
                file_id=_file(admin_engine, clinic, "document")))
    assert e.value.current_state == "expired"


async def test_the_scan_is_a_clean_document_this_user_uploaded_and_not_yet_filed(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, clinic)
    other_user = _rows(admin_engine, "SELECT id FROM admin.app_user WHERE tenant_id = :t "
                       "AND id <> :u LIMIT 1", t=clinic["tenant"], u=clinic["user"])
    bad = [_file(admin_engine, clinic, "document", state="quarantined"),
           _file(admin_engine, clinic, "identity")]
    if other_user:
        bad.append(_file(admin_engine, clinic, "document", user=other_user[0][0]))
    first = await _sheet(database, clinic, admin_engine, None, patient_id=patient.id)
    filed = _file(admin_engine, clinic, "document")
    async with session(database, clinic) as s:
        await cs.file_cover_sheet_scan(s, first.id, cs.FilingIn(file_id=filed))
        await s.commit()
    bad.append(filed)                                       # already attached
    for file_id in bad:
        sheet = await _sheet(database, clinic, admin_engine, None, patient_id=patient.id)
        async with session(database, clinic) as s:
            with pytest.raises(fs.InvalidInput) as e:
                await cs.file_cover_sheet_scan(s, sheet.id, cs.FilingIn(file_id=file_id))
        assert e.value.field == "fileId"


async def test_a_sheet_names_only_its_own_patients_visit_and_order(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient, visit = await _visit(database, clinic)
    order = await _order(database, clinic, patient.id, visit.id)
    other = await _create(database, clinic)
    for kw, field in (({"encounter_id": visit.id}, "encounterId"),
                      ({"order_id": order}, "orderId"),
                      ({"category": "after-visit-summary"}, "category")):
        async with session(database, clinic) as s:
            with pytest.raises(fs.InvalidInput) as e:
                await cs.create_cover_sheet(s, cs.CoverSheetIn(
                    patient_id=other.id, file_id=_file(admin_engine, clinic, "cover-sheet"),
                    **kw), cs.new_code())
        assert e.value.field == field


async def test_a_sheet_keeps_what_it_was_made_for_and_stays_in_its_clinic(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, clinic)
    sheet = await _sheet(database, clinic, admin_engine, None, patient_id=patient.id)
    async with session(database, clinic) as s:
        with pytest.raises(ProgrammingError, match="permission denied"):
            await s.execute(text("UPDATE admin.cover_sheet SET code = 'K7PM4XR7' "
                                 "WHERE id = :i"), {"i": sheet.id})
    async with session(database, clinic) as s:
        with pytest.raises(ProgrammingError, match="permission denied"):
            await s.execute(text("DELETE FROM admin.cover_sheet WHERE id = :i"),
                            {"i": sheet.id})
    async with session(database, clinic) as s:
        with pytest.raises(cs.CodeTaken):
            await cs.create_cover_sheet(s, cs.CoverSheetIn(
                patient_id=patient.id, file_id=_file(admin_engine, clinic, "cover-sheet")),
                sheet.code)
    with admin_engine.connect() as c:
        for role in ("shri_portal", "shri_fhir_reader", "shri_integration"):
            assert c.execute(text("SELECT has_table_privilege(:r, 'admin.cover_sheet', "
                                  "'SELECT')"), {"r": role}).scalar_one() is False
    other = {**clinic, "tenant": make_tenant(admin_engine)}
    async with session(database, other) as s:
        assert await cs.look_up_cover_sheet(s, sheet.code) is None


async def test_the_list_shows_current_documents_by_category_without_a_hidden_label(
        database: Database, clinic: dict[str, Any], admin_engine: Engine) -> None:
    patient = await _create(database, clinic)
    ids = {}
    for day, category in ((dt.date(2026, 11, 2), "referral"), (dt.date(2026, 12, 2), "consent"),
                          (dt.date(2026, 10, 2), "clinical-photo")):
        sheet = await _sheet(database, clinic, admin_engine, None, patient_id=patient.id)
        async with session(database, clinic) as s:
            ids[category] = await cs.file_cover_sheet_scan(s, sheet.id, cs.FilingIn(
                file_id=_file(admin_engine, clinic, "document"), document_date=day,
                category=category))
            await s.commit()
    with admin_engine.begin() as c:
        c.execute(text("UPDATE clinical.document_reference SET meta_security = ARRAY['PSY'] "
                       "WHERE id = :d"), {"d": ids["clinical-photo"]})
    async with session(database, clinic) as s:
        everything = await cs.patient_documents(s, [patient.id])
        referrals = await cs.patient_documents(s, [patient.id], categories=["referral"])
        november = await cs.patient_documents(s, [patient.id],
                                              date_from=dt.date(2026, 11, 1),
                                              date_to=dt.date(2026, 11, 30))
    assert [d.id for d in everything] == [ids["consent"], ids["referral"]]
    assert [d.id for d in referrals] == [ids["referral"]]
    assert [d.id for d in november] == [ids["referral"]]
