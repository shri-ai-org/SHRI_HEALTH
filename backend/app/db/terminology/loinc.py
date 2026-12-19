"""LOINC 2.83 into admin.concept, for lab codes (D125, D127; the register line in DECISIONS).

LOINC is free under the LOINC license (Regenstrief Institute), which Vimal accepted at loinc.org
for Shri Health on 1 Dec 2026. Its conditions, as the register records them:
- the attribution notice (the root ``NOTICE``) wherever LOINC content is shown;
- LOINC content is never modified: each code, name and attribute is stored exactly as the
  release gives it (a value too long for its column is an error, never shortened);
- no other vocabulary is built from it;
- the table is loaded like ICD-10-CM and RxNorm and never committed to the repository. The
  release needs a loinc.org sign-in, so it is never downloaded here: it is read from the
  terminology cache (``fetch.LOINC``), checked against its pinned MD5 and SHA-256 (both must
  match; nothing loads until the SHA-256 is pinned), and a file that doesn't match is refused.

The loader reads the main table, ``LoincTable/Loinc.csv`` in the release zip (comma-separated,
every field quoted, a header row; a field may hold a line break). One concept per LOINC_NUM;
the display is LONG_COMMON_NAME. Only that member is read: the zip's other files (about 90,
including a same-named copy under AccessoryFiles/) are never opened, and nothing is extracted.
What each STATUS does (rows in 2.83's 112,405):
  ACTIVE       (99,737)  stored active
  TRIAL        ( 5,436)  stored active
  DISCOURAGED  ( 2,224)  stored active
  DEPRECATED   ( 5,008)  stored inactive, never deleted (results keep their codes)
  anything else          the whole release is refused (a new status is a reviewed change)
The status is also kept as a property. Properties, one row each, when the release gives a value:
  component           COMPONENT            ("Hemoglobin A1c/Hemoglobin.total")
  property            PROPERTY             ("MFr")
  time_aspect         TIME_ASPCT           ("Pt")
  system              SYSTEM               ("Bld")
  scale               SCALE_TYP            ("Qn")
  method              METHOD_TYP
  class               CLASS                ("CHEM")
  status              STATUS               (ACTIVE, TRIAL, DISCOURAGED, DEPRECATED)
  short_name          SHORTNAME
  order_obs           ORDER_OBS            (Order, Observation, Both, Subset)
  example_ucum_units  EXAMPLE_UCUM_UNITS   ("%")
  external_copyright  EXTERNAL_COPYRIGHT_LINK: the code carries third-party content under its
                      own copyright (LOINC license section on third-party content), so a screen
                      can tell before showing it

A re-run of the same release changes nothing (no row is written that is already as the release
gives it). A code a later release drops, or deprecates, is made inactive, never deleted.
"""
from __future__ import annotations

import csv
import io
import re
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.db.models import MAPPERS, systems

LICENCE_NOTE = ("LOINC (Regenstrief Institute), under the LOINC license (loinc.org/license): free "
                "of charge; content unmodified; attribution in NOTICE wherever it is shown")
#: The main table inside the release zip (any folder above it is allowed).
TABLE = "LoincTable/Loinc.csv"
#: (property name, LOINC column), in the order the docstring lists them.
PROPERTIES = (("component", "COMPONENT"), ("property", "PROPERTY"),
              ("time_aspect", "TIME_ASPCT"), ("system", "SYSTEM"), ("scale", "SCALE_TYP"),
              ("method", "METHOD_TYP"), ("class", "CLASS"), ("status", "STATUS"),
              ("short_name", "SHORTNAME"), ("order_obs", "ORDER_OBS"),
              ("example_ucum_units", "EXAMPLE_UCUM_UNITS"),
              ("external_copyright", "EXTERNAL_COPYRIGHT_LINK"))
#: The name shown, first one the row has: LONG_COMMON_NAME always, in a released table.
DISPLAY_COLUMNS = ("LONG_COMMON_NAME", "DISPLAYNAME", "SHORTNAME", "COMPONENT")
REQUIRED = ("LOINC_NUM", "STATUS", "LONG_COMMON_NAME")
ACTIVE_STATUSES = frozenset({"ACTIVE", "TRIAL", "DISCOURAGED"})
INACTIVE_STATUSES = frozenset({"DEPRECATED"})
_CODE = re.compile(r"^\d{1,8}-\d$")
#: admin.concept.code, admin.concept.display, admin.concept_property.value.
CODE_MAX, TEXT_MAX = 64, 500

M = MAPPERS


@dataclass(frozen=True)
class Code:
    code: str
    display: str
    status: str
    properties: tuple[tuple[str, str], ...]

    @property
    def active(self) -> bool:
        return self.status not in INACTIVE_STATUSES


def table_member(z: zipfile.ZipFile) -> str:
    """The one ``LoincTable/Loinc.csv`` in the zip."""
    found = [n for n in z.namelist() if n == TABLE or n.endswith("/" + TABLE)]
    if len(found) != 1:
        raise ValueError(f"{z.filename}: expected one {TABLE} in the release, found "
                         f"{len(found)}")
    return found[0]


def read_table(lines: Iterable[str]) -> Iterator[Code]:
    """Every row of Loinc.csv. A missing column the loader needs, a code in another shape or a
    value too long for its column is an error naming the row, not skipped."""
    # Free-text columns (definitions, survey text) can be longer than csv's default limit.
    csv.field_size_limit(max(csv.field_size_limit(), 16 * 1024 * 1024))
    reader = csv.reader(lines)
    header = next(reader, None)
    if header is None:
        raise ValueError(f"{TABLE}: empty")
    # A byte order mark is dropped by utf-8-sig; one left before the first quote is not.
    columns = {name.lstrip("\ufeff").strip().strip('"').upper(): i
               for i, name in enumerate(header)}
    missing = [c for c in REQUIRED if c not in columns]
    if missing:
        raise ValueError(f"{TABLE}: no column {', '.join(missing)} (not LOINC's table format)")

    def get(row: list[str], column: str) -> str:
        i = columns.get(column)
        return row[i].strip() if i is not None and i < len(row) else ""

    seen: set[str] = set()
    for number, row in enumerate(reader, start=2):
        if not any(field.strip() for field in row):
            continue
        code = get(row, "LOINC_NUM")
        if not _CODE.match(code):
            raise ValueError(f"{TABLE} row {number}: {code!r} is not a LOINC code")
        if code in seen:
            raise ValueError(f"{TABLE} row {number}: {code} appears twice")
        seen.add(code)
        display = next((v for v in (get(row, c) for c in DISPLAY_COLUMNS) if v), "")
        status = get(row, "STATUS").upper()
        if not display or not status:
            raise ValueError(f"{TABLE} row {number}: {code} has no name or no status")
        if status not in ACTIVE_STATUSES | INACTIVE_STATUSES:
            raise ValueError(f"{TABLE} row {number}: {code} has an unknown status {status!r}")
        props = tuple((name, value) for name, column in PROPERTIES
                      if (value := get(row, column)))
        for value in (display, *(v for _, v in props)):
            if len(value) > TEXT_MAX:
                raise ValueError(f"{TABLE} row {number}: {code} has a value longer than "
                                 f"{TEXT_MAX} characters; LOINC content is never shortened")
        yield Code(code, display, status, props)


def read_release(release: Path) -> list[Code]:
    """The codes of the release zip's main table. The caller has checked the zip's checksum."""
    with zipfile.ZipFile(release) as z, z.open(table_member(z)) as f:
        return list(read_table(io.TextIOWrapper(f, encoding="utf-8-sig", newline="")))


def _copy(db: Session, table: str, columns: str, rows: list[tuple[Any, ...]]) -> None:
    """COPY ``rows`` into a temporary table, on the session's own connection and transaction."""
    raw = db.connection().connection.driver_connection
    if raw is None:
        raise RuntimeError("no database connection to copy into")
    with raw.cursor() as cursor, cursor.copy(f"COPY {table} ({columns}) FROM STDIN") as copy:
        for row in rows:
            copy.write_row(row)


def load(db: Session, codes: list[Code], version: str, released: date) -> dict[str, int]:
    """Loads the codes in the session's transaction; the caller commits. Returns counts.

    The release goes into two temporary tables (session-local, dropped at commit) by COPY: a
    full release is about 110,000 codes and 1.2 million properties, far over the 65,535 bind
    parameters of one statement. Every write then compares with what is stored, so a re-run of
    the same release writes nothing, ``updated_at`` included."""
    cs = M["code_system"]
    system_id = db.execute(select(cs.id).where(cs.uri == systems.LOINC)).scalar_one()
    db.execute(text(
        "UPDATE admin.code_system SET version = :v, license_note = :n, updated_at = now() "
        "WHERE id = :s AND (version, license_note) IS DISTINCT FROM (:v, :n)"),
        {"v": version, "n": LICENCE_NOTE, "s": system_id})
    db.execute(text("CREATE TEMPORARY TABLE loinc_release (code text PRIMARY KEY, "
                    "display text NOT NULL, active boolean NOT NULL) ON COMMIT DROP"))
    db.execute(text("CREATE TEMPORARY TABLE loinc_release_property (code text NOT NULL, "
                    "property text NOT NULL, value text NOT NULL) ON COMMIT DROP"))
    _copy(db, "loinc_release", "code, display, active",
          [(c.code, c.display, c.active) for c in codes])
    _copy(db, "loinc_release_property", "code, property, value",
          [(c.code, name, value) for c in codes for name, value in c.properties])
    params = {"s": system_id, "released": released}
    written = db.execute(text(
        "INSERT INTO admin.concept AS c (id, code_system_id, code, display, is_active, "
        "effective_from) "
        "SELECT gen_random_uuid(), :s, r.code, r.display, r.active, :released "
        "FROM loinc_release r "
        "ON CONFLICT (code_system_id, code) DO UPDATE SET display = EXCLUDED.display, "
        "is_active = EXCLUDED.is_active, updated_at = now() "
        "WHERE (c.display, c.is_active) IS DISTINCT FROM (EXCLUDED.display, EXCLUDED.is_active) "
        "RETURNING (xmax = 0) AS added"), params).all()
    retired = len(db.execute(text(
        "UPDATE admin.concept SET is_active = false, updated_at = now() "
        "WHERE code_system_id = :s AND is_active "
        "AND code NOT IN (SELECT code FROM loinc_release) RETURNING id"), params).all())
    # Properties of the codes in this release only: a dropped code keeps what it had.
    removed = len(db.execute(text(
        "DELETE FROM admin.concept_property p USING admin.concept c "
        "WHERE p.concept_id = c.id AND c.code_system_id = :s "
        "AND c.code IN (SELECT code FROM loinc_release) "
        "AND NOT EXISTS (SELECT 1 FROM loinc_release_property r WHERE r.code = c.code "
        "AND r.property = p.property AND r.value = p.value) RETURNING p.id"), params).all())
    added_props = len(db.execute(text(
        "INSERT INTO admin.concept_property (id, concept_id, property, value) "
        "SELECT gen_random_uuid(), c.id, r.property, r.value FROM loinc_release_property r "
        "JOIN admin.concept c ON c.code_system_id = :s AND c.code = r.code "
        "ON CONFLICT (concept_id, property, value) DO NOTHING RETURNING id"), params).all())
    return {"concepts": len(codes), "inactive": sum(not c.active for c in codes),
            "properties": sum(len(c.properties) for c in codes),
            "added": sum(r.added for r in written), "changed": sum(not r.added for r in written),
            "retired": retired, "properties_added": added_props, "properties_removed": removed}
