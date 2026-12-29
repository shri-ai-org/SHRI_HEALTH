"""The one sensitivity-label list (app.core.sensitivity): its exact labels, that the AI module
and the chart reads use the same list, and that it imports in either order with app.db and
app.modules (a fresh interpreter for each, since this process has imported both already)."""
from __future__ import annotations

import subprocess
import sys

import pytest

from app.core import access, sensitivity
from app.db import care_gaps, history_search, labelled_records, timeline
from app.db.models.enums import SecurityLabel
from app.modules.ai import labels as ai_labels


def test_the_nine_sensitive_labels() -> None:
    assert sensitivity.SENSITIVE_LABELS == (
        "R", "V", "PSY", "SUD", "ETH", "HIV", "SEX", "SOC", "CEL")


def test_every_label_but_the_ordinary_levels_is_sensitive() -> None:
    ordinary = {SecurityLabel.LOW, SecurityLabel.MODERATE, SecurityLabel.NORMAL}
    assert sensitivity.SENSITIVE_LABELS == tuple(
        label.value for label in SecurityLabel if label not in ordinary)


def test_restricted_and_never_opened_labels_are_sensitive() -> None:
    assert sensitivity.RESTRICTED_LABELS == ("R", "V")
    assert set(sensitivity.RESTRICTED_LABELS) <= set(sensitivity.SENSITIVE_LABELS)
    assert sensitivity.NEVER_OPENED == {"PSY", "SUD", "ETH"}
    assert sensitivity.NEVER_OPENED <= set(sensitivity.SENSITIVE_LABELS)


def test_the_ai_and_the_chart_reads_use_the_same_list() -> None:
    assert ai_labels.SENSITIVE_LABELS is sensitivity.SENSITIVE_LABELS
    for reader in (labelled_records, history_search, care_gaps):
        assert vars(reader)["SENSITIVE_LABELS"] is sensitivity.SENSITIVE_LABELS, reader
    assert vars(timeline)["labelled_records"] is labelled_records
    assert access.RESTRICTED_LABELS is sensitivity.RESTRICTED_LABELS
    assert vars(history_search)["RESTRICTED_LABELS"] is sensitivity.RESTRICTED_LABELS


@pytest.mark.parametrize("code", [
    # alone: it loads nothing from app.db or app.modules
    "import sys, app.core.sensitivity\n"
    "assert not [m for m in sys.modules if m.startswith(('app.db', 'app.modules'))]\n",
    # the database first, then the AI module's labels
    "import app.db, app.db.models, app.db.care_gaps, app.db.history_search, app.db.timeline\n"
    "import app.modules.ai.labels\n",
    # the AI module's labels first, then the database
    "import app.modules.ai.labels\n"
    "import app.db, app.db.models, app.db.care_gaps, app.db.history_search, app.db.timeline\n",
], ids=["alone", "db-first", "ai-labels-first"])
def test_it_imports_in_any_order(code: str) -> None:
    subprocess.run([sys.executable, "-c", code], check=True, timeout=120)  # noqa: S603  (fixed code)
