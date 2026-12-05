"""The medication rules (medication_rules.py, D127): each rule's thresholds on both sides, units
and missing values, and `run`'s order and partial flag. Fixed rules, never AI (D99). Synthetic
values only."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from .. import medication_rules as mr

T0 = datetime(2026, 11, 1, tzinfo=UTC)
METFORMIN = mr.Medication(uuid4(), "metformin 500 MG Oral Tablet", frozenset({mr.METFORMIN}))
LISINOPRIL = mr.Medication(uuid4(), "lisinopril 10 MG Oral Tablet", frozenset({"29046"}))
LOSARTAN = mr.Medication(uuid4(), "losartan 50 MG Oral Tablet", frozenset({"52175"}))
OTHER = mr.Medication(uuid4(), "atorvastatin 20 MG Oral Tablet", frozenset({"83367"}))


def egfr(*values: str, unit: str = "mL/min/{1.73_m2}") -> list[mr.LabValue]:
    return [mr.LabValue(uuid4(), Decimal(v), unit, T0 + timedelta(days=i))
            for i, v in enumerate(values)]


def potassium(*values: str, unit: str = "mmol/L") -> list[mr.LabValue]:
    return [mr.LabValue(uuid4(), Decimal(v), unit, T0 + timedelta(days=i))
            for i, v in enumerate(values)]


# --------------------------------------------------------------------------- metformin-egfr
@pytest.mark.parametrize(("value", "severity"), [
    ("45", None), ("44.9", "warning"), ("30", "warning"), ("29.9", "high"), ("12", "high")])
def test_metformin_egfr_thresholds(value: str, severity: str | None) -> None:
    found = mr.metformin_egfr([METFORMIN], egfr(value))
    assert [a.severity for a in found] == ([severity] if severity else [])


def test_metformin_egfr_names_the_drug_the_value_and_the_result() -> None:
    values = egfr("50", "42")
    [alert] = mr.metformin_egfr([METFORMIN, OTHER], values)
    assert (alert.rule_id, alert.kind) == ("metformin-egfr", "renal-function")
    assert alert.medication_id == METFORMIN.id
    assert alert.observation_id == values[-1].observation_id
    assert "eGFR 42" in alert.message and "below 45" in alert.message
    assert alert.source_text == "FDA label"


def test_only_the_latest_egfr_decides() -> None:
    assert mr.metformin_egfr([METFORMIN], egfr("25", "60")) == []
    later_first = list(reversed(egfr("60", "25")))  # given out of order: sorted by time
    assert mr.metformin_egfr([METFORMIN], later_first)[0].severity == "high"


def test_a_result_in_another_unit_or_none_raises_nothing() -> None:
    assert mr.metformin_egfr([METFORMIN], egfr("20", unit="mL/min")) == []
    assert mr.metformin_egfr([METFORMIN], []) == []
    assert mr.metformin_egfr([OTHER], egfr("20")) == []


# ----------------------------------------------------------------------- acei-arb-potassium
@pytest.mark.parametrize(("value", "severity"), [
    ("5.0", None), ("5.1", "warning"), ("5.5", "warning"), ("5.6", "high")])
def test_potassium_thresholds(value: str, severity: str | None) -> None:
    found = mr.acei_arb_potassium([LISINOPRIL], potassium(value))
    assert [a.severity for a in found] == ([severity] if severity else [])


def test_potassium_alerts_each_ace_inhibitor_or_arb_and_accepts_meq() -> None:
    found = mr.acei_arb_potassium([LISINOPRIL, LOSARTAN, OTHER], potassium("5.3", unit="mEq/L"))
    assert {a.medication_id for a in found} == {LISINOPRIL.id, LOSARTAN.id}
    assert {a.kind for a in found} == {"lab-monitoring"}


# ----------------------------------------------------------------------- acei-arb-egfr-fall
@pytest.mark.parametrize(("values", "fires"), [
    (("70", "50"), False), (("70", "49"), True), (("70",), False), (("49", "70"), False)])
def test_egfr_fall_of_30_percent(values: tuple[str, ...], fires: bool) -> None:
    found = mr.acei_arb_egfr_fall([LISINOPRIL], egfr(*values))
    assert bool(found) is fires
    if fires:
        assert found[0].severity == "warning" and "down 30%" in found[0].message


# ------------------------------------------------------------------------------------- run
def test_run_orders_most_serious_first_and_reads_only_what_applies() -> None:
    labs = {mr.EGFR: egfr("28"), mr.POTASSIUM: potassium("5.2")}
    alerts, partial = mr.run([LISINOPRIL, METFORMIN], labs)
    assert [(a.rule_id, a.severity) for a in alerts] == [
        ("metformin-egfr", "high"), ("acei-arb-potassium", "warning")]
    assert partial is False


def test_a_rule_whose_input_cant_be_read_is_not_run_and_the_list_is_partial() -> None:
    alerts, partial = mr.run([METFORMIN], {mr.EGFR: None})
    assert (alerts, partial) == ([], True)


def test_no_medication_a_rule_applies_to_is_never_partial() -> None:
    assert mr.run([OTHER], {}) == ([], False)
    assert not mr.applies("metformin-egfr", [OTHER])
    assert mr.applies("acei-arb-potassium", [LOSARTAN])
