"""The flowsheet's AI trend summary without a database (#635 W8): what the model is sent, which
sentences are kept, that every number is an entry's own, the switch, and who may read it.
Synthetic data only."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest

from app.core.deps import DEV_USERS
from app.core.errors import Conflict, NotFound
from app.db.models.enums import AIFeature, AIRequestStatus
from app.modules.ai import flowsheet_summaries as trends
from app.modules.ai.schemas import FlowsheetSummaryCreate
from app.modules.ai.service import OutputRejected

from .fakes import FakeAIRepository

T0 = datetime(2026, 12, 17, 18, 5, tzinfo=UTC)  # 10:05 in San Jose
ZONE = "America/Los_Angeles"
MD = DEV_USERS["md"]


def totals(*given: tuple[str, int]) -> tuple[trends.VerifiedTotal, ...]:
    return tuple(trends.VerifiedTotal(uuid4(), scale, total,  # type: ignore[arg-type]
                                      T0 + timedelta(minutes=25 * i))
                 for i, (scale, total) in enumerate(given))


NIHSS = totals(("nihss", 14), ("nihss", 9), ("nihss", 11))
GCS = totals(("gcs", 12), ("gcs", 15), ("gcs", 13))


def kept(*sentences: str, of: tuple[trends.VerifiedTotal, ...] = NIHSS) -> list[str]:
    return [text for text, _ in trends.checked(sentences, of)]


# --------------------------------------------------------------------------- what is kept
def test_true_sentences_are_kept() -> None:
    for text in ("NIHSS improved from {S1} to {S2}, but rose to {S3}.",
                 "The NIHSS total fell from {S1} to {S2}, then worsened to {S3}.",
                 "The NIHSS was {S1}."):
        assert kept(text) == [text], text
    assert kept("GCS improved from {S1} to {S2}, then fell to {S3}.", of=GCS)
    same = totals(("nihss", 7), ("nihss", 7))
    assert kept("NIHSS stayed unchanged from {S1} to {S2}.", of=same)
    assert kept("NIHSS improved from {S1} to {S2}.", "It then rose to {S3}.") == [
        "NIHSS improved from {S1} to {S2}.", "It then rose to {S3}."]


@pytest.mark.parametrize("text", [
    "NIHSS worsened from {S1} to {S2}.",                           # it improved
    "NIHSS improved from {S1} to {S2}, then improved to {S3}.",    # the second step is false
    "NIHSS rose from {S1} to {S2}.",
    "NIHSS stayed unchanged from {S1} to {S2}.",
    "NIHSS was {S1} and then {S2}.",                               # no direction at all
    "NIHSS improved from {S2} to {S1}.",                           # backwards in time
    "NIHSS was {S1}, improved."])                                  # checked against nothing
def test_a_wrong_or_unchecked_direction_is_dropped(text: str) -> None:
    assert kept(text) == []


def test_the_gcs_goes_the_other_way() -> None:
    assert kept("GCS improved from {S2} to {S3}.", of=GCS) == []
    assert kept("GCS worsened from {S2} to {S3}.", of=GCS) == ["GCS worsened from {S2} to {S3}."]


@pytest.mark.parametrize("text", [
    "NIHSS improved from {S1} to {S2}, consistent with reperfusion.",
    "NIHSS improved from {S1} to {S2} after thrombolysis.",
    "This suggests a large vessel occlusion; NIHSS fell from {S1} to {S2}.",
    "NIHSS improved significantly from {S1} to {S2}.",
    "NIHSS improved from {S1} to {S2}; repeat the CT.",
    "The patient is stable.",
    "NIHSS improved from 14 to {S2}.",           # a number of its own
    "NIHSS improved by 5 from {S1} to {S2}.",
    "NIHSS improved from {S1} to {S9}.",         # no such line
    "NIHSS improved from {S1} to {S2} (better).",
    "GCS improved from {S1} to {S2}.",           # the NIHSS's lines
    ""])
def test_a_diagnosis_advice_a_number_or_another_word_is_dropped(text: str) -> None:
    assert kept(text) == []


def test_every_number_is_the_entrys_own_with_its_time() -> None:
    filled = trends.fill("NIHSS improved from {S1} to {S2}, but rose to {S3}.", NIHSS,
                         ZoneInfo(ZONE))
    assert filled == "NIHSS improved from 14 at 10:05 to 9 at 10:30, but rose to 11 at 10:55."
    overnight = (NIHSS[0], trends.VerifiedTotal(uuid4(), "nihss", 9, T0 + timedelta(hours=20)))
    assert trends.fill("NIHSS improved from {S1} to {S2}.", overnight, ZoneInfo(ZONE)) == (
        "NIHSS improved from 14 at 10:05 on Dec 17 to 9 at 06:05.")


# ------------------------------------------------------------------------------ the model call
class FakeModel:
    model = "fake"

    def __init__(self, *sentences: str) -> None:
        self.sentences, self.calls = list(sentences), 0
        self.sent: list[dict[str, str]] = []

    async def complete(self, messages: list[dict[str, str]], **_: Any) -> Any:
        import json

        from app.modules.ai.model_client import ModelReply
        self.calls, self.sent = self.calls + 1, messages
        return ModelReply(content=json.dumps({"sentences": self.sentences}), model="fake",
                          prompt_tokens=1, completion_tokens=1, latency_ms=1)


async def ask(repo: FakeAIRepository, model: FakeModel,
              given: tuple[trends.VerifiedTotal, ...]) -> UUID:
    return await trends.summarize(None, repo, model, uuid4(),  # type: ignore[arg-type]
                                  trends.Trend(uuid4(), ZONE, given))


async def test_the_model_sees_the_verified_scores_and_nothing_else() -> None:
    repo, model = FakeAIRepository(), FakeModel("NIHSS improved from {S1} to {S2}, but rose to "
                                                "{S3}.")
    made = repo.suggestions[await ask(repo, model, NIHSS)]
    assert model.sent[1]["content"] == (
        "The verified scores:\nS1: NIHSS 14, 10:05\nS2: NIHSS 9, 10:30\nS3: NIHSS 11, 10:55")
    assert "Never name a diagnosis" in model.sent[0]["content"]
    statement, = made.content["statements"]
    assert statement["text"].startswith("NIHSS improved from 14 at 10:05")
    assert [(r["entryId"], r["total"]) for r in statement["readings"]] == [
        (str(t.entry_id), t.total) for t in NIHSS]
    assert made.content["latestVerifiedAt"] == NIHSS[-1].effective_at.isoformat()
    assert [s.resource_id for s in repo.requests[-1].sources] == [t.entry_id for t in NIHSS]


async def test_a_summary_that_stops_before_the_newest_score_is_refused() -> None:
    repo = FakeAIRepository()
    for model in (FakeModel("NIHSS improved from {S1} to {S2}."), FakeModel(), FakeModel(
            "NIHSS improved from {S1} to {S2}.", "It then improved to {S3}.")):  # the last: false
        with pytest.raises(OutputRejected):
            await ask(repo, model, NIHSS)
    assert repo.suggestions == {}
    assert {r.status for r in repo.requests} == {AIRequestStatus.FAILED}


async def test_with_too_little_to_compare_the_model_is_not_called() -> None:
    repo, model = FakeAIRepository(), FakeModel("anything")
    for given in ((), NIHSS[:1], (NIHSS[0], GCS[1])):
        made = repo.suggestions[await ask(repo, model, given)]
        assert made.content["insufficientEvidence"] is True and made.content["statements"] == []
    assert model.calls == 0


async def test_one_score_of_the_other_scale_is_left_out() -> None:
    repo, model = FakeAIRepository(), FakeModel("NIHSS improved from {S1} to {S2}.")
    await ask(repo, model, (*NIHSS[:2], GCS[2]))
    assert "GCS" not in model.sent[1]["content"]


# --------------------------------------------------------------------------- the two routes
async def test_with_the_switch_off_nothing_is_read() -> None:
    async def never(*_: Any) -> trends.Trend:
        raise AssertionError("the visit must not be read")

    body = FlowsheetSummaryCreate(encounter_id=uuid4())
    for repo in (FakeAIRepository(clinic_on=False),
                 FakeAIRepository(features_on=set(AIFeature) - {AIFeature.CHART_SUMMARY})):
        with pytest.raises(Conflict) as refused:
            await trends.create(None, repo, None, never, MD, body,  # type: ignore[arg-type]
                                lambda ids: None)
        assert refused.value.code == "feature-disabled"


async def test_only_its_requester_reads_it() -> None:
    async def open_chart(*_: Any) -> None:
        return None

    repo, model = FakeAIRepository(), FakeModel("NIHSS improved from {S1} to {S2}, but rose to "
                                                "{S3}.")
    made = await ask(repo, model, NIHSS)
    repo.requested_by[made] = DEV_USERS["app"].id
    with pytest.raises(NotFound):
        await trends.get(None, repo, open_chart, MD, made)  # type: ignore[arg-type]
    with pytest.raises(NotFound):
        await trends.get(None, repo, open_chart, MD, uuid4())  # type: ignore[arg-type]
