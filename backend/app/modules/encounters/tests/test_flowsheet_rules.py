"""The stroke flowsheet's fixed rules (#635 W8): valid entries, deterioration and late checks."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.encounters.flowsheets_rules import (
    SCALES,
    Kind,
    Limits,
    Reading,
    Scored,
    check_status,
    deteriorations,
    limits_from_env,
    not_comparable,
    problems,
    unsettled,
)

T0 = datetime(2026, 12, 17, 17, 0, tzinfo=UTC)
NIHSS = list(SCALES["nihss"].items)
EYE, VERBAL, MOTOR = SCALES["gcs"].items


def nihss(**changed: int) -> list[Scored]:
    return [Scored(code, changed.get("c" + code.replace("-", "_"), 0)) for code in NIHSS]


def where(errors: list[dict[str, str]]) -> list[tuple[str, str]]:
    return [(e["pointer"].removeprefix("#"), e["code"]) for e in errors]


# ------------------------------------------------------------------------------------ the scales
def test_the_scales_are_whole() -> None:
    assert len(NIHSS) == 15 and sum(i.highest for i in SCALES["nihss"].items.values()) == 42
    gcs = SCALES["gcs"].items.values()
    assert (sum(i.lowest for i in gcs), sum(i.highest for i in gcs)) == (3, 15)
    assert [i.display for i in SCALES["nihss"].items.values() if i.may_be_untestable] == [
        "Motor left arm", "Motor right arm", "Motor left leg", "Motor right leg", "Limb ataxia",
        "Dysarthria"]  # the NINDS form's "UN" items


def test_valid_entries() -> None:
    assert problems("nihss", 0, nihss()) == []
    assert problems("nihss", 42, [Scored(c, i.highest) for c, i in SCALES["nihss"].items.items()]
                    ) == []
    assert problems("gcs", 15, [Scored(EYE, 4), Scored(VERBAL, 5), Scored(MOTOR, 6)]) == []
    assert problems("gcs", 3, [Scored(MOTOR, 1), Scored(EYE, 1), Scored(VERBAL, 1)]) == []
    assert problems("gcs", 10, [Scored(EYE, 4), Scored(VERBAL, None, "intubated"),
                                Scored(MOTOR, 6)]) == []


@pytest.mark.parametrize("code", NIHSS)
def test_each_nihss_item_stops_at_its_limit(code: str) -> None:
    over = SCALES["nihss"].items[code].highest + 1
    items = [Scored(c, over if c == code else 0) for c in NIHSS]
    assert where(problems("nihss", over, items)) == [
        (f"/items/{NIHSS.index(code)}/value", "out-of-range")]


def test_what_is_refused() -> None:
    gcs = [Scored(EYE, 4), Scored(VERBAL, 5), Scored(MOTOR, 6)]
    assert where(problems("gcs", 14, gcs)) == [("/total", "out-of-range")]
    assert where(problems("gcs", 9, gcs[:2])) == [("/items", "required")]
    assert where(problems("gcs", 4, [Scored(EYE, 0), *gcs[1:]])) == [
        ("/items/0/value", "out-of-range")]
    assert where(problems("gcs", 15, [gcs[0], gcs[0], gcs[1]])) == [
        ("/items/1/code", "conflicting-fields")]
    assert where(problems("gcs", 4, [Scored("70187-0", 1), *gcs])) == [
        ("/items/0/code", "not-allowed-value")]
    assert where(problems("gcs", 11, [Scored(EYE), *gcs[1:]])) == [
        ("/items/0/value", "required")]
    assert where(problems("gcs", 15, [Scored(EYE, 4, "other"), *gcs[1:]])) == [
        ("/items/0/notTestable", "conflicting-fields")]
    assert where(problems("nihss", 0, [Scored(c, None, "other") if c == "70187-0"
                                       else Scored(c, 0) for c in NIHSS])) == [
        (f"/items/{NIHSS.index('70187-0')}/notTestable", "not-allowed-value")]
    assert where(problems("gcs", 0, [Scored(c, None, "sedated-or-paralyzed")
                                     for c in (EYE, VERBAL, MOTOR)])) == [("/items", "required")]


# --------------------------------------------------------------------------------- deterioration
def reading(total: int, minute: int, kind: Kind = "nihss", untested: str | None = None,
            recorded: int | None = None) -> Reading:
    at = T0 + timedelta(minutes=minute)
    return Reading(uuid.uuid4(), kind, total, at,
                   at if recorded is None else T0 + timedelta(minutes=recorded),
                   frozenset(SCALES[kind].items) - {untested})


def warned(readings: list[Reading], limits: Limits = Limits()) -> list[tuple[str, int, int, int]]:
    return [(d.rule, d.best.total, d.latest.total, d.change)
            for d in deteriorations(readings, limits)]


def series(kind: Kind, *totals: int) -> list[Reading]:
    return [reading(total, 20 * i, kind) for i, total in enumerate(totals)]


def test_the_nihss_warns_at_4_points_and_not_at_3() -> None:
    assert warned(series("nihss", 7, 10)) == []
    assert warned(series("nihss", 7, 11)) == [("nihss-rise", 7, 11, 4)]
    assert warned(series("nihss", 14, 9, 4)) == []  # getting better
    assert warned(series("nihss", 12)) == []  # nothing to compare with


def test_the_gcs_warns_at_2_points_and_not_at_1() -> None:
    assert warned(series("gcs", 15, 14)) == []
    assert warned(series("gcs", 15, 13)) == [("gcs-fall", 15, 13, 2)]
    assert warned(series("gcs", 9, 12, 15)) == []


def test_it_counts_from_the_best_so_far_not_from_the_last() -> None:
    assert warned(series("nihss", 14, 6, 8, 10)) == [("nihss-rise", 6, 10, 4)]  # never 4 at once
    assert warned(series("gcs", 13, 15, 14, 13)) == [("gcs-fall", 15, 13, 2)]


def test_one_warning_for_an_episode() -> None:
    assert warned(series("nihss", 6, 10, 10, 10)) == [("nihss-rise", 6, 10, 4)]
    assert warned(series("nihss", 6, 10, 12, 11)) == [("nihss-rise", 6, 10, 4),
                                                      ("nihss-rise", 6, 12, 6)]  # worse still
    assert warned(series("nihss", 6, 10, 7, 10)) == [("nihss-rise", 6, 10, 4),
                                                     ("nihss-rise", 6, 10, 4)]  # it had recovered


def test_the_two_scales_never_mix() -> None:
    mixed = [reading(5, 0), reading(15, 0, "gcs"), reading(9, 20), reading(15, 20, "gcs")]
    assert warned(mixed) == [("nihss-rise", 5, 9, 4)]


def test_an_untestable_item_neither_raises_nor_hides_a_warning() -> None:
    intubated = [reading(15, 0, "gcs"), reading(10, 20, "gcs", VERBAL)]
    assert warned(intubated) == []  # 10 of 10 possible, not a fall of 5
    later = [*intubated, reading(8, 40, "gcs", VERBAL)]
    assert warned(later) == [("gcs-fall", 10, 8, 2)]  # against the same items


def test_what_cannot_be_compared() -> None:
    whole, untested, again = (reading(15, 0, "gcs"), reading(10, 20, "gcs", VERBAL),
                              reading(9, 40, "gcs", VERBAL))
    other = reading(5, 30)  # the other scale's first total
    assert not_comparable([whole, untested, again, other]) == {untested.entry_id}
    assert not_comparable([untested]) == set() == not_comparable([])  # nothing before it
    assert not_comparable([whole, reading(13, 0, "gcs", EYE)]) == set()  # the same minute


def test_a_late_entry_gives_the_same_answer_as_one_in_order() -> None:
    in_order = [reading(6, 0), reading(8, 20), reading(10, 40)]
    late = [in_order[0], in_order[2], in_order[1]]
    assert deteriorations(late, Limits()) == deteriorations(in_order, Limits())


def test_two_totals_at_one_minute_disagree_but_show_no_change() -> None:
    same_minute = [reading(6, 0, recorded=1), reading(11, 0, recorded=2)]
    assert warned(same_minute) == [] == warned(same_minute[::-1])
    assert warned([*same_minute, reading(10, 20)]) == [("nihss-rise", 6, 10, 4)]


def test_a_correction_is_unsettled_until_its_newest_version_is_verified() -> None:
    first, second, third, other = (uuid.uuid4() for _ in range(4))
    chain = {second: first, third: second}  # third corrects second, which corrected first
    assert unsettled(chain, {third, other}) == {first, second}
    assert unsettled(chain, {other}) == set()
    assert unsettled({}, {other}) == set()


def test_the_limits_are_settings() -> None:
    assert limits_from_env({}) == Limits(4, 2)
    assert limits_from_env({"SHRI_FLOWSHEET_NIHSS_RISE_POINTS": "2",
                            "SHRI_FLOWSHEET_GCS_FALL_POINTS": "3"}) == Limits(2, 3)
    assert warned(series("nihss", 7, 9), Limits(nihss_rise=2)) == [("nihss-rise", 7, 9, 2)]
    for bad in ("0", "-1", "four", "99"):
        with pytest.raises(ValueError):
            limits_from_env({"SHRI_FLOWSHEET_NIHSS_RISE_POINTS": bad})


# ----------------------------------------------------------------------------------- late checks
def test_late_from_the_due_time_and_overdue_10_minutes_after() -> None:
    def at(minutes: float) -> str:
        return check_status(T0, T0 + timedelta(minutes=minutes))

    assert [at(-0.1), at(0), at(9.9), at(10), at(60)] == [
        "waiting", "late", "late", "overdue", "overdue"]
