"""The AI trend summary of the stroke flowsheet (#635 W8; contracts/openapi/modules/ai.yaml:
createFlowsheetSummary, getFlowsheetSummary): two or three sentences on what the verified NIHSS
and GCS totals of one visit did.

**Who asks.** A clinician with ``chart-summaries:create`` (MD, APP); the summary is theirs alone.
Behind the ``chart-summary`` switch and the per-role switch, as every chart summary.

**What the model sees.** The visit's **verified** totals with their times, as numbered lines, and
nothing else: no name, no diagnosis, no note, no pending score. A total with an untestable item is
left out, because it can't be compared with a whole one.

**What the model can say.** It never writes a number. It puts a placeholder ({S1}) where a total
belongs, and the server fills in that entry's total and time. ``checked`` then keeps a sentence
only when:
- its words are all in ``WORDS`` (the scales' names, a few joining words and the words for going up,
  going down and staying the same), so it can't name a diagnosis, a cause, a treatment or advice;
- every direction it states is the true one between the two totals it joins;
- it is about one scale.
Whatever fails is dropped. If what is left doesn't reach the newest total, the whole reply is
refused: a summary that stops before the latest change would mislead.

**It never touches the warnings,** which are fixed rules (encounters/flowsheets_rules.py, D99).

**Where it is kept.** One ``ai_suggestion`` (target type ``FlowsheetSummary``, feature
``chart-summary``), readable by its requester only. While no verified entry is added or corrected,
asking again returns the same summary without calling the model. Nothing of it is logged.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import CurrentUser
from app.core.errors import NotFound
from app.core.long_running import Operation
from app.db.models.enums import AIConfidence, AIFeature, AIRequestStatus

from . import calls
from .differentials import ChartCheck
from .output import DROP, prune
from .prompts import system_message
from .repository import AIRepository, SuggestionRecord
from .schemas import (
    FlowsheetSummary,
    FlowsheetSummaryCreate,
    FlowsheetSummaryStatement,
    SourceRef,
)
from .service import OutputRejected, ensure_enabled

FLOWSHEET_SUMMARY = "FlowsheetSummary"
KIND = "ai.flowsheet-summary"
PROMPT_CODE = "flowsheet-summary"
MAX_STATEMENTS = 3
MAX_READINGS = 60  # about a day at 2 to 3 an hour; the newest are kept
MAX_ENTRIES = 200  # what is read to find them, pending and incomplete ones included
MAX_OUTPUT_TOKENS = 600
Scale = Literal["nihss", "gcs"]
NAMES: dict[str, str] = {"nihss": "NIHSS", "gcs": "GCS"}


@dataclass(frozen=True)
class VerifiedTotal:
    """One verified, whole total of the visit."""
    entry_id: UUID
    scale: Scale
    total: int
    effective_at: datetime


@dataclass(frozen=True)
class Trend:
    patient_id: UUID
    time_zone: str  # the facility's (D40)
    totals: tuple[VerifiedTotal, ...]  # in time order


#: Reads the visit's trend as the user, through the encounters' service: 404, or 403 (D37).
TrendReader = Callable[[AsyncSession, CurrentUser, UUID], Awaitable[Trend]]

SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["sentences"],
    "properties": {"sentences": {
        "type": "array", "maxItems": MAX_STATEMENTS,
        "items": {"type": "string", "minLength": 1, "maxLength": 300}}},
}

# ------------------------------------------------------------------ what a sentence may be made of
_IMPROVED = {"improved", "improving"}
_WORSENED = {"worsened", "worsening"}
_UP = {"rose", "risen", "rising", "increased", "climbed", "up"}
_DOWN = {"fell", "fallen", "falling", "dropped", "decreased", "down"}
_SAME = {"stayed", "remained", "held", "unchanged", "same", "steady"}
DIRECTIONS = frozenset(_IMPROVED | _WORSENED | _UP | _DOWN | _SAME)
WORDS = DIRECTIONS | frozenset({
    "nihss", "gcs", "the", "a", "total", "score", "it", "its", "was", "is", "has", "had", "from",
    "to", "at", "and", "then", "but", "later", "after", "before", "again", "further", "back",
    "which"})
_PLACEHOLDER = re.compile(r"\{S([0-9]{1,3})\}")
_WORD = re.compile(r"[A-Za-z]+")
_PLAIN = re.compile(r"^[A-Za-z ,.;]*$")


def _holds(word: str, scale: Scale, before: int, after: int) -> bool:
    """Whether a direction word is true of two totals. Lower is better for the NIHSS, higher for
    the GCS."""
    if word in _SAME:
        return after == before
    if word in _UP:
        return after > before
    if word in _DOWN:
        return after < before
    better = after < before if scale == "nihss" else after > before
    return better if word in _IMPROVED else after != before and not better


def checked(sentences: Sequence[str], totals: Sequence[VerifiedTotal]
            ) -> list[tuple[str, list[VerifiedTotal]]]:
    """The sentences that pass every check above, with the totals each cites, in order."""
    kept: list[tuple[str, list[VerifiedTotal]]] = []
    last: dict[Scale, VerifiedTotal] = {}  # the last total told so far, for "It then rose to ..."
    for sentence in sentences:
        text = " ".join(sentence.split())
        cited = _cited(text, totals)
        if cited is None or not _true(text, cited, last.get(cited[0].scale)):
            continue
        kept.append((text, cited))
        last[cited[0].scale] = cited[-1]
    return kept


def _cited(text: str, totals: Sequence[VerifiedTotal]) -> list[VerifiedTotal] | None:
    """The totals a sentence cites, or None when it isn't one of ours: a number, a word outside
    the list, an unknown placeholder, two scales, or times out of order."""
    bare = _PLACEHOLDER.sub(" ", text)
    if not _PLAIN.match(bare) or {w.lower() for w in _WORD.findall(bare)} - WORDS:
        return None
    numbers = [int(n) for n in _PLACEHOLDER.findall(text)]
    if not numbers or not all(1 <= n <= len(totals) for n in numbers):
        return None
    cited = [totals[n - 1] for n in numbers]
    scales = {t.scale for t in cited}
    named = {w for w in (w.lower() for w in _WORD.findall(bare)) if w in NAMES}
    if len(scales) != 1 or named - scales:
        return None
    if any(a >= b for a, b in zip(numbers, numbers[1:], strict=False)):
        return None
    return cited


def _true(text: str, cited: list[VerifiedTotal], told: VerifiedTotal | None) -> bool:
    """Every step from one total to the next states its direction, and states it truly. Words
    before the first total belong to the first step: "improved from {S1} to {S2}"."""
    parts = [{w.lower() for w in _WORD.findall(p)} & DIRECTIONS
             for p in _PLACEHOLDER.split(text)[::2]]
    if parts[-1]:  # a direction after the last total has nothing to be checked against
        return False
    if told is not None and told.effective_at < cited[0].effective_at and len(cited) == 1:
        steps = [(told, cited[0], parts[0])]
    elif len(cited) == 1:
        return not parts[0]  # one total alone: "The NIHSS was {S1}."
    else:
        steps = [(cited[0], cited[1], parts[0] | parts[1])]
        steps += [(cited[i], cited[i + 1], parts[i + 1]) for i in range(1, len(cited) - 1)]
    return all(words and all(_holds(w, b.scale, a.total, b.total) for w in words)
               for a, b, words in steps)


def _when(at: datetime, zone: ZoneInfo, newest: datetime) -> str:
    local = at.astimezone(zone)
    day = "" if local.date() == newest.astimezone(zone).date() else f" on {local:%b} {local.day}"
    return f"{local:%H:%M}{day}"


def fill(text: str, totals: Sequence[VerifiedTotal], zone: ZoneInfo) -> str:
    """The sentence with each placeholder as its entry's own total and time."""
    newest = max(t.effective_at for t in totals)

    def value(found: re.Match[str]) -> str:
        t = totals[int(found[1]) - 1]
        return f"{t.total} at {_when(t.effective_at, zone, newest)}"

    return _PLACEHOLDER.sub(value, text)


# --------------------------------------------------------------------------------- the model call
FLOWSHEET_SUMMARY_V1 = "\n".join((
    "You describe how a patient's stroke scores changed during one visit, for the doctor. The "
    "verified scores are given as numbered lines (S1, S2, ...), oldest first.",
    "Return only a JSON object, with no other text:",
    '{"sentences": ["NIHSS improved from {S1} to {S3}, but rose to {S4}."]}',
    "Rules:",
    f"- Two or {MAX_STATEMENTS} short sentences; each is about one scale, NIHSS or GCS.",
    "- Never write a number, a time or a date. Write the placeholder of a line, such as {S2}, "
    "where its score belongs; the score and its time are filled in for you.",
    "- Tell the turning points in time order, and always end each scale with its newest score.",
    "- For each step from one score to the next, say its direction with one of these words: "
    "improved, worsened, rose, fell, increased, decreased, stayed, unchanged. A lower NIHSS is "
    "better; a higher GCS is better.",
    "- Besides those, use only: NIHSS, GCS, the, total, score, it, was, has, from, to, at, and, "
    "then, but, later, after, again, further, back.",
    "- Never name a diagnosis, a cause, a treatment, a risk or advice, and never judge how "
    "serious a change is.",
))


def _comparable(totals: Sequence[VerifiedTotal]) -> list[VerifiedTotal]:
    """The newest totals of each scale that has at least two to compare, in time order."""
    newest = list(totals)[-MAX_READINGS:]
    count = {scale: sum(t.scale == scale for t in newest) for scale in NAMES}
    return [t for t in newest if count[t.scale] >= 2]


def render(totals: Sequence[VerifiedTotal], zone: ZoneInfo) -> list[dict[str, str]]:
    newest = max(t.effective_at for t in totals)
    lines = "\n".join(f"S{i}: {NAMES[t.scale]} {t.total}, {_when(t.effective_at, zone, newest)}"
                      for i, t in enumerate(totals, 1))
    return [system_message(FLOWSHEET_SUMMARY_V1),
            {"role": "user", "content": f"The verified scores:\n{lines}"}]


def _reading(t: VerifiedTotal) -> dict[str, Any]:
    return {"entryId": str(t.entry_id), "total": t.total,
            "effectiveAt": t.effective_at.isoformat(), "verification": "verified"}


def _content(trend: Trend, kept: Sequence[tuple[str, list[VerifiedTotal]]],
             totals: Sequence[VerifiedTotal]) -> dict[str, Any]:
    zone = ZoneInfo(trend.time_zone)
    return {"statements": [{"text": fill(text, totals, zone),
                            "readings": [_reading(t) for t in cited]} for text, cited in kept],
            "insufficientEvidence": not kept,
            "latestVerifiedAt": trend.totals[-1].effective_at.isoformat()
            if trend.totals else None,
            "basis": basis(trend)}


def basis(trend: Trend) -> list[str]:
    """Which entries a summary stands on: it is made again only when these change."""
    return [str(t.entry_id) for t in trend.totals]


async def summarize(db: AsyncSession, repo: AIRepository, model: Any, encounter_id: UUID,
                    trend: Trend) -> UUID:
    totals = _comparable(trend.totals)
    if not totals:  # nothing to compare: say so, without calling the model
        return await _nothing_yet(db, repo, model, encounter_id, trend)
    call = calls.Call(feature=AIFeature.CHART_SUMMARY, name=PROMPT_CODE,
                      messages=render(totals, ZoneInfo(trend.time_zone)), schema=SUMMARY_SCHEMA,
                      max_tokens=MAX_OUTPUT_TOKENS,
                      sources=[SourceRef("Observation", t.entry_id) for t in totals],
                      patient_id=trend.patient_id, encounter_id=encounter_id)
    reply, record = await calls.complete(db, repo, model, call)
    raw, _ = prune(reply.raw, SUMMARY_SCHEMA)
    kept = checked(raw["sentences"], totals) if raw is not DROP else []
    told = {t.entry_id for _, cited in kept for t in cited}
    newest = {t.scale: t.entry_id for t in totals}  # each scale's last one
    if not told.issuperset(newest.values()):
        raise OutputRejected(await record(AIRequestStatus.FAILED, reply.reply,
                                          "output-rejected: it doesn't reach the newest score"))
    request_id = await record(AIRequestStatus.COMPLETED, reply.reply, None)
    return await _keep(db, repo, request_id, encounter_id, trend, _content(trend, kept, totals))


async def _keep(db: AsyncSession, repo: AIRepository, request_id: UUID, encounter_id: UUID,
                trend: Trend, content: dict[str, Any]) -> UUID:
    enough = not content["insufficientEvidence"]
    return await repo.record_suggestion(db, SuggestionRecord(
        request_id=request_id, feature=AIFeature.CHART_SUMMARY, patient_id=trend.patient_id,
        encounter_id=encounter_id, target_resource_type=FLOWSHEET_SUMMARY, content=content,
        confidence=(AIConfidence.MEDIUM if enough else AIConfidence.LOW).value,
        rationale="Described by AI from the verified scores cited; research use only. It is not "
                  "part of the chart.",
        unknowns=()))


async def _nothing_yet(db: AsyncSession, repo: AIRepository, model: Any, encounter_id: UUID,
                       trend: Trend) -> UUID:
    record = calls.Recorder(db, repo, model, calls.Call(
        feature=AIFeature.CHART_SUMMARY, name=PROMPT_CODE, messages=[], schema=SUMMARY_SCHEMA,
        max_tokens=MAX_OUTPUT_TOKENS, sources=[], patient_id=trend.patient_id,
        encounter_id=encounter_id))
    request_id = await record(AIRequestStatus.BLOCKED, None,
                              "not-called: fewer than two verified scores to compare")
    return await _keep(db, repo, request_id, encounter_id, trend, _content(trend, [], []))


# -------------------------------------------------------------------------------- the two routes
async def create(db: AsyncSession, repo: AIRepository, model: Any, read: TrendReader,
                 user: CurrentUser, body: FlowsheetSummaryCreate,
                 name_patients: Callable[[list[UUID]], None]) -> Operation:
    """createFlowsheetSummary: the switch (409), the visit's trend as the user may read it (404,
    403 D37), then the summary as a finished operation: the last one again while it still stands
    on the same verified entries. The permission is the route's ``require``."""
    await ensure_enabled(db, repo, AIFeature.CHART_SUMMARY)
    trend = await read(db, user, body.encounter_id)
    name_patients([trend.patient_id])

    async def work() -> UUID:
        last = await repo.latest_own(db, user.id, body.encounter_id, FLOWSHEET_SUMMARY)
        if last is not None and last.content.get("basis") == basis(trend):
            return last.id
        return await summarize(db, repo, model, body.encounter_id, trend)

    return await calls.as_operation(db, KIND, "flowsheet-summary", work)


async def get(db: AsyncSession, repo: AIRepository, check: ChartCheck, user: CurrentUser,
              summary_id: UUID) -> FlowsheetSummary:
    """getFlowsheetSummary: its requester only (404 for anyone else), after the chart check."""
    found = await repo.suggestion(db, summary_id)
    if found is None or found.target_resource_type != FLOWSHEET_SUMMARY \
            or found.patient_id is None or found.encounter_id is None \
            or found.requested_by != user.id:
        raise NotFound()
    await check(db, user, found.patient_id)
    made = await repo.generation(db, found.id)
    if made is None:
        raise NotFound()
    return FlowsheetSummary(
        id=found.id, patient_id=found.patient_id, encounter_id=found.encounter_id,
        statements=[FlowsheetSummaryStatement.model_validate(s)
                    for s in found.content.get("statements", [])],
        insufficient_evidence=bool(found.content.get("insufficientEvidence", True)),
        latest_verified_at=found.content.get("latestVerifiedAt"), generated_by=made[0],
        created_at=made[1])
