"""The minimal DICOM reader and the in-place re-identification (dicom.py), on synthetic files."""

from __future__ import annotations

from datetime import date, time

import pytest

from .. import dicom
from .dicom_files import DEFLATED, IMPLICIT_LE, JPEG_BASELINE, Spec, _text, build, uid

STUDY, SERIES, SOP, OTHER_SOP = uid(1), uid(2), uid(3), uid(4)


@pytest.mark.parametrize("syntax", ["1.2.840.10008.1.2.1", IMPLICIT_LE, JPEG_BASELINE])
def test_reads_the_header(syntax: str) -> None:
    data = build(Spec(STUDY, SERIES, SOP, syntax=syntax, referenced_sop=OTHER_SOP,
                      encapsulated=syntax == JPEG_BASELINE))
    header = dicom.read_header(data)
    assert header.study_instance_uid == STUDY
    assert header.series_instance_uid == SERIES
    assert header.sop_instance_uid == SOP
    assert header.patient_name == "Lindgren118^Kaia401"
    assert header.patient_id == "TEST-MRN-0042"
    assert header.birth_date == date(1970, 4, 12)
    assert header.modality == "CT"
    assert header.study_date == date(2026, 11, 20)
    assert header.study_time == time(8, 10)
    assert header.description == "CT chest without contrast"


def test_patient_values_stay_out_of_repr() -> None:
    header = dicom.read_header(build(Spec(STUDY, SERIES, SOP)))
    shown = repr(header)
    assert "Lindgren118" not in shown and "TEST-MRN" not in shown and "1970" not in shown


def test_missing_patient_fields_read_as_none() -> None:
    header = dicom.read_header(build(Spec(STUDY, SERIES, SOP, patient_name=None,
                                          patient_id=None, birth_date=None, study_date=None)))
    assert (header.patient_name, header.patient_id, header.birth_date) == (None, None, None)
    assert header.study_date is None


@pytest.mark.parametrize("data", [
    b"not a dicom file at all",
    b"\x00" * 128 + b"DICX" + b"\x00" * 40,
    build(Spec(STUDY, SERIES, SOP))[:300],  # truncated
    build(Spec(STUDY, SERIES, SOP, syntax=DEFLATED)),
])
def test_refuses_what_it_cannot_read(data: bytes) -> None:
    with pytest.raises(dicom.NotDicom):
        dicom.read_header(data)


def test_refuses_a_file_without_a_study_uid() -> None:
    with pytest.raises(dicom.NotDicom):
        dicom.read_header(build(Spec("", SERIES, SOP)))


def test_new_uid_has_the_old_length_under_2_25() -> None:
    old = uid(9, length=58)
    new = dicom.new_uid(old)
    assert len(new) == len(old) and new.startswith("2.25.") and new != old
    assert new[5] != "0" and set(new) <= set("0123456789.")
    assert dicom.new_uid(old) != new


def test_new_uid_refuses_a_short_uid() -> None:
    with pytest.raises(ValueError):
        dicom.new_uid("1.2.3.4")


@pytest.mark.parametrize("syntax", ["1.2.840.10008.1.2.1", IMPLICIT_LE])
def test_reidentify_replaces_uids_in_place(syntax: str) -> None:
    original = build(Spec(STUDY, SERIES, SOP, syntax=syntax, referenced_sop=OTHER_SOP))
    mapping = {old: dicom.new_uid(old) for old in (STUDY, SERIES, SOP, OTHER_SOP)}
    changed = dicom.reidentify(original, mapping)
    assert len(changed) == len(original)
    header = dicom.read_header(changed)
    assert header.study_instance_uid == mapping[STUDY]
    assert header.series_instance_uid == mapping[SERIES]
    assert header.sop_instance_uid == mapping[SOP]
    for old in (STUDY, SERIES, SOP, OTHER_SOP):
        assert old.encode() not in changed  # meta group and the nested reference included
    assert mapping[OTHER_SOP].encode() in changed
    # Everything else is untouched: the patient, the pixel data.
    assert header.patient_name == "Lindgren118^Kaia401"
    assert changed.endswith(b"\x01\x02\x03\x04" * 8)


def test_reidentify_leaves_a_uid_that_only_starts_like_another() -> None:
    """Replacement is by whole element value: a series UID that begins with the study UID keeps
    its own value unless it is mapped itself."""
    study = uid(5, length=40)
    series = study + ".2"
    data = build(Spec(study, series, SOP))
    changed = dicom.reidentify(data, {study: dicom.new_uid(study)})
    assert dicom.read_header(changed).series_instance_uid == series


def test_reidentify_needs_same_length_replacements() -> None:
    with pytest.raises(ValueError):
        dicom.reidentify(build(Spec(STUDY, SERIES, SOP)), {STUDY: "2.25.1"})


def _with_dataset(*elements: bytes) -> bytes:
    """A valid file's meta group followed by exactly these dataset elements."""
    valid = build(Spec(STUDY, SERIES, SOP))
    meta_end = valid.index(b"\x08\x00\x16\x00")  # the first dataset element, (0008,0016)
    return valid[:meta_end] + b"".join(elements)


def test_refuses_a_repeated_element() -> None:
    """Two Study Instance UIDs: another reader might take the other one (parser differential)."""
    data = _with_dataset(_text(0x0020000D, "UI", STUDY, True),
                         _text(0x0020000D, "UI", uid(7), True))
    with pytest.raises(dicom.NotDicom):
        dicom.read_header(data)
    with pytest.raises(dicom.NotDicom):
        dicom.reidentify(data, {STUDY: dicom.new_uid(STUDY)})


def test_refuses_elements_out_of_order() -> None:
    data = _with_dataset(_text(0x0020000E, "UI", SERIES, True),
                         _text(0x0020000D, "UI", STUDY, True))
    with pytest.raises(dicom.NotDicom):
        dicom.read_header(data)
