"""Which series of a study a stroke CT analysis reads (#635 W7): fixed rules on the DICOM headers,
no model. A bleed analysis takes the head CT series with the most slices that isn't a perfusion
series; a perfusion analysis takes the one that is. No series that fits means no analysis."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

from ..imaging.orthanc import ImageStore
from .imaging_jobs import LiveKind

#: DICOM tags (group and element), as DICOM JSON names them.
MODALITY, BODY_PART, SERIES_UID, SOP_UID = "00080060", "00180015", "0020000E", "00080018"
SERIES_TEXT, STUDY_TEXT, POSITION, IMAGE_TYPE = "0008103E", "00081030", "00200032", "00080008"
DEIDENTIFIED_BY = "00120063"
HEAD = ("head", "brain", "skull", "stroke", "crane")
#: A head CT has at least this many slices; fewer is a scout or a single image.
MIN_SLICES = 10
#: A perfusion series repeats every position at least this often (the runner needs 10 times).
MIN_TIMES = 10
MAX_INSTANCES = 20_000


@dataclass(frozen=True)
class Series:
    uid: str
    instance_uids: tuple[str, ...]
    #: The header says the skull was removed (a public, de-identified scan): the bleed model's own
    #: brain crop can't find such a head and cuts part of the bleed off.
    skull_removed: bool = False


def _text(dataset: dict[str, Any], tag: str) -> str:
    values = (dataset.get(tag) or {}).get("Value") or []
    return " ".join(str(v) for v in values if isinstance(v, (str, int, float)))


def _is_head(instances: list[dict[str, Any]], series: dict[str, Any]) -> bool:
    said = " ".join(_text(d, tag) for d in (series, instances[0])
                    for tag in (BODY_PART, SERIES_TEXT, STUDY_TEXT)).lower()
    return any(word in said for word in HEAD)


def _times(instances: list[dict[str, Any]]) -> int:
    """How often the least repeated slice position occurs: 1 for an ordinary scan."""
    positions = Counter(_text(d, POSITION) for d in instances if _text(d, POSITION))
    return min(positions.values(), default=0)


async def choose(store: ImageStore, study_uid: str, kind: LiveKind) -> Series | None:
    best: Series | None = None
    for series in await store.series(study_uid):
        uid = _text(series, SERIES_UID)
        if not uid or _text(series, MODALITY) not in ("", "CT"):
            continue
        found = await store.series_metadata(study_uid, uid)
        instances = [d for d in found if _text(d, MODALITY) == "CT" and _text(d, SOP_UID)
                     and "LOCALIZER" not in _text(d, IMAGE_TYPE).upper()]
        if not MIN_SLICES <= len(instances) <= MAX_INSTANCES or not _is_head(instances, series):
            continue
        if (_times(instances) >= MIN_TIMES) != (kind == "perfusion") or _times(instances) == 0:
            continue
        if best is None or len(instances) > len(best.instance_uids):
            best = Series(uid, tuple(_text(d, SOP_UID) for d in instances),
                          "skull removed" in _text(instances[0], DEIDENTIFIED_BY).lower())
    return best


def uids(series: list[dict[str, Any]]) -> list[str]:
    return [uid for s in series if (uid := _text(s, SERIES_UID))]


async def any_instance(store: ImageStore, study_uid: str) -> bytes | None:
    """One of the study's own files, for its patient details."""
    for uid in uids(await store.series(study_uid)):
        for dataset in await store.series_metadata(study_uid, uid):
            if sop_uid := _text(dataset, SOP_UID):
                return await store.instance(study_uid, uid, sop_uid)
    return None
