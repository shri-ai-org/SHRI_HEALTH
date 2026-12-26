"""A minimal DICOM Part 10 reader, for the import's checks (D132), with no new dependency.

It reads what the import needs and nothing else:

- ``read_header(data)``: the patient's name, date of birth and ID, and the study, series and
  instance UIDs, modality, study date, time and description, from a DICOM file (PS3.10: a
  128-byte preamble, ``DICM``, the file meta group in explicit VR little endian, then the
  dataset). Little-endian transfer syntaxes only, implicit or explicit VR; compressed pixel data
  is fine (only the pixel data is encapsulated). Deflated and big-endian files are refused.
- ``reidentify(data, mapping)``: the same file with every UID in ``mapping`` replaced, wherever
  it appears as a whole element value (the file meta's Media Storage SOP Instance UID, the
  dataset, and references inside sequences), **in place and at the same length**, so no length
  field anywhere changes. Each import is stored under its own UIDs (D132); ``new_uid(old)`` makes
  a fresh ``2.25`` UID of the old one's length.

The walker understands sequences and items of undefined length, and encapsulated pixel data.
It refuses a file whose tags repeat or don't rise at any level, so the image store can never file
an instance under a different study than the one read here (parser differential).
In implicit VR files a sequence of defined length can't be told from other binary data without
a data dictionary, so references nested in one are left as they are: harmless, since the image
store keys studies, series and instances by the top-level UIDs, which are always replaced.

Values are never logged: a header holds a patient's name, date of birth and ID.
"""

from __future__ import annotations

import secrets
import struct
from dataclasses import dataclass, field
from datetime import date, time

PREAMBLE = 128
MAGIC = b"DICM"
UNDEFINED = 0xFFFFFFFF
ITEM, ITEM_END, SEQUENCE_END = 0xFFFEE000, 0xFFFEE00D, 0xFFFEE0DD
PIXEL_DATA = 0x7FE00010
# VRs with a 2-byte reserved field and a 4-byte length in explicit VR (PS3.5 §7.1.2).
LONG_VRS = frozenset({"OB", "OD", "OF", "OL", "OV", "OW", "SQ", "SV", "UC", "UN", "UR", "UT",
                      "UV"})

IMPLICIT_LE = "1.2.840.10008.1.2"
DEFLATED = "1.2.840.10008.1.2.1.99"
EXPLICIT_BE = "1.2.840.10008.1.2.2"

TRANSFER_SYNTAX = 0x00020010
MEDIA_STORAGE_SOP_INSTANCE = 0x00020003
SPECIFIC_CHARACTER_SET = 0x00080005
STUDY_DATE, STUDY_TIME = 0x00080020, 0x00080030
SOP_INSTANCE_UID, MODALITY, STUDY_DESCRIPTION = 0x00080018, 0x00080060, 0x00081030
PATIENT_NAME, PATIENT_ID, PATIENT_BIRTH_DATE = 0x00100010, 0x00100020, 0x00100030
STUDY_INSTANCE_UID, SERIES_INSTANCE_UID = 0x0020000D, 0x0020000E

UID_CHARS = frozenset("0123456789.")
#: A UID shorter than this can't be replaced in place by a fresh one with enough randomness.
MIN_REPLACEABLE_UID = 26
MAX_UID = 64


class NotDicom(ValueError):
    """Not a DICOM file this reader can read. The message never contains a value from it."""


@dataclass(frozen=True)
class Element:
    tag: int
    vr: str | None  # None in implicit VR
    offset: int  # of the value
    length: int  # UNDEFINED for sequences and encapsulated pixel data of undefined length
    depth: int  # 0 at the top level of the dataset (or the file meta group)


@dataclass(frozen=True)
class Header:
    """What the import reads from one file. Patient values are PHI: never log them."""

    study_instance_uid: str
    series_instance_uid: str | None
    sop_instance_uid: str | None
    patient_name: str | None = field(default=None, repr=False)
    patient_id: str | None = field(default=None, repr=False)
    birth_date: date | None = field(default=None, repr=False)
    modality: str | None = None
    study_date: date | None = None
    study_time: time | None = None
    description: str | None = field(default=None, repr=False)


class _Walker:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.elements: list[Element] = []

    def _u16(self, pos: int) -> int:
        return int(struct.unpack_from("<H", self.data, pos)[0])

    def _u32(self, pos: int) -> int:
        return int(struct.unpack_from("<I", self.data, pos)[0])

    def _tag(self, pos: int) -> int:
        return (self._u16(pos) << 16) | self._u16(pos + 2)

    def dataset(self, pos: int, end: int, depth: int, explicit: bool, *,
                item_ends: bool = False, meta_only: bool = False) -> int:
        """Reads elements from ``pos`` to ``end``; returns where it stopped. Tags must rise
        strictly at each level (PS3.5 §7.1): a repeated or out-of-order tag is refused, so no
        reader can see a different value for the same attribute than this one does."""
        last = -1
        while pos < end:
            if pos + 8 > end:
                raise NotDicom("truncated element")
            tag = self._tag(pos)
            if meta_only and tag >> 16 != 0x0002:
                return pos
            if tag == ITEM_END:
                if not item_ends:
                    raise NotDicom("unexpected item delimiter")
                return pos + 8
            if tag in (ITEM, SEQUENCE_END):
                raise NotDicom("unexpected item")
            if tag <= last:
                raise NotDicom("repeated or out-of-order element")
            last = tag
            vr: str | None
            if explicit:
                raw = self.data[pos + 4:pos + 6]
                if not (len(raw) == 2 and raw.isalpha() and raw.isupper()):
                    raise NotDicom("bad value representation")
                vr = raw.decode("ascii")
                if vr in LONG_VRS:
                    if pos + 12 > end:
                        raise NotDicom("truncated element")
                    length, value = self._u32(pos + 8), pos + 12
                else:
                    length, value = self._u16(pos + 6), pos + 8
            else:
                vr, length, value = None, self._u32(pos + 4), pos + 8
            self.elements.append(Element(tag, vr, value, length, depth))
            if length == UNDEFINED:
                pos = self._undefined(value, end, depth, tag, vr, explicit)
            else:
                if value + length > end:
                    raise NotDicom("truncated value")
                if vr == "SQ":
                    self._items(value, value + length, depth, explicit)
                pos = value + length
        if item_ends:
            raise NotDicom("item without its delimiter")
        return pos

    def _items(self, pos: int, end: int, depth: int, explicit: bool) -> None:
        """The items of a sequence of defined length."""
        while pos < end:
            if pos + 8 > end or self._tag(pos) != ITEM:
                raise NotDicom("bad sequence item")
            length = self._u32(pos + 4)
            if length == UNDEFINED:
                pos = self.dataset(pos + 8, end, depth + 1, explicit, item_ends=True)
            else:
                if pos + 8 + length > end:
                    raise NotDicom("truncated item")
                self.dataset(pos + 8, pos + 8 + length, depth + 1, explicit)
                pos += 8 + length

    def _undefined(self, pos: int, end: int, depth: int, tag: int, vr: str | None,
                   explicit: bool) -> int:
        """A sequence, or encapsulated pixel data, of undefined length: up to its delimiter."""
        fragments = tag == PIXEL_DATA
        # An undefined-length UN holds a sequence encoded in implicit VR (PS3.5 §6.2.2).
        nested_explicit = explicit and vr != "UN"
        while True:
            if pos + 8 > end:
                raise NotDicom("sequence without its delimiter")
            item_tag, length = self._tag(pos), self._u32(pos + 4)
            if item_tag == SEQUENCE_END:
                return pos + 8
            if item_tag != ITEM:
                raise NotDicom("bad sequence item")
            if fragments:
                if length == UNDEFINED or pos + 8 + length > end:
                    raise NotDicom("bad pixel data fragment")
                pos += 8 + length
            elif length == UNDEFINED:
                pos = self.dataset(pos + 8, end, depth + 1, nested_explicit, item_ends=True)
            else:
                if pos + 8 + length > end:
                    raise NotDicom("truncated item")
                self.dataset(pos + 8, pos + 8 + length, depth + 1, nested_explicit)
                pos += 8 + length


def _parse(data: bytes) -> tuple[_Walker, int, str]:
    """The walker with the file meta group read, where the dataset starts, its syntax."""
    if len(data) < PREAMBLE + 4 or data[PREAMBLE:PREAMBLE + 4] != MAGIC:
        raise NotDicom("not a DICOM Part 10 file")
    walker = _Walker(data)
    start = walker.dataset(PREAMBLE + 4, len(data), 0, True, meta_only=True)
    syntax = next((_text(data, e) for e in walker.elements if e.tag == TRANSFER_SYNTAX), None)
    if not syntax:
        raise NotDicom("no transfer syntax")
    if syntax in (DEFLATED, EXPLICIT_BE):
        raise NotDicom("unsupported transfer syntax")
    return walker, start, syntax


def _walk(data: bytes) -> _Walker:
    walker, start, syntax = _parse(data)
    walker.dataset(start, len(data), 0, syntax != IMPLICIT_LE)
    return walker


def _raw(data: bytes, element: Element) -> bytes:
    return data[element.offset:element.offset + element.length]


def _text(data: bytes, element: Element, encoding: str = "ascii") -> str:
    raw = _raw(data, element).rstrip(b"\x00 ")
    try:
        return raw.decode(encoding)
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _uid(value: str | None) -> str | None:
    if value and len(value) <= MAX_UID and set(value) <= UID_CHARS:
        return value
    return None


def _date(value: str | None) -> date | None:
    if value and len(value) == 8 and value.isdigit():
        try:
            return date(int(value[:4]), int(value[4:6]), int(value[6:]))
        except ValueError:
            return None
    return None


def _time(value: str | None) -> time | None:
    digits = (value or "").split(".")[0]
    if len(digits) >= 4 and digits.isdigit():
        try:
            return time(int(digits[:2]), int(digits[2:4]),
                        int(digits[4:6]) if len(digits) >= 6 else 0)
        except ValueError:
            return None
    return None


def read_header(data: bytes) -> Header:
    """The import's view of one file: ``NotDicom`` if it can't be read or has no study UID."""
    walker = _walk(data)
    top = {e.tag: e for e in walker.elements if e.depth == 0 and e.length != UNDEFINED}
    charset = _text(data, top[SPECIFIC_CHARACTER_SET]) if SPECIFIC_CHARACTER_SET in top else ""
    encoding = "utf-8" if "ISO_IR 192" in charset else "latin-1"

    def value(tag: int, text_encoding: str = "ascii") -> str | None:
        element = top.get(tag)
        return (_text(data, element, text_encoding) or None) if element else None

    study = _uid(value(STUDY_INSTANCE_UID))
    if study is None:
        raise NotDicom("no study instance UID")
    return Header(
        study_instance_uid=study,
        series_instance_uid=_uid(value(SERIES_INSTANCE_UID)),
        sop_instance_uid=_uid(value(SOP_INSTANCE_UID)),
        patient_name=value(PATIENT_NAME, encoding),
        patient_id=value(PATIENT_ID, encoding),
        birth_date=_date(value(PATIENT_BIRTH_DATE)),
        modality=value(MODALITY),
        study_date=_date(value(STUDY_DATE)),
        study_time=_time(value(STUDY_TIME)),
        description=value(STUDY_DESCRIPTION, encoding),
    )


def new_uid(old: str) -> str:
    """A fresh UID under the UUID-derived root ``2.25``, exactly as long as ``old``, so it fits
    in place. ``ValueError`` for a UID too short to carry enough randomness."""
    if len(old) < MIN_REPLACEABLE_UID or len(old) > MAX_UID:
        raise ValueError("UID length out of range")
    digits = len(old) - len("2.25.")
    return "2.25." + str(1 + secrets.randbelow(9)) + "".join(
        str(secrets.randbelow(10)) for _ in range(digits - 1))


def reidentify(data: bytes, mapping: dict[str, str]) -> bytes:
    """``data`` with each UID in ``mapping`` (old to new, same length) replaced wherever it is a
    whole element value: in the file meta group, the dataset and its sequences. Lengths never
    change, so nothing else in the file moves."""
    if any(len(old) != len(new) for old, new in mapping.items()):
        raise ValueError("a replacement UID must be as long as the one it replaces")
    walker = _walk(data)
    out = bytearray(data)
    for element in walker.elements:
        if element.length == UNDEFINED or element.length > MAX_UID + 1:
            continue
        if element.vr not in (None, "UI"):
            continue
        raw = _raw(data, element)
        old = raw.rstrip(b"\x00 ").decode("ascii", errors="replace")
        new = mapping.get(old)
        if new is not None:
            replacement = new.encode("ascii").ljust(element.length, b"\x00")
            out[element.offset:element.offset + element.length] = replacement
    return bytes(out)
