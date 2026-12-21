"""Reading what was typed in a patient search box, and what counts as near (#635 W15)."""

from __future__ import annotations

from datetime import date

import pytest

from ..typed_search import Candidate, Typed, read, slips

TODAY = date(2026, 12, 16)
BORN = date(1984, 7, 19)
LINDA = Candidate(names=(("Linda", "Marie", "Thompson"), ("Lindy", "O’Brien")), mrn="SJ-000123",
                  birth_date=BORN, phones=("+14085550123",))


def near(query: str, who: Candidate = LINDA) -> int | None:
    return slips(read(query, TODAY), who)


@pytest.mark.parametrize("query", [
    "Thompson 7/19/1984", "thompson 07-19-1984", "1984-07-19 thompson", "thompson Jul 19 1984",
    "Thompson, July 19th, 1984", "19 jul 1984 thompson", "  thompson   7.19.1984 "])
def test_a_date_of_birth_is_read_in_the_usual_forms(query: str) -> None:
    assert read(query, TODAY) == Typed(("thompson",), (BORN,))


def test_a_two_digit_year_is_read_both_ways_and_never_in_the_future() -> None:
    assert read("7/19/25", TODAY).birth_dates == (date(1925, 7, 19), date(2025, 7, 19))
    assert read("7/19/84", TODAY).birth_dates == (BORN,)


@pytest.mark.parametrize("query", ["13/40/1984", "2/30/1984", "7/19", "7/19-1984", "1/1/1850"])
def test_what_is_not_a_date_stays_a_word(query: str) -> None:
    assert read(query, TODAY) == Typed((query,))


@pytest.mark.parametrize("query", [
    "4085550123", "408 555 0123", "(408) 555-0123", "+1 408.555.0123", "1-408-555-0123"])
def test_a_full_phone_number_is_read_with_any_spacing(query: str) -> None:
    assert read(query, TODAY) == Typed((), (), "+14085550123")
    assert read(f"linda {query}", TODAY) == Typed(("linda",), (), "+14085550123")


@pytest.mark.parametrize("query", ["555-0123", "408555012", "24085550123", "SJ-000123"])
def test_part_of_a_number_is_never_a_phone(query: str) -> None:
    assert read(query, TODAY).phone is None


@pytest.mark.parametrize(("query", "expected"), [
    ("thompson", 0), ("thomson", 1), ("tohmpson", 1), ("thompsen", 1), ("thomsen", 2),
    ("thomp", 0), ("tompso", 1),  # the start of a name, with a slip
    ("lida", 1), ("linda thmpson", 1), ("lnida tompson", 2),
    ("obrien", 0), ("O'Brian", 1), ("o brien", 0), ("lindathompson", 0), ("thom pson", 0),
    ("thom psan", 1), ("thommppson", 2), ("thomson sj-000123", 1)])
def test_names_with_slips(query: str, expected: int) -> None:
    assert near(query) == expected


@pytest.mark.parametrize("query", [
    "lin da x", "lxn", "tho lmn",           # short words must match exactly
    "thxmxsxn", "robert", "linda kuhlman",  # too far, or one word that fits nothing
    "sj-000124", ""])
def test_what_is_not_near(query: str) -> None:
    assert near(query) is None


def test_accents_dont_count() -> None:
    jose = Candidate((("José", "Núñez"),), "SJ-000200", None, ())
    assert near("jose nunez", jose) == 0 and near("josé nuñes", jose) == 1


@pytest.mark.parametrize(("born", "expected"), [
    ("7/19/1984", 0), ("7/19/1948", 1), ("7/18/1984", 1), ("7/19/1985", 1), ("8/19/1984", 1),
    ("9/17/1984", None), ("7/20/1984", None), ("6/18/1984", None)])
def test_a_date_with_a_slip_counts_beside_a_name(born: str, expected: int | None) -> None:
    assert near(f"thompson {born}") == expected


def test_the_day_and_month_the_other_way_round() -> None:
    april = Candidate((("Ana", "Reyes"),), "SJ-1", date(1990, 4, 11), ())
    assert near("reyes 11/4/1990", april) == 1


def test_a_phone_with_a_slip_counts_beside_a_name() -> None:
    assert near("linda 408-555-0123") == 0
    assert near("linda 408-555-0132") == near("linda 408-555-0124") == 1
    assert near("linda 408-555-0199") is None


@pytest.mark.parametrize("query", ["7/19/1948", "408-555-0132", "7/19/1984", "408-555-0123"])
def test_a_date_or_phone_alone_is_never_near_anybody(query: str) -> None:
    assert near(query) is None
    assert near(f"robert {query}") is None  # nor with a name that doesn't fit
