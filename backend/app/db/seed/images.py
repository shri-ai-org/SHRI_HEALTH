"""Real, de-identified images on the demo seed's imaging reports (D131; issue #386; migration 0023).

The images are never in the repository (D131): Vimal's Claude copies a private folder with its
``manifest.json`` onto each demo server, and the deploy kit mounts it read-only into the seed's
runs as ``SEED_IMAGES_DIR`` (#628). The manifest lists each image: its file, SHA-256, size and
media type, the report it belongs to (the patient's number and the study's LOINC code, and,
when the patient has more than one report with that code, ``studyDate``, the day the study was
done in the clinic's zone, ISO), its caption, and its attribution line (author or collection,
licence, source and the changes made).
The source, licence and de-identification checks of every image are in the manifest, which is
Vimal's (D131). Reports with no listed image stay text only.

``manifest()`` reads the list and refuses it, with ``ManifestMismatch``, when a file is missing
or its bytes don't match the SHA-256 or size listed, when a report would get more than
``PER_REPORT`` images, or when the caption and attribution don't fit the attachment's title
(``TITLE_MAX``), so a changed image never reaches a chart and no image is shown without its
attribution. With no ``SEED_IMAGES_DIR`` (development, CI) there are no images and every report
stays text only; ``server_check`` counts each history patient's images on a demo server.
``results.load_results`` stores each image with its report, encrypted through the file service
(``store_generated``, purpose ``imaging``: clean from the start, never scanned), in the report's
transaction. ``seed_files()`` gives it the file store and core's key service the environment
configures, and raises when either is missing: the seed never stores an image unencrypted.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from app.core.crypto import FieldCrypto
from app.core.settings import get_settings
from app.modules.files.crypto import AesGcmFileCrypto, CoreDataKeys, FileCrypto
from app.modules.files.storage import (
    FOLDER_ENVIRONMENTS,
    FileStore,
    LocalFileStore,
    configured_store,
)

#: The folder the deploy kit mounts read-only (#628); unset: no images.
FOLDER_VARIABLE = "SEED_IMAGES_DIR"
#: The screens show at most three images per report (orders' repository).
PER_REPORT = 3
#: The API's caption (``orders.yaml``), which is the attachment's title.
TITLE_MAX = 200
#: No single image larger than the orders API shows (its 512 KiB limit, ``orders/repository.py``):
#: the seed refuses an image the screens would drop (Vimal, #85 7692625988).
SIZE_MAX = 512 * 1024
MEDIA_TYPES = ("image/jpeg", "image/png")


class ManifestMismatch(RuntimeError):
    """An image is missing, isn't the file the manifest pins, or can't be shown as listed."""


@dataclass(frozen=True)
class SeedImage:
    file: str
    sha256: str
    size_bytes: int
    content_type: str
    patient: int
    study_loinc: str
    caption: str
    attribution: str
    data: bytes
    #: The report's day, when the manifest names one; else every report with the code.
    study_date: dt.date | None = None

    def fits(self, patient: int, code: str, day: dt.date) -> bool:
        """Whether the image belongs on this patient's report with this LOINC, done on ``day``."""
        return ((self.patient, self.study_loinc) == (patient, code)
                and self.study_date in (None, day))

    @property
    def title(self) -> str:
        """What the screens show under the image: the caption, then the attribution."""
        return f"{self.caption.rstrip('.')}. {self.attribution}"


@dataclass(frozen=True)
class SeedFiles:
    """Where the seed stores its images, and how it encrypts them."""
    store: FileStore
    crypto: FileCrypto


def configured_folder() -> Path | None:
    value = os.environ.get(FOLDER_VARIABLE, "").strip()
    return Path(value) if value else None


def manifest(folder: Path | None = None) -> tuple[SeedImage, ...]:
    """The images of ``folder`` (default: ``SEED_IMAGES_DIR``), checked; none without one."""
    folder = folder or configured_folder()
    if folder is None:
        return ()
    if not (folder / "manifest.json").is_file():
        raise ManifestMismatch(f"{FOLDER_VARIABLE} has no manifest.json")
    listed = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))["images"]
    images: list[SeedImage] = []
    per_report: dict[tuple[int, str, dt.date | None], int] = {}
    for entry in listed:
        name = entry["file"]
        if Path(name).name != name or name.startswith("."):
            raise ManifestMismatch(f"{name}: a file name in the folder, not a path")
        path = folder / name
        if not path.is_file():
            raise ManifestMismatch(f"{name}: missing")
        data = path.read_bytes()
        if (hashlib.sha256(data).hexdigest() != entry["sha256"]
                or len(data) != entry["sizeBytes"]):
            raise ManifestMismatch(f"{name}: not the file the manifest pins")
        if entry["contentType"] not in MEDIA_TYPES or len(data) > SIZE_MAX:
            raise ManifestMismatch(f"{name}: media type or size")
        try:
            day = (dt.date.fromisoformat(entry["studyDate"]) if entry.get("studyDate")
                   else None)
        except (TypeError, ValueError):
            raise ManifestMismatch(f"{name}: studyDate is a date (YYYY-MM-DD)") from None
        image = SeedImage(name, entry["sha256"], entry["sizeBytes"], entry["contentType"],
                          entry["patient"], entry["studyLoinc"], entry["caption"].strip(),
                          entry["attribution"].strip(), data, day)
        if not image.caption or not image.attribution or len(image.title) > TITLE_MAX:
            raise ManifestMismatch(f"{name}: caption and attribution, at most {TITLE_MAX} "
                                   "characters together")
        report = (image.patient, image.study_loinc, image.study_date)
        per_report[report] = per_report.get(report, 0) + 1
        if per_report[report] > PER_REPORT:
            raise ManifestMismatch(f"{name}: more than {PER_REPORT} images on one report")
        images.append(image)
    return tuple(images)


def seed_files() -> tuple[SeedFiles, FieldCrypto]:
    """The file store and core's key service from the environment (the API container's own
    settings during a reset), and the key service's client, for the caller to close; raises
    when either isn't configured."""
    store = configured_store()
    if store is None:
        raise RuntimeError("The seed's images need the file store: set SHRI_S3_* or, in "
                           "development and test, SHRI_FILE_STORE_DIR")
    settings = get_settings()
    if isinstance(store, LocalFileStore) and settings.environment not in FOLDER_ENVIRONMENTS:
        raise RuntimeError("A file folder is for development and test only")
    keys = FieldCrypto(settings)                    # ValueError names what's missing
    app = SimpleNamespace(state=SimpleNamespace(crypto=keys))   # what app.core.crypto reads
    return SeedFiles(store, AesGcmFileCrypto(CoreDataKeys(app))), keys
