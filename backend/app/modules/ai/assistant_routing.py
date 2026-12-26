"""Which reader answers a bubble question, by fixed rules first (#635 Plan v2 item 0.1; D128).

The words of a question decide where it goes, before any model call:

- **care-gap words** ("overdue", "care gaps", "due for a screening") go to the care-gap rules
  (D127): in dashboard mode as ``care-gaps-today``, today's patients with their open gaps; with
  a chart open as ``care-gaps``;
- **schedule words** go to the schedule readers (``summarize-my-day``, ``pending-for-me``,
  ``consultations``);
- **population questions** ("which patients ...", or anything the history reader understands as
  criteria) go to ``history-search``;
- with a chart open, the D127 intents by their words, else ``free-text`` (the chart question).

Typos and shorthand are read the same way as in history search (history_understanding.tokens).
Only a question none of these rules places goes to the model's classifier; if the model can't
answer, the dashboard falls back to ``history-search``, whose answer always says what it
understood and offers questions that work. The question is never logged.
"""

from __future__ import annotations

import datetime as dt
import re

from . import history_understanding as hu

CARE_GAPS_TODAY = "care-gaps-today"

_CARE_GAP = re.compile(
    r"\b(?:care gaps?|gaps? in care|gaps|overdue|over due|past due|due for|due|screenings?|"
    r"preventive|prevention|vaccines?|vaccinations?|immuni[sz]ations?|shots?|missing|lapsed|"
    r"behind on|not up to date|out of date|mammograms?|colonoscop(?:y|ies)|pap|"
    r"eye exams?|foot exams?|retinal|flu|pneumococcal|recalls?)\b")
_SCHEDULE_DAY = re.compile(
    r"\b(?:summari[sz]e my day|my day|today'?s? (?:schedule|patients|clinic|list|appointments|"
    r"visits)|schedule|agenda|who am i seeing|who (?:is|'s) next|next patient|seeing today|"
    r"clinic today|appointments today|patients today|booked today|on my list|my list|"
    r"waiting room|who is waiting|waiting now|checked in|arrived|who next|"
    r"how (?:does|is) my day)\b")
_PENDING = re.compile(
    r"\b(?:pending|unsigned|to sign|sign off|inbox|to do|todo|to-do|tasks?|"
    r"what (?:is )?left|outstanding|waiting (?:on|for) me|need(?:s)? my|refill requests?|"
    r"results? to (?:acknowledge|review)|unread|messages?|follow ups? to)\b")
_CONSULTATIONS = re.compile(
    r"\b(?:upcoming|tomorrow|this week|next week|last week|yesterday|past (?:consultations|"
    r"visits|appointments)|previous (?:consultations|visits)|consultations?|"
    r"recent visits|earlier today|later today|this afternoon|this morning)\b")
_POPULATION = re.compile(
    r"\b(?:which patients|what patients|who (?:has|have|is|are|had)|how many|list (?:all |the )?"
    r"patients|find (?:all |the |me )?patients|show (?:me )?(?:all |the )?patients|patients "
    r"(?:with|on|who|having|taking|over|under|aged|that)|anyone (?:with|on)|everyone (?:with|on)|"
    r"search (?:for )?patients|cohort|population|registry)\b")

#: Patient mode: the D127 intents, by their words (first match wins, in this order).
_PATIENT_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("follow-up-plan", re.compile(
        r"\b(?:follow ups?|follow-ups?|followup|come back|return visit|next visit|revisit|"
        r"recall|see (?:him|her|them) again|when should (?:he|she|they)|book (?:him|her|them))\b")),
    ("investigations", re.compile(
        r"\b(?:investigations?|work ?up|tests? to order|what (?:should|to) (?:i )?order|order "
        r"(?:labs?|tests?|imaging)|which tests|what tests|labs? to order|imaging to order|"
        r"what (?:labs|imaging)|next tests?|diagnostics?|referrals?|refer)\b")),
    ("care-gaps", _CARE_GAP),
    ("medication-concerns", re.compile(
        r"\b(?:medications?|meds?|drugs?|prescriptions?|interactions?|doses?|dosing|side "
        r"effects?|contraindicat\w*|safe to|stop (?:his|her|the)|metformin|statins?|"
        r"anticoagula\w*|blood thinners?|insulin|polypharmacy|allerg\w*)\b")),
    ("lab-trend", re.compile(
        r"\b(?:trends?|trending|over time|graph|plot|labs?|results?|a1c|hba1c|ldl|egfr|"
        r"creatinine|cholesterol|glucose|sugars?|potassium|sodium|hemoglobin|tsh|kidney "
        r"function|levels?|values?|readings?|blood pressure|bp)\b")),
    ("history-summary", re.compile(
        r"\b(?:summary|summari[sz]e|history|background|overview|tell me about|what'?s going on|"
        r"brief me|catch me up|story|problems?|diagnoses|conditions|who is (?:he|she|this)|"
        r"what is going on)\b")),
)


def _said(question: str) -> str:
    return " ".join(hu.tokens(question))


def route(question: str, *, patient_open: bool) -> str | None:
    """The intent the words decide, or None for the model's classifier (dashboard only: with a
    chart open the answer is always one of the D127 intents or ``free-text``)."""
    said = _said(question)
    if patient_open:
        for intent, pattern in _PATIENT_RULES:
            if pattern.search(said):
                return intent
        return "free-text"
    if _CARE_GAP.search(said):
        return CARE_GAPS_TODAY
    if _PENDING.search(said):
        return "pending-for-me"
    if _CONSULTATIONS.search(said):
        return "consultations"
    if _SCHEDULE_DAY.search(said):
        return "summarize-my-day"
    if _POPULATION.search(said):
        return "history-search"
    return None


async def looks_like_population(question: str, today: dt.date) -> bool:
    """True when the history reader finds criteria in the question (no code lookup)."""
    understood = await hu.understand(question, today)
    return understood.has_criteria or bool(understood.terms.get("ageFrom")
                                           or understood.terms.get("ageTo"))
