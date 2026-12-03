"""Fetching the pinned code releases (``python -m app.db.terminology all``): ICD-10-CM and RxNorm
in one step, for after a demo reset, when diagnosis and drug search are empty.

Each release is pinned by its official URL and SHA-256, checked when the file is first fetched.
A file is downloaded once into a local cache folder (``SHRI_TERMINOLOGY_CACHE``, or
``~/.cache/shri-terminology``) and reused while its checksum still matches; a download that
doesn't match is refused and never cached. The loads are re-runnable, so running it again
changes nothing. A new release means a new pin here, in a reviewed PR.

Only public releases, with no licence and no sign-in, are downloaded: CMS's ICD-10-CM (public
domain) and NLM's RxNorm Current Prescribable Content (no licence, D75). LOINC (the LOINC license,
register line in DECISIONS) needs a loinc.org sign-in, so it is never downloaded: the release
file is put in the cache folder by hand (``LOINC``, ``local_release``) and checked the same way.
"""
from __future__ import annotations

import hashlib
import os
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import httpx

from app.db.terminology import icd10cm, rxnorm

#: No release is near this; a download that grows past it is refused.
MAX_BYTES = 200 * 1024 * 1024
CACHE_ENV = "SHRI_TERMINOLOGY_CACHE"


@dataclass(frozen=True)
class Pinned:
    url: str
    file_name: str
    sha256: str


#: ICD-10-CM FY2026 (CMS, the code descriptions in tabular order; in effect from 1 Oct 2025).
ICD10CM = Pinned("https://www.cms.gov/files/zip/2026-code-descriptions-tabular-order.zip",
                 "2026-code-descriptions-tabular-order.zip",
                 "55a9124a27ca78a4a5c41e1101eda064ec2e08d105ff9e78d1fbd1a83298ef11")
ICD10CM_MEMBER = "icd10cm_order_2026.txt"
#: RxNorm Current Prescribable Content, the 2 Nov 2026 release (NLM keeps each dated file).
RXNORM = Pinned("https://download.nlm.nih.gov/rxnorm/RxNorm_full_prescribe_11022026.zip",
                "RxNorm_full_prescribe_11022026.zip",
                "c742a6c4b2995194aa3479400e08a7c1ad707178bfc80fe9c8cd7afa693ae987")
RXNORM_VERSION = date(2026, 11, 2)


class ChecksumMismatch(Exception):
    """The file isn't the pinned release: never cached, never loaded."""


@dataclass(frozen=True)
class LocalPinned:
    """A release that is never downloaded (it needs a sign-in), only read from the cache."""
    file_name: str
    version: str
    released: date
    md5: str
    sha256: str | None


#: LOINC 2.83, released 2026-08-19 (Regenstrief). The MD5 is the file's, as the licence
#: register records it (DECISIONS, the LOINC 2.83 line). The SHA-256 was computed from the
#: shared file once its MD5 matched (3 Dec 2026); it is **pending Vimal's confirmation** and
#: goes into the register line with it. **Both must match.** A pin without a SHA-256 loads
#: nothing (fail closed): an MD5 alone guards against a wrong or damaged file, not a crafted one.
LOINC = LocalPinned("Loinc_2.83.zip", "2.83", date(2026, 8, 19),
                    md5="057ddf203164705d5a4c3604257060a4",
                    # pending Vimal's confirmation (#85)
                    sha256="077a0718e87d8309ffe3a673f75b836a8e783dc36a646413ef97c71c12eab27e")


class NotInCache(Exception):
    """The release file isn't in the cache folder (it is never downloaded)."""


def cache_dir() -> Path:
    return Path(os.environ.get(CACHE_ENV) or Path.home() / ".cache" / "shri-terminology")


def _digest(path: Path, algorithm: str) -> str:
    # MD5 only to compare with the checksum a publisher gives (LOINC), never alone once a
    # SHA-256 is pinned.
    digest = hashlib.new(algorithm, usedforsecurity=algorithm != "md5")
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _sha256(path: Path) -> str:
    return _digest(path, "sha256")


def local_release(pinned: LocalPinned, cache: Path) -> Path:
    """The cached release file, checked against its pins: ``NotInCache`` if it isn't there,
    ``ChecksumMismatch`` if it isn't the pinned release (never loaded)."""
    target = cache / pinned.file_name
    if not target.is_file():
        raise NotInCache(str(target))
    return check_local(target, pinned)


def check_local(target: Path, pinned: LocalPinned) -> Path:
    """``target`` if it is the pinned release (its MD5 and its SHA-256 both match), else
    ``ChecksumMismatch``. A release whose SHA-256 isn't pinned yet is refused."""
    got = _digest(target, "md5")
    if got != pinned.md5:
        raise ChecksumMismatch(f"{target}: MD5 {got}, pinned {pinned.md5}")
    if pinned.sha256 is None:
        raise ChecksumMismatch(f"{target}: SHA-256 not pinned yet (record it from the shared "
                               "file in fetch.py, in a reviewed PR); not loaded")
    got = _sha256(target)
    if got != pinned.sha256:
        raise ChecksumMismatch(f"{target}: SHA-256 {got}, pinned {pinned.sha256}")
    return target


def fetch(pinned: Pinned, cache: Path, transport: httpx.BaseTransport | None = None) -> Path:
    """The cached release, downloaded first if it isn't cached with the pinned checksum."""
    cache.mkdir(parents=True, exist_ok=True)
    target = cache / pinned.file_name
    if target.exists() and _sha256(target) == pinned.sha256:
        return target
    part = target.with_name(target.name + ".part")
    try:
        with httpx.Client(transport=transport, follow_redirects=True, timeout=120) as client, \
                client.stream("GET", pinned.url) as r, part.open("wb") as out:
            r.raise_for_status()
            size = 0
            for block in r.iter_bytes(1 << 20):
                size += len(block)
                if size > MAX_BYTES:
                    raise ChecksumMismatch(f"{pinned.file_name}: larger than any release")
                out.write(block)
        got = _sha256(part)
        if got != pinned.sha256:
            raise ChecksumMismatch(f"{pinned.file_name}: SHA-256 {got}, pinned {pinned.sha256}")
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)
    return target


def icd10cm_codes(release: Path, member: str = ICD10CM_MEMBER) -> tuple[int, list[icd10cm.Code]]:
    """The fiscal year and the codes of the order file inside CMS's zip."""
    with zipfile.ZipFile(release) as z:
        text = z.read(member).decode("latin-1")
    return icd10cm.release_year(Path(member)), list(icd10cm.read_order_file(text.splitlines()))


def rxnorm_release(release: Path, version: date = RXNORM_VERSION) -> rxnorm.Release:
    return rxnorm.read_release(release, version)
