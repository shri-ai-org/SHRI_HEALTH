"""Real, de-identified DICOM studies on the demo charts, with their precomputed stroke CT results
when they have one (D131, D132, D133; Vimal's #85 7899880010).

**Lorraine Harrington's 2021 head CT** is case-1 of the demo's bleed cases (Vimal's manifest; from
a public head CT collection with expert bleed outlines, Cepeda and García-García, Zenodo
8228847, CC BY 4.0; the licence register, #724): one CT series of 166 slices, and the AI's
outline of the bleed as one more DICOM file, a segmentation in its own series (``overlay``).
It is the study of her 21 June 2021 head CT report (``stroke.py``), and her precomputed bleed
result is TotalSegmentator ``cerebral_bleed``'s (D133 rule 5: the card shows "Precomputed";
every result shows "Research use only, not for diagnosis", the contract's fixed notice).

**The nine new bleed cases** (Vimal's chart spec, PR #870, PATIENTS.md sections 3 and 6), folders
``bleed-087``, ``bleed-062``, ``bleed-095``, ``bleed-098``, ``bleed-076``, ``bleed-073``,
``bleed-019``, ``bleed-009`` and ``bleed-090`` (case numbers 2 to 10), are the head CTs of the
patients in ``bleeds.py`` (n 23 to 31), from the same collection, each with its outline and the
precomputed result of the spec's section 6 table (the only bleed volume on these charts: the
reports and notes quote none). They show the model at its best (overlap 0.60 or more with the
expert outline, chosen for that) and say nothing about how often it is right (``bleeds.py``).
**The four studies without an AI result** (Vimal on #85, 29 Dec), case numbers 11 to 14, have no
precomputed result (``precomputed=()``), so no analysis either: ``gerald-mr-1``, Gerald
Whitaker's brain MRI of 14 March 2019 (``stroke.py``); ``leonard-mr-1``, Leonard Haskins's
outside brain MRI of 15 May 2023, the hospital's, the day after his stroke (``stroke.py``, the
report appended after the others so no report ID moved); ``linda-mr-1``, Linda Thompson's lumbar
MRI of 10 March 2026, and ``maria-ct-1``, Maria Gonzalez's low-dose chest CT of 22 September 2026
(``results.py``, whose pictures for those two reports are now skipped: ``Study.pictures``).
**The three mammograms** (Vimal's chart spec, PR #870, PATIENTS.md section 5), folders
``mammo-00039``, ``mammo-00051`` and ``mammo-01671`` (case numbers 15 to 17, from CBIS-DDSM,
TCIA, CC BY 3.0; each the craniocaudal and mediolateral oblique views of one breast), are the
outside mammograms of the breast cancer patients in ``breast_stroke.py``: Nadia Rosenthal's
right breast of 4 February 2025, Carol Hendricks's left breast of 8 August 2023 and Beatriz
Salcedo's left breast of 1 September 2026. Like the four above they have no precomputed result
and no analysis: no AI is run on them, and none is shown. ``PENDING_CASES`` (folders the
manifest may list before their charts exist: each must still carry a valid credit, and is then
skipped with one log line naming the folder, none of its files read and nothing written) is
empty since they moved into ``CASES``; the mechanism stays for the next case that arrives ahead
of its chart.
**The four lung CTs** (the same spec's section 7, D144), folders ``lung-0163``, ``lung-0267``,
``lung-0610`` and ``lung-0905`` (case numbers 18 to 21, from LIDC-IDRI, TCIA, CC BY 3.0), are the
outside chest CTs of the lung cancer patients in ``lung.py``: Yvonne Hartigan's of 18 March 2025,
Estelle Pomeroy's of 6 August 2024, Desmond Brannigan's of 10 February 2026 and Anita
Deshpande's of 6 October 2026. Each has TotalSegmentator's lung nodule result, computed ahead of
time as every lung result is (D144), with its outline, and its finished analysis (6). A case
in ``CASES`` that the manifest doesn't list is simply not loaded.

**The files are never in the repository (D131).** They are in Vimal's private cases folder on
each demo server, with its ``manifest.json``, which the deploy kit mounts read-only into the
seed's runs as ``SEED_CASES_DIR``. The manifest lists each case: its folder, the original Study
and Series Instance UIDs, the credit (the contract's ``ImagingAttribution``) and every file with
its SHA-256 and size, and optionally the AI outline (``overlay``: the file, its SHA-256 and
size, and its own Series Instance UID). ``case_manifest()`` reads it and refuses it, with
``ManifestMismatch``, when a file is missing, isn't the file the manifest pins, isn't a DICOM
file of the listed study and series, or repeats an instance; or when a case is neither one this
module knows (``CASES``) nor one waiting for its chart (``PENDING_CASES``, skipped). So a
changed file never reaches a chart. The check keeps each file's path, SHA-256 and header, never
its bytes: a case's files are read again, and checked again, only when that case is stored, one
case at a time (Vimal on #85, 2 Jan: every case held at once went past the reset's 1 GB).
With no ``SEED_CASES_DIR`` (development, CI) there are no studies and nothing is written.

**How a case is loaded,** in one transaction, as shri_migrator in the demo clinic, as the demo
doctor, after ``results``, ``stroke``, ``bleeds``, ``breast_stroke`` and ``lung``:

1. every UID the files (and the outline) carry is replaced, in place and at the same length,
   as the imaging import does (``dicom.reidentify``, D132: each import is stored under its own
   UIDs). The seed's new UIDs are derived from the clinic and the original (``seed_uid``), not
   random, so a reset, which empties the database but not the image store, stores the same
   instances again under the same UIDs and the store keeps one copy;
2. the instances and the outline go to the image store (Orthanc, ``ORTHANC_URL``), and the store
   must then hold every one of them under the new study, or nothing is written;
3. each file is kept encrypted in the file store (``store_generated``, purpose ``imaging``, as
   the report images: from the vetted private folder, never uploaded or scanned), under fixed
   IDs: what an earlier reset left under those keys is removed first (no row points at it), so
   the store keeps one copy; they are the study's source files;
4. the ``ImagingStudy`` row (``create_imaging_study``), on the case's report (``report_id``),
   at the main office, with the D132 mismatch reason (the headers carry a placeholder name,
   not the patient's) and the credit;
5. the precomputed result, when the case has one (``admin.imaging_analysis_precomputed``), with the
   outline's series in the store as its ``overlay_series_uid`` when it has one. The study's series
   and instance counts are the CT's own (the outline is the result's, not an image of the study);
6. the finished analysis of that result (``admin.imaging_analysis``), as "Run stroke CT
   analysis" would leave it (Vimal's #85 8084564789; Anand's terms of 27 Dec): copied from the
   precomputed row in the database, so its values are the ones above and nothing else is read;
   ``succeeded``, ``precomputed``, requested by the demo doctor, **not acknowledged**, with its
   succeeded operation (``ai.imaging-analysis``), both under fixed IDs. Every read of it carries
   the contract's fixed notice, "Research use only, not for diagnosis" (D133).

A study already on the chart is skipped, so a second run changes nothing, except that a missing
analysis (6) is added: a server seeded before it gets it on its next seed run, without a reset.
The image store and the file store with its key service must be configured when the manifest
lists a case; otherwise the seed stops before writing anything.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import logging
import os
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import Engine, null, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.db import TENANT_ID_INFO_KEY
from app.core.deps import CLINIC_A, FACILITY_A
from app.db.imaging_studies import ImagingStudyIn, create_imaging_study
from app.db.models import MAPPERS
from app.db.seed import bleeds, breast_stroke, cohort, lung, results, stroke
from app.db.seed.demo import PATIENT
from app.db.seed.history import DOCTOR_USER, _as_user
from app.db.seed.images import ManifestMismatch, SeedFiles, seed_files
from app.db.seed.starter import sid
from app.modules.ai.imaging_analyses import OPERATION_KIND, RESULT_TYPE
from app.modules.files.storage import storage_key, store_generated
from app.modules.imaging import dicom
from app.modules.imaging.config import orthanc_settings
from app.modules.imaging.orthanc import HttpImageStore

M = MAPPERS
logger = logging.getLogger(__name__)

#: The folder the deploy kit mounts read-only; unset: no studies.
FOLDER_VARIABLE = "SEED_CASES_DIR"
#: One DICOM file, at most the file service's `dicom-import` limit (D132).
FILE_MAX = 100 * 1024 * 1024
#: The contract's attribution limits (``ImagingAttribution``).
ATTRIBUTION_LIMITS = {"text": 500, "license": 100, "licenseUrl": 500, "sourceUrl": 500,
                      "citation": 1000, "changes": 500}
#: Fixed-ID kinds: the study, its source files (n = the file's place in the manifest, from 1)
#: and its precomputed results (n = the case's number).
CASE_STUDY, CASE_FILE, CASE_PRECOMPUTED = range(88, 91)
#: The finished analysis of each precomputed result and its operation (n as the result's).
CASE_ANALYSIS, CASE_OPERATION = range(103, 105)
#: Room for a case's files: case n's file i is sid(CASE_FILE, n * FILES_PER_CASE + i).
FILES_PER_CASE = 10_000
MISMATCH_REASON = ("An outside image on this chart; the file's header carries a placeholder "
                   "name.")


class CaseStore(Protocol):
    """What the seed needs of the image store (``HttpImageStore`` has both)."""

    async def store(self, instances: Sequence[bytes]) -> None: ...

    async def study(self, study_uid: str) -> list[dict[str, Any]]: ...


@dataclass(frozen=True)
class Precomputed:
    """A result computed ahead of time (D133 rule 5), as Vimal's runner reported it: a bleed's
    volume, or a chest CT's nodule count and its largest nodules (D144: diameter in mm and volume
    in mL each, largest first, at most 20; none outlined is a count of 0 and no nodules)."""
    kind: str
    model_name: str
    model_version: str
    model_license: str
    runtime_seconds: int
    bleed_volume_ml: Decimal | None
    nodule_count: int | None = None
    nodules: tuple[tuple[Decimal, Decimal], ...] = ()

    def nodule_list(self) -> list[dict[str, Any]] | None:
        """The stored ``nodules`` (0060's shape): numbered by place, None unless ``lung``."""
        if self.nodule_count is None:
            return None
        return [{"number": i, "diameterMm": float(d), "volumeMl": float(v)}
                for i, (d, v) in enumerate(self.nodules, start=1)]


@dataclass(frozen=True)
class Case:
    """Which chart, report and precomputed results a case folder belongs to."""
    n: int
    patient: int
    report_code: str
    report_day: dt.date
    description: str
    precomputed: tuple[Precomputed, ...]


def _bleed(n: int, patient: int, day: dt.date, seconds: int, volume: str) -> Case:
    """One of the nine bleed cases: its head CT report and TotalSegmentator's precomputed
    result, the seconds and mL of Vimal's run (PATIENTS.md section 6)."""
    return Case(n, patient, stroke.CT_HEAD, day, "CT head without contrast",
                (Precomputed("bleed", "TotalSegmentator cerebral_bleed", "2.18.0", "Apache-2.0",
                             seconds, Decimal(volume)),))


def _lung(n: int, patient: int, day: dt.date, contrast: bool, seconds: int,
          nodules: tuple[tuple[str, str], ...]) -> Case:
    """One of the lung cancer patients' outside chest CTs (``lung.py``) and TotalSegmentator's
    nodules, computed ahead of time (D144): the seconds, and each nodule's longest diameter in
    mm and volume in mL, largest first (PATIENTS.md section 7)."""
    code = lung.CT_CHEST_CONTRAST if contrast else lung.CT_CHEST
    return Case(n, patient, code, day,
                f"CT chest {'with' if contrast else 'without'} contrast",
                (Precomputed("lung", "TotalSegmentator lung_nodules", "2.18.0", "Apache-2.0",
                             seconds, None, nodule_count=len(nodules),
                             nodules=tuple((Decimal(d), Decimal(v)) for d, v in nodules)),))


def _mammogram(n: int, patient: int, day: dt.date, side: str) -> Case:
    """One of the three mammogram cases: the outside mammogram report of that patient and day
    (``breast_stroke.py``), one breast's two views, no precomputed result."""
    return Case(n, patient, breast_stroke.MAMMOGRAM_SIDE[side], day,
                f"Mammogram, {side} breast, CC and MLO views", ())


#: The cases this seed knows, by the manifest's folder name.
CASES = {
    "lorraine-ct-1": Case(
        1, 22, stroke.CT_HEAD, dt.date(2021, 6, 21), "CT head without contrast",
        (Precomputed("bleed", "TotalSegmentator cerebral_bleed", "2.18.0", "Apache-2.0", 776,
                     Decimal("37.55")),)),
    "bleed-087": _bleed(2, 23, dt.date(2024, 3, 14), 579, "45.68"),     # Marcus Delaney
    "bleed-062": _bleed(3, 24, dt.date(2025, 9, 2), 773, "12.87"),      # Ruth Ashworth
    "bleed-095": _bleed(4, 25, dt.date(2023, 11, 21), 800, "36.45"),    # Victor Lindqvist
    "bleed-098": _bleed(5, 26, dt.date(2022, 5, 9), 766, "180.77"),     # Diane Kowalski
    "bleed-076": _bleed(6, 27, dt.date(2023, 1, 17), 768, "137.20"),    # Samuel Adeyemi
    "bleed-073": _bleed(7, 28, dt.date(2024, 8, 6), 769, "124.26"),     # Helen Marchetti
    "bleed-019": _bleed(8, 29, dt.date(2025, 2, 11), 808, "4.24"),      # Owen Hadley
    "bleed-009": _bleed(9, 30, dt.date(2023, 10, 3), 791, "26.76"),     # Joyce Barrett
    "bleed-090": _bleed(10, 31, dt.date(2024, 6, 25), 798, "51.81"),    # Raymond Ferrante
    # Vimal's four of 29 Dec (#85): the study of a report already on the chart, no AI result.
    "gerald-mr-1": Case(11, 20, stroke.MR_BRAIN, dt.date(2019, 3, 14), "MRI brain", ()),
    "leonard-mr-1": Case(12, 21, stroke.MR_BRAIN, dt.date(2023, 5, 15), "MRI brain", ()),
    "linda-mr-1": Case(13, 3, "30679-5", dt.date(2026, 3, 10), "MRI lumbar spine", ()),
    # LIDC-IDRI-0306; Vimal's run of 31 Dec (#85 8239919224): a finished run that outlined no
    # nodule, so the count is 0, the list empty and there is no outline (D144).
    "maria-ct-1": Case(14, 7, "79086-5", dt.date(2026, 9, 22), "CT chest low dose",
                       (Precomputed("lung", "TotalSegmentator lung_nodules", "2.18.0",
                                    "Apache-2.0", 941, None, nodule_count=0),)),
    # The breast cancer patients' outside mammograms (#870 section 5), no AI result.
    "mammo-00039": _mammogram(15, 33, dt.date(2025, 2, 4), "right"),    # Nadia Rosenthal
    "mammo-00051": _mammogram(16, 34, dt.date(2023, 8, 8), "left"),     # Carol Hendricks
    "mammo-01671": _mammogram(17, 35, dt.date(2026, 9, 1), "left"),     # Beatriz Salcedo
    # The first four lung cancer patients' outside chest CTs (#870 section 7), with Vimal's
    # runs: every nodule outlined stays in the list, the two 3 mm specks no radiologist
    # marked included (false alarms are shown, not hidden).
    "lung-0163": _lung(18, 36, dt.date(2025, 3, 18), True, 675,          # Yvonne Hartigan
                       (("19.3", "3.26"),)),
    "lung-0267": _lung(19, 37, dt.date(2024, 8, 6), False, 1103,         # Estelle Pomeroy
                       (("31.3", "11.78"), ("4.8", "0.08"), ("2.6", "0.01"))),
    "lung-0610": _lung(20, 38, dt.date(2026, 2, 10), False, 1360,        # Desmond Brannigan
                       (("10.1", "0.37"), ("5.1", "0.06"))),
    "lung-0905": _lung(21, 39, dt.date(2026, 10, 6), True, 732,          # Anita Deshpande
                       (("11.3", "0.57"), ("2.9", "0.01"))),
}


#: Folders the manifest may list before their charts exist: each is skipped (its credit still
#: checked) until its chart lands and the folder moves into ``CASES``. Empty since the breast
#: patients' mammograms (PR #870, PATIENTS.md section 5) moved into ``CASES``; kept for the next
#: case that arrives ahead of its chart.
PENDING_CASES: frozenset[str] = frozenset()


@dataclass(frozen=True)
class CaseFile:
    file: str
    sha256: str
    size_bytes: int
    header: dicom.Header
    #: Where the checked file is; its bytes are read again only when its case is stored.
    path: Path

    def read(self) -> bytes:
        """The file's bytes, refused when they are no longer the ones the manifest pins."""
        data = self.path.read_bytes()
        if hashlib.sha256(data).hexdigest() != self.sha256 or len(data) != self.size_bytes:
            raise ManifestMismatch(f"{self.path.parent.name}/{self.file}: changed since the "
                                   "manifest was checked")
        return data


@dataclass(frozen=True)
class SeedCase:
    folder: str
    case: Case
    study_uid: str
    series_uid: str
    attribution: dict[str, str]
    files: tuple[CaseFile, ...]
    #: The AI's outline (a segmentation in its own series), or None.
    overlay: CaseFile | None = None


def configured_folder() -> Path | None:
    value = os.environ.get(FOLDER_VARIABLE, "").strip()
    return Path(value) if value else None


def _attribution(name: str, value: object) -> dict[str, str]:
    if not isinstance(value, dict) or not value.get("text") or not value.get("license"):
        raise ManifestMismatch(f"{name}: attribution needs text and license")
    out: dict[str, str] = {}
    for key, given in value.items():
        limit = ATTRIBUTION_LIMITS.get(key)
        if limit is None or not isinstance(given, str) or not given.strip():
            raise ManifestMismatch(f"{name}: attribution.{key} is not a field it has")
        if len(given.strip()) > limit:
            raise ManifestMismatch(f"{name}: attribution.{key} is over {limit} characters")
        out[key] = given.strip()
    return out


def _file(folder: Path, name: str, entry: dict[str, Any]) -> CaseFile:
    file = entry["file"]
    if Path(file).name != file or file.startswith("."):
        raise ManifestMismatch(f"{name}/{file}: a file name in the folder, not a path")
    path = folder / file
    if not path.is_file():
        raise ManifestMismatch(f"{name}/{file}: missing")
    data = path.read_bytes()
    if (hashlib.sha256(data).hexdigest() != entry["sha256"]
            or len(data) != entry["sizeBytes"] or len(data) > FILE_MAX):
        raise ManifestMismatch(f"{name}/{file}: not the file the manifest pins")
    try:
        header = dicom.read_header(data)
    except dicom.NotDicom:
        raise ManifestMismatch(f"{name}/{file}: not a DICOM file the import can read") from None
    return CaseFile(file, entry["sha256"], len(data), header, path)


def case_manifest(folder: Path | None = None) -> tuple[SeedCase, ...]:
    """The cases of ``folder`` (default: ``SEED_CASES_DIR``), checked; none without one."""
    folder = folder or configured_folder()
    if folder is None:
        return ()
    if not (folder / "manifest.json").is_file():
        raise ManifestMismatch(f"{FOLDER_VARIABLE} has no manifest.json")
    listed = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["cases"]
    cases: list[SeedCase] = []
    for entry in listed:
        name = entry["folder"]
        if name in PENDING_CASES:
            _attribution(name, entry.get("attribution"))     # an unlicensed entry still stops it
            logger.info("seed cases: %s is waiting for its chart; skipped", name)
            continue
        case = CASES.get(name)
        if case is None or Path(name).name != name:
            raise ManifestMismatch(f"{name}: not a case the seed knows")
        study, series = entry["studyInstanceUid"], entry["seriesInstanceUid"]
        for uid in (study, series):
            if not dicom.MIN_REPLACEABLE_UID <= len(uid) <= dicom.MAX_UID:
                raise ManifestMismatch(f"{name}: a UID too short or too long to store")
        if not entry.get("files") or len(entry["files"]) >= FILES_PER_CASE:
            raise ManifestMismatch(f"{name}: no files, or too many")
        files = tuple(_file(folder / name, name, f) for f in entry["files"])
        sops = set()
        for f in files:
            h = f.header
            if (h.study_instance_uid, h.series_instance_uid) != (study, series):
                raise ManifestMismatch(f"{name}/{f.file}: another study or series than listed")
            if not h.sop_instance_uid or h.sop_instance_uid in sops:
                raise ManifestMismatch(f"{name}/{f.file}: no instance UID, or a repeated one")
            if not dicom.MIN_REPLACEABLE_UID <= len(h.sop_instance_uid) <= dicom.MAX_UID:
                raise ManifestMismatch(f"{name}/{f.file}: an instance UID it can't store")
            sops.add(h.sop_instance_uid)
        overlay = None
        if entry.get("overlay") is not None:
            overlay = _file(folder / name, name, entry["overlay"])
            h, overlay_series = overlay.header, entry["overlay"]["seriesInstanceUid"]
            if (h.study_instance_uid, h.series_instance_uid) != (study, overlay_series) \
                    or overlay_series == series:
                raise ManifestMismatch(f"{name}/{overlay.file}: the outline's study or series")
            for uid in (overlay_series, h.sop_instance_uid or ""):
                if not dicom.MIN_REPLACEABLE_UID <= len(uid) <= dicom.MAX_UID:
                    raise ManifestMismatch(f"{name}/{overlay.file}: a UID it can't store")
            if h.sop_instance_uid in sops:
                raise ManifestMismatch(f"{name}/{overlay.file}: a repeated instance UID")
        cases.append(SeedCase(name, case, study, series,
                              _attribution(name, entry.get("attribution")), files, overlay))
    return tuple(cases)


def seed_uid(old: str) -> str:
    """The seed's UID for ``old`` in the demo clinic: under ``2.25``, exactly as long as ``old``
    (so it fits in place, as ``dicom.new_uid``), and the same on every run."""
    if not dicom.MIN_REPLACEABLE_UID <= len(old) <= dicom.MAX_UID:
        raise ValueError("UID length out of range")
    digits = len(old) - len("2.25.")
    value = int.from_bytes(hashlib.sha256(f"shri-seed:{CLINIC_A}:{old}".encode()).digest())
    body = str(value).rjust(digits, "0")[: digits - 1]
    return "2.25." + str(1 + value % 9) + body


def _mapping(case: SeedCase) -> dict[str, str]:
    olds = {case.study_uid, case.series_uid}
    olds.update(f.header.sop_instance_uid for f in case.files if f.header.sop_instance_uid)
    if case.overlay is not None:
        olds.update(u for u in (case.overlay.header.series_instance_uid,
                                case.overlay.header.sop_instance_uid) if u)
    return {old: seed_uid(old) for old in sorted(olds)}


async def _stored(store: CaseStore, study_uid: str) -> int:
    """How many instances the store holds under the study (QIDO, 0020,1208); 0 for none."""
    found = await store.study(study_uid)
    if len(found) != 1:
        return 0
    values = (found[0].get("00201208") or {}).get("Value") or [0]
    try:
        return int(values[0])
    except (TypeError, ValueError):
        return 0


def _report(case: Case) -> tuple[uuid.UUID, dt.datetime]:
    """The case's report and when its study was done: the imaging report of that patient, code
    and day (exactly one) of the stroke, bleed, breast and stroke or lung seed
    (``COHORT_REPORT``) or
    of the history patients' (``results.STUDIES``, ``LAB_REPORT``: Linda Thompson's, Maria
    Gonzalez's)."""
    key = (case.patient, case.report_code, case.report_day)
    found = [(sid(cohort.COHORT_REPORT, k), s.performed()) for k, p, s in stroke.scan_ids()
             if (p.chart.person.n, s.code, s.done[0]) == key]
    found += [(sid(cohort.COHORT_REPORT, k), s.performed()) for k, b, s in bleeds.scan_ids()
              if (b.chart.person.n, s.code, s.done[0]) == key]
    found += [(sid(cohort.COHORT_REPORT, k), s.performed())
              for k, c, s in breast_stroke.scan_ids()
              if (c.chart.person.n, s.code, s.done[0]) == key]
    found += [(sid(cohort.COHORT_REPORT, k), s.performed()) for k, c, s in lung.scan_ids()
              if (c.chart.person.n, s.code, s.done[0]) == key]
    found += [(sid(results.LAB_REPORT, k), results.performed(r))
              for k, r in enumerate(results.STUDIES, start=1)
              if r.category == "RAD" and (r.patient, r.code, r.done[0]) == key]
    [one] = found
    return one


def report_id(case: Case) -> uuid.UUID:
    """The case's report: the stroke, bleed, breast and stroke, lung or history seed's report of
    that patient, code and day."""
    return _report(case)[0]


def _performed(case: Case) -> dt.datetime:
    return _report(case)[1].astimezone(dt.UTC)


async def _exists(db: AsyncSession, sql: str, **params: object) -> bool:
    return bool((await db.execute(text(f"SELECT EXISTS ({sql})"), params)).scalar_one())


#: The analysis as the API's precomputed answer leaves it (``imaging_analyses.create``): the
#: stored result's values, copied in the database.
_ANALYSIS = text("""
INSERT INTO admin.imaging_analysis (id, tenant_id, imaging_study_id, patient_id, kind, status,
    precomputed, requested_by_user_id, operation_id, completed_at, model_name, model_version,
    model_license, runtime_seconds, bleed_volume_ml, core_volume_ml, at_risk_volume_ml,
    lesion_volume_ml, nodule_count, nodules, overlay_series_uid, created_by_user_id,
    updated_by_user_id)
SELECT :id, p.tenant_id, p.imaging_study_id, p.patient_id, p.kind, 'succeeded', true, :user,
       :operation, now(), p.model_name, p.model_version, p.model_license, p.runtime_seconds,
       p.bleed_volume_ml, p.core_volume_ml, p.at_risk_volume_ml, p.lesion_volume_ml,
       p.nodule_count, p.nodules, p.overlay_series_uid, :user, :user
FROM admin.imaging_analysis_precomputed p WHERE p.id = :precomputed
""")


def analysis_id(case: Case, n: int) -> uuid.UUID:
    """The finished analysis of the case's n-th precomputed result (from 1)."""
    return sid(CASE_ANALYSIS, case.n * 10 + n)


async def _add_analyses(db: AsyncSession, case: Case) -> int:
    """Each precomputed result's finished analysis that isn't there yet (step 6)."""
    added = 0
    for n in range(1, len(case.precomputed) + 1):
        analysis = analysis_id(case, n)
        if await _exists(db, "SELECT 1 FROM admin.imaging_analysis WHERE id = :a", a=analysis):
            continue
        operation = sid(CASE_OPERATION, case.n * 10 + n)
        db.add(M["operation"](
            id=operation, tenant_id=CLINIC_A, created_by_user_id=DOCTOR_USER,
            kind=OPERATION_KIND, status="succeeded", result_type=RESULT_TYPE,
            result_id=analysis, completed_at=dt.datetime.now(dt.UTC),
            updated_by_user_id=DOCTOR_USER))
        await db.flush()
        await db.execute(_ANALYSIS, {"id": analysis, "user": DOCTOR_USER,
                                     "operation": operation,
                                     "precomputed": sid(CASE_PRECOMPUTED, case.n * 10 + n)})
        added += 1
    return added


async def _load_case(db: AsyncSession, store: CaseStore, files: SeedFiles,
                     seeded: SeedCase) -> int:
    case = seeded.case
    study_id = sid(CASE_STUDY, case.n)
    if await _exists(db, "SELECT 1 FROM clinical.imaging_study WHERE id = :s", s=study_id):
        return await _add_analyses(db, case)
    file_ids = [sid(CASE_FILE, case.n * FILES_PER_CASE + i)
                for i in range(1, len(seeded.files) + 1)]
    if await _exists(db, "SELECT 1 FROM admin.binary_object WHERE id = ANY(:f)", f=file_ids):
        # A file row without its study means an earlier run went wrong; writing over its key
        # would replace a live file's bytes (store_generated).
        raise RuntimeError(f"{seeded.folder}: its files are on record without its study")
    for file_id in file_ids:      # an earlier reset's bytes, which no row points at any more
        await files.store.delete(storage_key(CLINIC_A, file_id))
    mapping = _mapping(seeded)
    new_study = mapping[seeded.study_uid]
    # This case's bytes only, read here and let go when it returns (one case at a time).
    data = [f.read() for f in seeded.files]
    outline = [seeded.overlay.read()] if seeded.overlay else []
    await store.store([dicom.reidentify(d, mapping) for d in [*data, *outline]])
    if await _stored(store, new_study) != len(data) + len(outline):
        raise RuntimeError(f"{seeded.folder}: the image store didn't file every instance "
                           "under the study")
    for file_id, d in zip(file_ids, data, strict=True):
        await store_generated(db, files.store, files.crypto, purpose="imaging",
                              content_type="application/dicom", data=d, file_id=file_id)
    modalities = tuple(sorted({f.header.modality for f in seeded.files if f.header.modality}))
    patient = sid(PATIENT, case.patient)
    await create_imaging_study(db, ImagingStudyIn(
        id=study_id, patient_id=patient, facility_id=FACILITY_A, store_study_uid=new_study,
        original_study_uid=seeded.study_uid, source_file_ids=file_ids, modalities=modalities,
        description=case.description, started_at=_performed(case), series_count=1,
        instance_count=len(seeded.files), report_id=report_id(case),
        mismatch_reason=MISMATCH_REASON, attribution=seeded.attribution))
    for n, p in enumerate(case.precomputed, start=1):
        db.add(M["imaging_analysis_precomputed"](
            id=sid(CASE_PRECOMPUTED, case.n * 10 + n), tenant_id=CLINIC_A,
            imaging_study_id=study_id, patient_id=patient, kind=p.kind,
            model_name=p.model_name, model_version=p.model_version,
            model_license=p.model_license, runtime_seconds=p.runtime_seconds,
            bleed_volume_ml=p.bleed_volume_ml, nodule_count=p.nodule_count,
            # SQL NULL for a bleed: the JSONB column would store None as JSON null.
            nodules=null() if p.nodule_count is None else p.nodule_list(),
            overlay_series_uid=(mapping[seeded.overlay.header.series_instance_uid]
                                if seeded.overlay and seeded.overlay.header.series_instance_uid
                                else None),
            created_by_user_id=DOCTOR_USER,
            updated_by_user_id=DOCTOR_USER))
    await db.flush()
    return 1 + len(case.precomputed) + await _add_analyses(db, case)


async def load_cases(engine: AsyncEngine, store: CaseStore | None, files: SeedFiles | None,
                     listed: Sequence[SeedCase] | None = None) -> int:
    """Writes the listed cases that aren't on their charts yet; returns how many records it
    wrote (a study and its results). ``listed``: the checked manifest (default: read it)."""
    listed = case_manifest() if listed is None else listed
    if not listed:
        return 0
    if store is None or files is None:
        raise RuntimeError("The seed's DICOM cases need the image store (ORTHANC_URL) and the "
                           "file store with its key service")
    written = 0
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        db.info[TENANT_ID_INFO_KEY] = CLINIC_A
        await db.execute(text("SET LOCAL search_path = clinical, admin, audit, public"))
        await db.execute(text(
            "SELECT set_config('app.current_tenant_id', :t, true), "
            "set_config('app.correlation_id', 'seed-cases', true)"), {"t": str(CLINIC_A)})
        await _as_user(db, DOCTOR_USER)
        for seeded in listed:
            written += await _load_case(db, store, files, seeded)
    return written


def run(engine: Engine) -> int:
    """``load_cases`` with the image store, file store and key service the environment
    configures, when the manifest lists a case; nothing otherwise."""
    listed = case_manifest()
    if not listed:
        return 0
    settings = orthanc_settings()
    if settings is None:
        raise RuntimeError("The seed's DICOM cases need the image store: set ORTHANC_URL")
    async_engine = create_async_engine(engine.url.set(drivername="postgresql+psycopg"),
                                       poolclass=NullPool)

    async def go() -> int:
        files, keys = seed_files()
        store = HttpImageStore(settings)
        try:
            return await load_cases(async_engine, store, files, listed)
        finally:
            await store.aclose()
            await keys.aclose()
            await async_engine.dispose()

    return asyncio.run(go())
