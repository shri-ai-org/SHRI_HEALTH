"""python -m app.db.terminology {rxnorm|icd10cm|loinc} <release>: load a terminology release (see
the package docstring). ``python -m app.db.terminology all``: fetch the pinned ICD-10-CM and
RxNorm releases (checksum-verified, cached) and load both, then LOINC from the cache when its
pinned release is there (it is never downloaded; app.db.terminology.fetch)."""
from __future__ import annotations

import os
import re
import sys
import zipfile
from collections.abc import Callable
from datetime import date
from pathlib import Path

import httpx
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.db.seed.__main__ import bypasses_rls
from app.db.terminology import fetch, icd10cm, loinc, rxnorm

#: The date in an NLM release name: RxNorm_full_prescribe_10052026.zip is 2026-10-05.
RELEASE_DATE = re.compile(r"(\d{2})(\d{2})(\d{4})")


USAGE = ("usage: python -m app.db.terminology rxnorm <release .zip or rrf folder>\n"
         "       python -m app.db.terminology icd10cm <icd10cm_order_YYYY.txt>\n"
         "       python -m app.db.terminology loinc <Loinc_2.83.zip>\n"
         "       python -m app.db.terminology all    (fetch the pinned releases, load them, "
         "and LOINC from the cache)")


def _engine() -> Engine | None:
    url = os.environ.get("MIGRATION_DATABASE_URL")
    if not url:
        print("MIGRATION_DATABASE_URL is not set (the loader runs as shri_migrator)",
              file=sys.stderr)
        return None
    return create_engine(make_url(url).set(drivername="postgresql+psycopg"), poolclass=NullPool)


def _run(engine: Engine, load: Callable[[Session], dict[str, int]]) -> dict[str, int] | None:
    try:
        with Session(engine) as db, db.begin():
            if bypasses_rls(db):
                print("refusing to load as a role that bypasses row-level security; use "
                      "shri_migrator", file=sys.stderr)
                return None
            return load(db)
    finally:
        engine.dispose()


def loinc_skipped(cache: Path) -> str:
    return (f"LOINC {fetch.LOINC.version} not in the cache: copy {fetch.LOINC.file_name} to "
            f"{cache} and run again; skipped")


def _load_loinc(db: Session, codes: list[loinc.Code]) -> dict[str, int]:
    return loinc.load(db, codes, fetch.LOINC.version, fetch.LOINC.released)


def load_all() -> int:
    """The pinned ICD-10-CM and RxNorm releases, fetched into the cache if needed, and LOINC
    when its release is in the cache (never downloaded: without it, a notice and the rest load
    as before), each loaded in its own transaction. Nothing is loaded unless every file there
    is the pinned one: a LOINC file that doesn't match its pin stops the whole run."""
    cache = fetch.cache_dir()
    labs: list[loinc.Code] | None = None
    try:
        codes_zip = fetch.fetch(fetch.ICD10CM, cache)
        drugs_zip = fetch.fetch(fetch.RXNORM, cache)
        year, codes = fetch.icd10cm_codes(codes_zip)
        try:
            labs = loinc.read_release(fetch.local_release(fetch.LOINC, cache))
        except fetch.NotInCache:
            labs = None
    except (fetch.ChecksumMismatch, httpx.HTTPError, OSError, ValueError,
            zipfile.BadZipFile) as refused:
        print(f"not loaded: {refused}", file=sys.stderr)
        return 1
    loads: list[tuple[Callable[[Session], dict[str, int]], str]] = [
        (lambda db: icd10cm.load(db, codes, date(year - 1, 10, 1)), f"ICD-10-CM FY{year}"),
        (lambda db: rxnorm.load(db, fetch.rxnorm_release(drugs_zip)),
         f"RxNorm {fetch.RXNORM_VERSION}")]
    if labs is not None:
        loads.append((lambda db: _load_loinc(db, labs), f"LOINC {fetch.LOINC.version}"))
    for load, label in loads:
        engine = _engine()
        if engine is None:
            return 1
        counts = _run(engine, load)
        if counts is None:
            return 1
        print(f"loaded {label}: {counts}", file=sys.stderr)
    if labs is None:
        print(loinc_skipped(cache), file=sys.stderr)
    return 0


def main(argv: list[str]) -> int:
    if argv == ["all"]:
        return load_all()
    if len(argv) != 2 or argv[0] not in ("rxnorm", "icd10cm", "loinc"):
        print(USAGE, file=sys.stderr)
        return 2
    source = Path(argv[1])
    if argv[0] == "loinc":
        # The file must be the pinned release whatever its name (checksums, not the name).
        try:
            labs = loinc.read_release(fetch.check_local(source, fetch.LOINC))
        except (fetch.ChecksumMismatch, OSError, ValueError, zipfile.BadZipFile) as refused:
            print(f"not loaded: {refused}", file=sys.stderr)
            return 2
        engine = _engine()
        if engine is None:
            return 1
        counts = _run(engine, lambda db: _load_loinc(db, labs))
        if counts is None:
            return 1
        print(f"loaded LOINC {fetch.LOINC.version}: {counts}", file=sys.stderr)
        return 0
    if argv[0] == "icd10cm":
        try:
            year = icd10cm.release_year(source)
            codes = list(icd10cm.read_order_file(
                source.read_text(encoding="latin-1").splitlines()))
        except (OSError, ValueError) as refused:
            print(refused, file=sys.stderr)
            return 2
        engine = _engine()
        if engine is None:
            return 1
        # A fiscal year's release takes effect on 1 October of the year before.
        counts = _run(engine, lambda db: icd10cm.load(db, codes, date(year - 1, 10, 1)))
        if counts is None:
            return 1
        print(f"loaded ICD-10-CM FY{year}: {counts}", file=sys.stderr)
        return 0
    found = RELEASE_DATE.search(source.resolve().name if source.suffix == ".zip"
                                else source.resolve().parent.name)
    if not source.exists() or found is None:
        print(f"{source}: not an NLM release (RxNorm_full_prescribe_MMDDYYYY)", file=sys.stderr)
        return 2
    month, day, year = (int(x) for x in found.groups())
    engine = _engine()
    if engine is None:
        return 1
    release = rxnorm.read_release(source, date(year, month, day))
    counts = _run(engine, lambda db: rxnorm.load(db, release))
    if counts is None:
        return 1
    print(f"loaded RxNorm {release.version}: {counts}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
