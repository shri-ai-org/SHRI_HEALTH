"""The LOINC loader (app.db.terminology.loinc), ``python -m app.db.terminology loinc`` and its
place in ``all``, on a tiny synthetic release: a zip laid out as LOINC's (``LoincTable/
Loinc.csv``, LOINC's column order, every field quoted), with two public codes the repository
already uses (4548-4, 2345-7, as seed/results.py names them) and made-up rows (99990-1 to
99994-1, "synthetic" in their names). No real LOINC table is read or committed: the pins are
monkeypatched to the synthetic zip's MD5, computed here."""
from __future__ import annotations

import csv
import hashlib
import io
import zipfile
from collections.abc import AsyncIterator, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.db import Database
from app.db.terminology import __main__ as terminology
from app.db.terminology import fetch, loinc
from app.db.terminology import search as terms
from app.db.tests.conftest import (
    SKIP_WITHOUT_DATABASE,
    TEST_DATABASE_URL,
    make_tenant,
    switch_to_role,
    sync_url,
)
from app.db.tests.test_code_search import ORDER_FILE
from app.db.tests.test_rxnorm import DATA

#: Loinc.csv's columns, in the order LOINC publishes them.
COLUMNS = ("LOINC_NUM", "COMPONENT", "PROPERTY", "TIME_ASPCT", "SYSTEM", "SCALE_TYP",
           "METHOD_TYP", "CLASS", "VersionLastChanged", "CHNG_TYPE", "DefinitionDescription",
           "STATUS", "CONSUMER_NAME", "CLASSTYPE", "FORMULA", "EXMPL_ANSWERS",
           "SURVEY_QUEST_TEXT", "SURVEY_QUEST_SRC", "UNITSREQUIRED", "RELATEDNAMES2",
           "SHORTNAME", "ORDER_OBS", "HL7_FIELD_SUBFIELD_ID", "EXTERNAL_COPYRIGHT_NOTICE",
           "EXAMPLE_UNITS", "LONG_COMMON_NAME", "EXAMPLE_UCUM_UNITS", "STATUS_REASON",
           "STATUS_TEXT", "CHANGE_REASON_PUBLIC", "COMMON_TEST_RANK", "COMMON_ORDER_RANK",
           "HL7_ATTACHMENT_STRUCTURE", "EXTERNAL_COPYRIGHT_LINK", "PanelType",
           "AskAtOrderEntry", "AssociatedObservations", "VersionFirstReleased",
           "ValidHL7AttachmentRequest", "DisplayName")
HBA1C, GLUCOSE = "4548-4", "2345-7"
DEPRECATED, DISCOURAGED, THIRD_PARTY, DROPPED = "99990-1", "99991-1", "99992-1", "99993-1"


def _row(code: str, name: str, *, status: str = "ACTIVE", **fields: str) -> dict[str, str]:
    return {"LOINC_NUM": code, "LONG_COMMON_NAME": name, "STATUS": status, **fields}


ROWS = [
    _row(HBA1C, "Hemoglobin A1c/Hemoglobin.total in Blood",
         COMPONENT="Hemoglobin A1c/Hemoglobin.total", PROPERTY="MFr", TIME_ASPCT="Pt",
         SYSTEM="Bld", SCALE_TYP="Qn", CLASS="CHEM", SHORTNAME="Hgb A1c MFr Bld",
         ORDER_OBS="Both", EXAMPLE_UCUM_UNITS="%",
         DefinitionDescription='Synthetic text, with a comma, "quotes"\nand a line break.'),
    _row(GLUCOSE, "Glucose [Mass/volume] in Serum or Plasma", COMPONENT="Glucose",
         SYSTEM="Ser/Plas", SCALE_TYP="Qn", CLASS="CHEM", EXAMPLE_UCUM_UNITS="mg/dL"),
    _row(DEPRECATED, "Synthetic deprecated analyte in Blood", status="DEPRECATED",
         COMPONENT="Synthetic deprecated analyte", CLASS="CHEM"),
    _row(DISCOURAGED, "Synthetic discouraged analyte in Urine", status="DISCOURAGED",
         SYSTEM="Urine"),
    _row(THIRD_PARTY, "Synthetic questionnaire item", CLASS="SURVEY.SYNTH",
         EXTERNAL_COPYRIGHT_LINK="SYNTH-CR", EXTERNAL_COPYRIGHT_NOTICE="Synthetic notice"),
    _row(DROPPED, "Synthetic analyte a later release drops", CLASS="CHEM"),
]


def release_bytes(rows: list[dict[str, str]], columns: tuple[str, ...] = COLUMNS) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    writer.writerow(columns)
    for row in rows:
        writer.writerow([row.get(c, "") for c in columns])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("LoincTable/Loinc.csv", out.getvalue().encode("utf-8"))
        z.writestr("AccessoryFiles/PartFile/Part.csv", '"PartNumber"\r\n"LP0000-0"\r\n')
    return buffer.getvalue()


def write_release(path: Path, rows: list[dict[str, str]] = ROWS) -> fetch.LocalPinned:
    """The zip at ``path`` and a pin with its MD5 and SHA-256 (both are required)."""
    path.write_bytes(release_bytes(rows))
    md5 = hashlib.md5(path.read_bytes(), usedforsecurity=False).hexdigest()
    return replace(fetch.LOINC, md5=md5, sha256=hashlib.sha256(path.read_bytes()).hexdigest())


# ======================================================================== the table (no DB)
def test_the_table_gives_codes_names_statuses_and_properties(tmp_path: Path) -> None:
    write_release(tmp_path / "Loinc_2.83.zip")
    codes = {c.code: c for c in loinc.read_release(tmp_path / "Loinc_2.83.zip")}
    assert list(codes) == [HBA1C, GLUCOSE, DEPRECATED, DISCOURAGED, THIRD_PARTY, DROPPED]
    a1c = codes[HBA1C]
    assert a1c.display == "Hemoglobin A1c/Hemoglobin.total in Blood" and a1c.active
    assert dict(a1c.properties) == {
        "component": "Hemoglobin A1c/Hemoglobin.total", "property": "MFr", "time_aspect": "Pt",
        "system": "Bld", "scale": "Qn", "class": "CHEM", "status": "ACTIVE",
        "short_name": "Hgb A1c MFr Bld", "order_obs": "Both", "example_ucum_units": "%"}
    assert not codes[DEPRECATED].active
    assert codes[DISCOURAGED].active and ("status", "DISCOURAGED") in codes[DISCOURAGED].properties
    assert ("external_copyright", "SYNTH-CR") in codes[THIRD_PARTY].properties


def test_columns_are_found_by_name_and_a_byte_order_mark_is_ignored() -> None:
    data = io.StringIO('\ufeff"STATUS","LONG_COMMON_NAME","LOINC_NUM"\n'
                       '"ACTIVE","Synthetic analyte","99994-1"\n')
    assert [c.code for c in loinc.read_table(data)] == ["99994-1"]


@pytest.mark.parametrize(("table", "error"), [
    ('"LOINC_NUM","STATUS"\n"99994-1","ACTIVE"\n', "no column LONG_COMMON_NAME"),
    ('"LOINC_NUM","LONG_COMMON_NAME","STATUS"\n"not-a-code","x","ACTIVE"\n', "row 2"),
    ('"LOINC_NUM","LONG_COMMON_NAME","STATUS"\n"99994-1","x","ACTIVE"\n"99994-1","y","ACTIVE"\n',
     "appears twice"),
    ('"LOINC_NUM","LONG_COMMON_NAME","STATUS"\n"99994-1","' + "x" * 501 + '","ACTIVE"\n',
     "never shortened"),
    ('"LOINC_NUM","LONG_COMMON_NAME","STATUS"\n"99994-1","x","RETIRED"\n', "unknown status"),
])
def test_a_table_in_another_shape_is_an_error_not_skipped(table: str, error: str) -> None:
    with pytest.raises(ValueError, match=error):
        list(loinc.read_table(io.StringIO(table)))


def test_a_file_that_isnt_the_pinned_release_is_refused(tmp_path: Path) -> None:
    pin = write_release(tmp_path / "Loinc_2.83.zip")
    assert fetch.local_release(pin, tmp_path) == tmp_path / "Loinc_2.83.zip"
    with pytest.raises(fetch.ChecksumMismatch, match="MD5"):
        fetch.local_release(replace(pin, md5="0" * 32), tmp_path)
    # Both must match: a right MD5 with a wrong SHA-256 is refused, and so is a release
    # whose SHA-256 isn't pinned yet (fail closed).
    with pytest.raises(fetch.ChecksumMismatch, match="SHA-256"):
        fetch.local_release(replace(pin, sha256="0" * 64), tmp_path)
    with pytest.raises(fetch.ChecksumMismatch, match="not pinned"):
        fetch.local_release(replace(pin, sha256=None), tmp_path)
    with pytest.raises(fetch.NotInCache):
        fetch.local_release(pin, tmp_path / "empty")


def test_the_pin_is_the_registered_md5_and_the_shared_files_sha256() -> None:
    assert fetch.LOINC.file_name == "Loinc_2.83.zip" and fetch.LOINC.version == "2.83"
    assert fetch.LOINC.md5 == "057ddf203164705d5a4c3604257060a4"     # DECISIONS' register line
    assert fetch.LOINC.sha256 == (                                   # pending Vimal's confirmation
        "077a0718e87d8309ffe3a673f75b836a8e783dc36a646413ef97c71c12eab27e")


def test_the_command_refuses_a_wrong_file_before_touching_the_database(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    pin = write_release(tmp_path / "Loinc_2.83.zip")
    monkeypatch.setattr(fetch, "LOINC", replace(pin, md5="0" * 32))

    def no_database() -> None:
        raise AssertionError("a refused file never reaches the database")
    monkeypatch.setattr(terminology, "_engine", no_database)
    assert terminology.main(["loinc", str(tmp_path / "Loinc_2.83.zip")]) == 2
    assert "MD5" in capsys.readouterr().err


# ======================================================================== the load (real DB)
def _migrator() -> Engine:                      # as MIGRATION_DATABASE_URL's shri_migrator
    engine = create_engine(sync_url(), poolclass=NullPool)

    @event.listens_for(engine, "connect")
    def _as_migrator(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("SET ROLE shri_migrator")
        cursor.close()
        dbapi_connection.commit()
    return engine


@pytest.fixture
def as_migrator(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(terminology, "_engine", _migrator)


def _stored(admin_engine: Engine) -> dict[str, Any]:
    with admin_engine.connect() as c:
        return {r.code: r for r in c.execute(text(
            "SELECT c.code, c.display, c.is_active, c.updated_at, c.effective_from, "
            "array(SELECT p.property || '=' || p.value || '#' || p.id FROM "
            "admin.concept_property p WHERE p.concept_id = c.id ORDER BY 1) AS props "
            "FROM admin.concept c JOIN admin.code_system s ON s.id = c.code_system_id "
            "WHERE s.code = 'LOINC'"))}


def _props(row: Any) -> dict[str, str]:
    return dict(p.split("#")[0].split("=", 1) for p in row.props)


@pytest.fixture
def release(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_migrator: None) -> Path:
    path = tmp_path / "Loinc_2.83.zip"
    monkeypatch.setattr(fetch, "LOINC", write_release(path))
    return path


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_the_load_stores_the_table_and_a_rerun_changes_nothing(
        release: Path, admin_engine: Engine, capsys: pytest.CaptureFixture[str]) -> None:
    assert terminology.main(["loinc", str(release)]) == 0
    first = _stored(admin_engine)
    assert {HBA1C, GLUCOSE, DEPRECATED, DISCOURAGED, THIRD_PARTY, DROPPED} <= set(first)
    assert first[HBA1C].display == "Hemoglobin A1c/Hemoglobin.total in Blood"
    assert first[HBA1C].is_active and str(first[HBA1C].effective_from) == "2026-08-19"
    assert _props(first[HBA1C])["example_ucum_units"] == "%"
    assert _props(first[GLUCOSE]) == {"component": "Glucose", "system": "Ser/Plas",
                                      "scale": "Qn", "class": "CHEM", "status": "ACTIVE",
                                      "example_ucum_units": "mg/dL"}
    assert first[DEPRECATED].is_active is False                  # stored, inactive
    assert _props(first[DEPRECATED])["status"] == "DEPRECATED"
    assert first[DISCOURAGED].is_active is True
    with admin_engine.connect() as c:
        system = c.execute(text("SELECT version, license_note FROM admin.code_system "
                                "WHERE code = 'LOINC'")).one()
    assert system.version == "2.83" and "LOINC license" in system.license_note

    capsys.readouterr()
    assert terminology.main(["loinc", str(release)]) == 0
    assert _stored(admin_engine) == first                         # updated_at and ids too
    assert ("'added': 0, 'changed': 0, 'retired': 0, 'properties_added': 0, "
            "'properties_removed': 0") in capsys.readouterr().err


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_a_later_release_deprecates_drops_and_changes_codes_without_deleting_any(
        release: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        admin_engine: Engine) -> None:
    assert terminology.main(["loinc", str(release)]) == 0
    before = _stored(admin_engine)
    later = [r for r in ROWS if r["LOINC_NUM"] != DROPPED]
    later = [{**r, "STATUS": "DEPRECATED"} if r["LOINC_NUM"] == DISCOURAGED else
             {**r, "EXAMPLE_UCUM_UNITS": "mmol/L"} if r["LOINC_NUM"] == GLUCOSE else r
             for r in later]
    (tmp_path / "later").mkdir()
    monkeypatch.setattr(fetch, "LOINC", write_release(tmp_path / "later" / "Loinc.zip", later))
    assert terminology.main(["loinc", str(tmp_path / "later" / "Loinc.zip")]) == 0
    after = _stored(admin_engine)
    assert after[DROPPED].is_active is False                      # kept, inactive
    assert _props(after[DROPPED]) == _props(before[DROPPED])      # with what it had
    assert after[DISCOURAGED].is_active is False
    assert _props(after[GLUCOSE])["example_ucum_units"] == "mmol/L"
    assert after[HBA1C] == before[HBA1C]                          # untouched
    monkeypatch.setattr(fetch, "LOINC", write_release(release))   # and back again
    assert terminology.main(["loinc", str(release)]) == 0
    assert _stored(admin_engine)[DROPPED].is_active is True


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_a_wrong_file_is_never_loaded(release: Path, monkeypatch: pytest.MonkeyPatch,
                                      admin_engine: Engine) -> None:
    assert terminology.main(["loinc", str(release)]) == 0
    before = _stored(admin_engine)
    release.write_bytes(release_bytes([_row(HBA1C, "Tampered name")]))   # same name, new bytes
    assert terminology.main(["loinc", str(release)]) == 2
    assert _stored(admin_engine) == before


# ===================================================== `all`: with and without the LOINC file
@pytest.fixture
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, as_migrator: None) -> Path:
    """A cache holding the fixture ICD-10-CM and RxNorm releases (pinned to them, so ``all``
    needs no download), and no LOINC file."""
    cache = tmp_path / "cache"
    cache.mkdir()
    for name, attr, members in (
            ("2026-code-descriptions-tabular-order.zip", "ICD10CM",
             {fetch.ICD10CM_MEMBER: "\n".join(ORDER_FILE).encode("latin-1")}),
            ("RxNorm_full_prescribe_10052026.zip", "RXNORM",
             {f"rrf/{f.name}": f.read_bytes() for f in DATA.iterdir()})):
        with zipfile.ZipFile(cache / name, "w") as z:
            for member, data in members.items():
                z.writestr(member, data)
        monkeypatch.setattr(fetch, attr, fetch.Pinned(
            f"https://releases.test/{name}", name,
            hashlib.sha256((cache / name).read_bytes()).hexdigest()))
    monkeypatch.setenv(fetch.CACHE_ENV, str(cache))

    def offline(*_: Any, **__: Any) -> None:
        raise AssertionError("the cached releases need no download, and LOINC never one")
    monkeypatch.setattr(httpx.Client, "stream", offline)
    return cache


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_all_without_the_loinc_file_loads_the_rest_and_says_so(
        cache: Path, admin_engine: Engine, capsys: pytest.CaptureFixture[str]) -> None:
    before = _stored(admin_engine)
    assert terminology.main(["all"]) == 0
    err = capsys.readouterr().err
    assert "loaded ICD-10-CM" in err and "loaded RxNorm" in err
    assert (f"LOINC 2.83 not in the cache: copy Loinc_2.83.zip to {cache} and run again; "
            "skipped") in err
    assert _stored(admin_engine) == before


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
def test_all_loads_loinc_from_the_cache_and_refuses_a_wrong_file(
        cache: Path, monkeypatch: pytest.MonkeyPatch, admin_engine: Engine,
        capsys: pytest.CaptureFixture[str]) -> None:
    pin = write_release(cache / "Loinc_2.83.zip")
    monkeypatch.setattr(fetch, "LOINC", replace(pin, md5="0" * 32))
    assert terminology.main(["all"]) == 1                         # nothing loaded at all
    assert "MD5" in capsys.readouterr().err
    monkeypatch.setattr(fetch, "LOINC", pin)
    assert terminology.main(["all"]) == 0
    assert "loaded LOINC 2.83" in capsys.readouterr().err
    assert _stored(admin_engine)[HBA1C].is_active


# ======================================================= the API reads them (as code search)
@pytest.fixture
async def app_db(admin_engine: Engine) -> AsyncIterator[Any]:
    database = Database(Settings(database_url=SecretStr(TEST_DATABASE_URL or "")))
    switch_to_role(database.engine.sync_engine, "shri_app")
    tenant = make_tenant(admin_engine)
    async with database.tenant_session(tenant, tenant) as s:
        yield s
    await database.dispose()


@pytest.fixture
def loaded(release: Path) -> Iterator[None]:
    assert terminology.main(["loinc", str(release)]) == 0
    yield


@pytest.mark.db
@SKIP_WITHOUT_DATABASE
async def test_shri_app_finds_lab_codes_by_code_and_name(loaded: None, app_db: Any,
                                                       app_engine: Engine) -> None:
    by_code, _ = await terms.search(app_db, "loinc", HBA1C)
    assert by_code[0].code == HBA1C and by_code[0].position.rank == 0
    assert by_code[0].display == "Hemoglobin A1c/Hemoglobin.total in Blood"
    by_name, _ = await terms.search(app_db, "loinc", "glucose serum")
    assert by_name[0].code == GLUCOSE
    deprecated, _ = await terms.search(app_db, "loinc", DEPRECATED)
    assert deprecated == []                                       # only active codes
    with app_engine.connect() as c:
        units = c.execute(text(
            "SELECT p.value FROM admin.concept c JOIN admin.concept_property p "
            "ON p.concept_id = c.id JOIN admin.code_system s ON s.id = c.code_system_id "
            "WHERE s.code = 'LOINC' AND c.code = :c AND p.property = 'example_ucum_units'"),
            {"c": HBA1C}).scalar_one()
    assert units == "%"
