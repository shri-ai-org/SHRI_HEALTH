"""The assistant bubble's dashboard mode without a database (D128): blocks from the readers' items
only, pending by priority, the model sees counts only, and classification stays within the page.
Synthetic data only (Robert Miller is the demo seed's fictional patient)."""

from __future__ import annotations

import datetime as dt
from uuid import uuid4

from app.modules.ai import assistant as a

UTC = dt.UTC
DAY = dt.date(2026, 12, 15)
NOW = dt.datetime(2026, 12, 15, 0, 0, tzinfo=UTC)
ROBERT, LINDA = uuid4(), uuid4()
VISITS = (
    a.Visit(uuid4(), ROBERT, "Robert Miller", dt.datetime(2026, 12, 15, 17, 40, tzinfo=UTC),
            "09:40", "Follow-up", "checked-in"),
    a.Visit(uuid4(), LINDA, "Linda Thompson", dt.datetime(2026, 12, 15, 17, 0, tzinfo=UTC),
            "09:00", "Follow-up", "fulfilled"),
)
NOTE, REFILL, TODO = uuid4(), uuid4(), uuid4()
PENDING = (
    a.Pending("todo", "Call the lab about the repeat potassium", "normal", "TodoNote", TODO),
    a.Pending("refill-request", "Refill request: metformin, Robert Miller", "normal",
              "RefillRequest", REFILL, dt.datetime(2026, 12, 15, 20, 0, tzinfo=UTC)),
    a.Pending("unsigned-note", "Unsigned note: Linda Thompson, today", "high", "Composition",
              NOTE),
)
READ = a.Read(visits=VISITS, pending=PENDING, unavailable=("messages",))


def test_summarize_my_day_is_schedule_waiting_and_pending_with_links() -> None:
    schedule, waiting, pending = a.blocks("summarize-my-day", READ, now=NOW)
    assert schedule["columns"] == ["Time", "Patient", "Visit", "Status"]
    assert [r["cells"][1] for r in schedule["rows"]] == ["Linda Thompson", "Robert Miller"]
    assert schedule["rows"][0]["link"]["resourceType"] == "Appointment"
    assert [p["displayName"] for p in waiting["patients"]] == ["Robert Miller"]
    assert waiting["patients"][0]["patientId"] == str(ROBERT)
    assert [i["link"]["resourceId"] for i in pending["items"]] == [str(NOTE), str(REFILL),
                                                                    str(TODO)]


def test_pending_is_high_first_then_due_then_undated() -> None:
    ordered = a.by_priority(PENDING)
    assert [p.kind for p in ordered] == ["unsigned-note", "refill-request", "todo"]
    [block] = a.blocks("pending-for-me", READ, now=NOW)
    assert block["items"][0]["priority"] == "high"


def test_consultations_split_past_and_upcoming() -> None:
    past = a.Visit(uuid4(), ROBERT, "Robert Miller", dt.datetime(2026, 9, 15, 16, 30, tzinfo=UTC),
                   "09:30", "Follow-up", "fulfilled")
    upcoming, before = a.blocks("consultations", a.Read(visits=VISITS + (past,)), now=NOW)
    assert upcoming["title"] == "Upcoming consultations" and len(upcoming["rows"]) == 2
    assert before["title"] == "Past consultations" and len(before["rows"]) == 1


def test_the_narrative_sees_counts_only() -> None:
    system, user = a.narrative_messages("summarize-my-day", READ)
    text = system["content"] + user["content"]
    assert "visits: 2" in text and "waiting: 1" in text and "unsigned-note: 1" in text
    for private in ("Robert", "Linda", "metformin", "potassium", str(ROBERT)):
        assert private not in text
    assert a.narrative_text({"text": "Two visits today; one patient is waiting."})
    assert a.narrative_text({"text": "<b>Two</b> visits"}) is None
    assert a.narrative_text("not json") is None


def test_classification_stays_within_the_page() -> None:
    _, user = a.classify_messages("what is waiting for me", patient_open=False)
    assert user["content"].startswith("No chart is open")
    assert a.classified({"intent": "pending-for-me"}, patient_open=False) == "pending-for-me"
    assert a.classified({"intent": "lab-trend"}, patient_open=False) == "summarize-my-day"
    assert a.classified({"intent": "summarize-my-day"}, patient_open=True) == "free-text"
    assert a.classified({"intent": "drop-tables"}, patient_open=True) == "free-text"


def test_both_prompts_carry_the_shared_data_rule() -> None:
    from app.modules.ai.prompts import DATA_RULE
    assert DATA_RULE in a.narrative_messages("summarize-my-day", READ)[0]["content"]
    assert DATA_RULE in a.classify_messages("x", patient_open=False)[0]["content"]


def test_a_patient_no_longer_readable_is_left_out_of_a_stored_block() -> None:
    block = {"type": "table", "title": "Today's schedule", "columns": ["Time"], "rows": [
        {"cells": ["09:00"], "_patient": str(ROBERT)},
        {"cells": ["10:00"], "_patient": str(LINDA)}]}
    shown = a._public(block, lambda p: p == str(ROBERT))
    assert shown is not None and shown["rows"] == [{"cells": ["09:00"]}]
