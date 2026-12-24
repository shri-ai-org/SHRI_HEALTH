"""The results comparison grid (#635 W5), without a database: grouping by LOINC class, columns,
cells, units and the day's other results. Synthetic values only."""
from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from app.modules.orders import comparison
from app.modules.orders.comparison import Result

PATIENT = uuid.uuid4()
D1, D2 = date(2026, 12, 10), date(2026, 11, 2)
AT1, AT2 = datetime(2026, 12, 10, 16, 5, tzinfo=UTC), datetime(2026, 11, 2, 15, 40, tzinfo=UTC)
LOINC = comparison.LOINC


def lab(code: str, day: date, at: datetime, value: float, unit: str = "g/dL",
        group: comparison.GroupKind = "hematology", **extra: object) -> Result:
    return Result(report_id=uuid.uuid4(), observation_id=uuid.uuid4(), group=group, system=LOINC,
                  code=code, display=f"Analyte {code}", collected_at=at, collected_on=day,
                  status="final", value=value, unit=unit, **extra)  # type: ignore[arg-type]


def test_the_loinc_classes_map_to_fixed_groups() -> None:
    assert comparison.group_of("HEM/BC") == "hematology"
    assert comparison.group_of("coag") == "hematology"
    assert comparison.group_of("CHEM") == "chemistry"
    assert comparison.group_of("MICRO") == "other-lab"
    assert comparison.group_of(None) == "other-lab"
    assert comparison.group_of("SOMETHING-NEW") == "other-lab"
    assert set(comparison.GROUP_BY_CLASS.values()) <= set(comparison.GROUPS)


def test_one_row_per_analyte_one_cell_per_day_newest_first() -> None:
    grid = comparison.build(PATIENT, [(D1, AT1), (D2, AT2)],
                            [lab("718-7", D2, AT2, 12.9), lab("718-7", D1, AT1, 11.2,
                                                               interpretation="L")],
                            comparison.GROUPS, None)
    assert [c.key for c in grid.columns] == ["c1", "c2"]
    (group,) = grid.groups
    assert (group.group, group.label) == ("hematology", "Hematology")
    (row,) = group.rows
    assert row.unit == "g/dL"
    assert [(c.column_key, c.value.value if c.value else None, c.interpretation)
            for c in row.cells] == [("c1", 11.2, "L"), ("c2", 12.9, None)]
    assert all(c.unit_differs is False for c in row.cells)


def test_a_cell_in_another_unit_says_so_and_is_never_converted() -> None:
    grid = comparison.build(PATIENT, [(D1, AT1), (D2, AT2)],
                            [lab("2345-7", D1, AT1, 5.4, "mmol/L", "chemistry"),
                             lab("2345-7", D2, AT2, 97.0, "mg/dL", "chemistry")],
                            comparison.GROUPS, None)
    cells = grid.groups[0].rows[0].cells
    assert grid.groups[0].rows[0].unit == "mmol/L"
    assert [(c.value.unit if c.value else None, c.unit_differs) for c in cells] == [
        ("mmol/L", False), ("mg/dL", True)]


def test_the_days_other_results_are_counted_not_shown() -> None:
    later = datetime(2026, 12, 10, 20, 0, tzinfo=UTC)
    grid = comparison.build(PATIENT, [(D1, later)],
                            [lab("718-7", D1, AT1, 11.2), lab("718-7", D1, later, 10.8)],
                            comparison.GROUPS, None)
    (cell,) = grid.groups[0].rows[0].cells
    assert (cell.value.value if cell.value else None, cell.more_on_day) == (10.8, 1)


def test_more_than_fifty_others_on_a_day_is_capped_at_fifty() -> None:
    """Vimal's #661 note: the schema caps moreOnDay at 50, so 52 results of one analyte on one
    day must not fail the response."""
    base = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
    many = [lab("718-7", D1, base.replace(minute=i % 60, hour=i // 60), 11.0) for i in range(52)]
    latest = max(r.collected_at for r in many)
    grid = comparison.build(PATIENT, [(D1, latest)], many, comparison.GROUPS, None)
    (cell,) = grid.groups[0].rows[0].cells
    assert cell.more_on_day == 50


def test_groups_filter_order_and_imaging_cells() -> None:
    scan = Result(report_id=uuid.uuid4(), observation_id=None, group="imaging", system=LOINC,
                  code="24725-4", display="CT Head", collected_at=AT1, collected_on=D1,
                  status="final", impression="x" * 300, image_count=5)
    results = [scan, lab("718-7", D1, AT1, 11.2), lab("2345-7", D1, AT1, 5.4, "mmol/L",
                                                      "chemistry")]
    grid = comparison.build(PATIENT, [(D1, AT1)], results, comparison.GROUPS, "next")
    assert [g.group for g in grid.groups] == ["hematology", "chemistry", "imaging"]
    assert grid.next_columns == "next"
    (cell,) = grid.groups[2].rows[0].cells
    assert len(cell.impression or "") == 200 and cell.image_count == 3
    assert cell.value is None and cell.unit_differs is None
    only = comparison.build(PATIENT, [(D1, AT1)], results, ["imaging"], None)
    assert [g.group for g in only.groups] == ["imaging"]


def test_a_result_without_a_code_or_outside_the_columns_is_left_out() -> None:
    nameless = Result(report_id=uuid.uuid4(), observation_id=uuid.uuid4(), group="other-lab",
                      system=None, code=None, display="Free text", collected_at=AT1,
                      collected_on=D1, status="final", value_text="see report")
    grid = comparison.build(PATIENT, [(D1, AT1)], [nameless, lab("718-7", D2, AT2, 12.9)],
                            comparison.GROUPS, None)
    assert grid.groups == []
    assert [c.collected_on for c in grid.columns] == [D1]


def test_the_categories_follow_the_groups() -> None:
    assert comparison.categories(["imaging"]) == ["RAD"]
    assert comparison.categories(["chemistry"]) == ["LAB"]
    assert comparison.categories(comparison.GROUPS) == ["LAB", "RAD"]
