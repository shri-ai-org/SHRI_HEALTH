"""The trend's values and ranges as the observations give them (api.lab_series_reader's helpers);
no database. Synthetic values only."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal

from app.db.timeline import LabPoint
from app.modules.ai import api


def _point(value: Decimal | None, text: str | None = None, low: Decimal | None = None,
           high: Decimal | None = None, range_text: str | None = None) -> LabPoint:
    return LabPoint(uuid.uuid4(), None, dt.datetime(2026, 6, 1, tzinfo=dt.UTC), "4548-4", value,
                    text, "%", low, high, range_text, None, "final")


def test_values_are_the_numbers_recorded_without_trailing_zeros() -> None:
    assert api._trend_value(_point(Decimal("7.20"))) == "7.2"
    assert api._trend_value(_point(Decimal("10"))) == "10"
    assert api._trend_value(_point(None, "positive")) == "positive"
    assert api._trend_value(_point(None)) is None


def test_the_range_is_the_reports_text_or_its_bounds() -> None:
    assert api._trend_range(_point(Decimal("7"), range_text="<5.7")) == "<5.7"
    assert api._trend_range(_point(Decimal("7"), low=Decimal("4.0"),
                                   high=Decimal("5.6"))) == "4–5.6"
    assert api._trend_range(_point(Decimal("7"))) is None
