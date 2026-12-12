"""Synthetic DICOM Part 10 files for the tests, written byte by byte (no DICOM library, no real
images). Every name, date and ID is invented; the pixel data is a few made-up bytes."""

from __future__ import annotations

import struct
from dataclasses import dataclass

EXPLICIT_LE = "1.2.840.10008.1.2.1"
IMPLICIT_LE = "1.2.840.10008.1.2"
JPEG_BASELINE = "1.2.840.10008.1.2.4.50"
DEFLATED = "1.2.840.10008.1.2.1.99"
CT_IMAGE_STORAGE = "1.2.840.10008.5.1.4.1.1.2"
LONG_VRS = {"OB", "OD", "OF", "OL", "OV", "OW", "SQ", "SV", "UC", "UN", "UR", "UT", "UV"}


def uid(n: int, length: int = 44) -> str:
    """A synthetic UID under 2.25, ``length`` characters, distinct per ``n``."""
    digits = str(n).rjust(length - 5, "7")
    return "2.25." + digits[: length - 5]


def _pad(value: bytes, vr: str) -> bytes:
    if len(value) % 2:
        value += b"\x00" if vr in ("UI", "OB", "UN") else b" "
    return value


def _element(tag: int, vr: str, value: bytes, explicit: bool, undefined: bool = False) -> bytes:
    group, element = tag >> 16, tag & 0xFFFF
    length = 0xFFFFFFFF if undefined else len(value)
    if not explicit:
        return struct.pack("<HHI", group, element, length) + value
    if vr in LONG_VRS:
        return struct.pack("<HH2s2xI", group, element, vr.encode(), length) + value
    return struct.pack("<HH2sH", group, element, vr.encode(), length) + value


def _text(tag: int, vr: str, value: str, explicit: bool) -> bytes:
    return _element(tag, vr, _pad(value.encode("latin-1"), vr), explicit)


def _item(content: bytes, undefined: bool) -> bytes:
    if undefined:
        return struct.pack("<HHI", 0xFFFE, 0xE000, 0xFFFFFFFF) + content + struct.pack(
            "<HHI", 0xFFFE, 0xE00D, 0)
    return struct.pack("<HHI", 0xFFFE, 0xE000, len(content)) + content


SEQUENCE_END = struct.pack("<HHI", 0xFFFE, 0xE0DD, 0)


@dataclass
class Spec:
    study: str
    series: str
    sop: str
    patient_name: str | None = "Lindgren118^Kaia401"
    patient_id: str | None = "TEST-MRN-0042"
    birth_date: str | None = "19700412"
    modality: str = "CT"
    study_date: str | None = "20261120"
    study_time: str | None = "081000"
    description: str | None = "CT chest without contrast"
    syntax: str = EXPLICIT_LE
    referenced_sop: str | None = None  # a reference inside a sequence (undefined length)
    pixels: bytes = b"\x01\x02\x03\x04" * 8
    encapsulated: bool = False


def build(spec: Spec) -> bytes:
    explicit = spec.syntax != IMPLICIT_LE
    meta = b"".join([
        _element(0x00020001, "OB", b"\x00\x01", True),
        _text(0x00020002, "UI", CT_IMAGE_STORAGE, True),
        _text(0x00020003, "UI", spec.sop, True),
        _text(0x00020010, "UI", spec.syntax, True),
    ])
    meta = _element(0x00020000, "UL", struct.pack("<I", len(meta)), True) + meta
    data = [_text(0x00080016, "UI", CT_IMAGE_STORAGE, explicit),
            _text(0x00080018, "UI", spec.sop, explicit)]
    if spec.study_date:
        data.append(_text(0x00080020, "DA", spec.study_date, explicit))
    if spec.study_time:
        data.append(_text(0x00080030, "TM", spec.study_time, explicit))
    data.append(_text(0x00080060, "CS", spec.modality, explicit))
    if spec.description:
        data.append(_text(0x00081030, "LO", spec.description, explicit))
    if spec.referenced_sop:
        inner = (_text(0x00081150, "UI", CT_IMAGE_STORAGE, explicit)
                 + _text(0x00081155, "UI", spec.referenced_sop, explicit))
        data.append(_element(0x00081140, "SQ", _item(inner, undefined=True) + SEQUENCE_END,
                             explicit, undefined=True))
    if spec.patient_name is not None:
        data.append(_text(0x00100010, "PN", spec.patient_name, explicit))
    if spec.patient_id is not None:
        data.append(_text(0x00100020, "LO", spec.patient_id, explicit))
    if spec.birth_date is not None:
        data.append(_text(0x00100030, "DA", spec.birth_date, explicit))
    data.append(_text(0x0020000D, "UI", spec.study, explicit))
    data.append(_text(0x0020000E, "UI", spec.series, explicit))
    if spec.encapsulated:
        fragments = _item(b"", undefined=False) + _item(spec.pixels, undefined=False)
        data.append(_element(0x7FE00010, "OB", fragments + SEQUENCE_END, explicit,
                             undefined=True))
    else:
        data.append(_element(0x7FE00010, "OW", spec.pixels, explicit))
    return b"\x00" * 128 + b"DICM" + meta + b"".join(data)
