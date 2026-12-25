"""Any question, any wording (#635 Plan v2 item 0.1; D125, D128): the evaluation set.

At least 120 questions (60 population, 30 care-gap and schedule, 30 about one patient), each in
two or three wordings with typos and shorthand. Each wording is read the way the bubble and the
search bar read it, without the model (the rules alone, as on a server whose AI is unavailable):

- a **population** wording must give a searchable filter (never zero criteria) whose criteria
  include the expected codes, thresholds, ages and sex, every code from the (fake) code tables;
- a **care-gap or schedule** wording must route to its reader;
- a **one-patient** wording (a chart open) must route to its D127 intent.

The pass rate must be at least 95% with no dead end; the report lists every failure. Synthetic
questions only; no patient data.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import zlib
from typing import Any

import pytest

from app.modules.ai import assistant_routing as routing
from app.modules.ai import clinical_concepts as cc
from app.modules.ai import history_translation as ht
from app.modules.ai import history_understanding as hu

TODAY = dt.date(2026, 12, 18)

# ----------------------------------------------------------------------------- fake code tables
_INGREDIENTS = sorted({n for c in cc.CONCEPTS for n in c.ingredients} | {
    "metformin", "warfarin", "lisinopril", "amlodipine", "levothyroxine", "gabapentin",
    "atorvastatin", "apixaban", "insulin glargine", "furosemide", "omeprazole", "sertraline",
    "albuterol", "prednisone", "losartan", "empagliflozin", "semaglutide", "clopidogrel",
    "hydrochlorothiazide", "metoprolol", "allopurinol", "tamsulosin", "montelukast"})
RXCUI = {name: str(zlib.crc32(name.encode()) % 10**7) for name in _INGREDIENTS}
ICD = {code: f"Condition {code}" for code in set(ht.COMMON_CONDITIONS.values())}
ICD.update({"E11": "Type 2 diabetes mellitus", "E10": "Type 1 diabetes mellitus",
            "I10": "Essential (primary) hypertension", "N18": "Chronic kidney disease",
            "F17": "Nicotine dependence", "E66": "Overweight and obesity",
            "J44": "Other chronic obstructive pulmonary disease",
            "G47": "Sleep disorders", "M81": "Osteoporosis without current pathological fracture",
            "F32": "Depressive episode", "F41": "Other anxiety disorders",
            "K76": "Other diseases of liver", "M10": "Gout",
            "E11.65": "Type 2 diabetes mellitus with hyperglycemia",
            "E10.65": "Type 1 diabetes mellitus with hyperglycemia",
            "R73.01": "Impaired fasting glucose", "R73.02": "Impaired glucose tolerance",
            "R73.03": "Prediabetes"})
ICD.update({code: f"Condition {code}" for code in ("I11", "I12", "I13", "I15", "I16")})
_ICD_NAMES = {"osteoporosis": "M81", "depression": "F32", "anxiety": "F41", "gout": "M10",
              "sleep apnea": "G47", "fatty liver": "K76"}
LOINC = {code for code, _ in ht.COMMON_LABS.values()}


async def lookup(system: str, term: str) -> ht.CodeHit | None:
    """Our code tables, faked: exact codes, the common names, RxNorm ingredients by name or a
    near-miss spelling, and a few ICD-10-CM names (as the code search would find them)."""
    t = ht._norm(term)
    if system == ht.EXACT_ICD:
        return ht.CodeHit(term, ICD[term]) if term in ICD else None
    if system == ht.EXACT_LOINC:
        return ht.CodeHit(term, f"LOINC {term}") if term in LOINC else None
    if system == "rxnorm-ingredient":   # the search ranks the exact name first
        if t in RXCUI:
            return ht.CodeHit(RXCUI[t], t)
        for name, code in RXCUI.items():
            if ht._names_ingredient(t, name):
                return ht.CodeHit(code, name)
        return None
    if system == "icd-10-cm":
        icd = ht.COMMON_CONDITIONS.get(t) or _ICD_NAMES.get(t)
        return ht.CodeHit(icd, ICD.get(icd, f"Condition {icd}")) if icd else None
    if system == "loinc":
        common = ht.COMMON_LABS.get(t)
        return ht.CodeHit(common[0], t, (common[1],)) if common else None
    return None


def read(question: str) -> tuple[ht.Mapped, hu.Understood]:
    """The bubble's and the bar's reading without the model: the rules, then the code tables."""
    async def go() -> tuple[ht.Mapped, hu.Understood]:
        rules = await hu.understand(question, TODAY, lookup)
        found = dict(rules.terms)
        if rules.leftover:
            found["other"] = [" ".join(rules.leftover)]
        return await ht.map_terms(found, lookup), rules
    return asyncio.run(go())


def _codes(items: list[dict[str, Any]]) -> set[str]:
    out = set()
    for item in items:
        out.add(item["code"])
        out.update(a["code"] for a in item.get("anyOf", []))
    return out


def meets(f: dict[str, Any], want: dict[str, Any]) -> list[str]:
    """What the filter misses of the expectation (empty when it meets it)."""
    missing = []
    conds = _codes(f.get("conditions", []))
    for code in want.get("cond", ()):
        if code not in conds:
            missing.append(f"condition {code}")
    meds = _codes(f.get("medications", []))
    for name in want.get("med", ()):
        if RXCUI[name] not in meds:
            missing.append(f"medicine {name}")
    labs = {(x["code"], x.get("comparator"), x.get("value")) for x in f.get("labs", [])}
    lab_codes = {x["code"] for x in f.get("labs", [])}
    for lab in want.get("lab", ()):
        if (lab if len(lab) == 3 else None) not in labs and (len(lab) == 3 or lab[0] not in
                                                              lab_codes):
            missing.append(f"lab {lab}")
    if "age" in want:
        low, high = want["age"]
        if f.get("ageFrom") != low or f.get("ageTo") != high:
            missing.append(f"age {want['age']} (got {f.get('ageFrom')}, {f.get('ageTo')})")
    if "sex" in want and f.get("gender") != want["sex"]:
        missing.append(f"sex {want['sex']}")
    for reason in want.get("reason", ()):
        if reason not in f.get("visitReasons", []):
            missing.append(f"visit reason {reason}")
    return missing


A1C, LDL, EGFR, BMI, SBP = "4548-4", "13457-7", "98979-8", "39156-5", "8480-6"

#: (expected criteria, wordings). 60 population questions.
POPULATION: list[tuple[dict[str, Any], list[str]]] = [
    ({"lab": [(A1C, "ge", "5.7"), (A1C, "lt", "6.5")]},
     ["patient with high risk of diabetes", "patients at risk for diabetes",
      "who has a high diabetes risk"]),
    ({"cond": ["E11"], "lab": [(A1C, "ge", "9")]},
     ["which patients have uncontroled diabeties", "pts with uncontrolled DM2",
      "show me poorly controlled diabetics"]),
    ({"cond": ["E11"]}, ["patients with diabetes", "diabetics", "pts w/ type 2 diabetes"]),
    ({"cond": ["E10"]}, ["type 1 diabetics", "patients with type 1 diabetes", "t1dm pts"]),
    ({"cond": ["I10"]}, ["patients with hypertension", "htn pts", "who has hypertention"]),
    ({"cond": ["I10"]}, ["uncontrolled hypertension", "patients with high BP",
                         "pts with uncontrolled blood pressure"]),
    ({"lab": [(LDL, "ge", "160")]}, ["patients with high LDL", "elevated ldl pts",
                                     "who has a high bad cholesterol"]),
    ({"cond": ["N18"]}, ["patients with CKD", "chronic kidney disease patients",
                         "who has kidney diseese"]),
    ({"lab": [(EGFR, "lt", "60")]}, ["latest eGFR under 60", "patients with egfr < 60",
                                     "pts with low egfr"]),
    ({"lab": [(BMI, "ge", "30")]}, ["obese patients", "who is obese", "patients with obesity"]),
    ({"cond": ["F17"]}, ["smokers", "which patients smoke", "current smokrs"]),
    ({"med": ["atorvastatin", "rosuvastatin"]}, ["patients on statins", "pts taking a statin",
                                                 "who is on statns"]),
    ({"med": ["warfarin", "apixaban"]}, ["patients on blood thinners", "pts on anticoagulants",
                                         "who takes blood thiners"]),
    ({"med": ["insulin glargine"]}, ["patients on insulin", "insulin users", "pts using insuln"]),
    ({"med": ["metformin"]}, ["patients on metformin", "pts taking metfromin",
                              "who is on metformin"]),
    ({"med": ["lisinopril", "enalapril"]}, ["patients on ACE inhibitors", "pts on an ace-i",
                                            "who takes ace inhibiters"]),
    ({"med": ["losartan", "valsartan"]}, ["patients on ARBs", "pts taking an arb",
                                          "angiotensin receptor blocker users"]),
    ({"med": ["metoprolol", "atenolol"]}, ["patients on beta blockers", "pts on beta-blockers",
                                           "who takes a beta blocer"]),
    ({"med": ["empagliflozin", "dapagliflozin"]}, ["patients on SGLT2 inhibitors",
                                                   "pts on an sglt2", "sglt-2 users"]),
    ({"med": ["semaglutide", "liraglutide"]}, ["patients on GLP-1 agonists", "pts on a glp1",
                                               "who takes glp-1"]),
    ({"med": ["furosemide", "hydrochlorothiazide"]}, ["patients on diuretics",
                                                      "pts on water pills", "diuretic users"]),
    ({"med": ["omeprazole", "pantoprazole"]}, ["patients on PPIs", "pts taking a ppi",
                                               "proton pump inhibitor users"]),
    ({"med": ["ibuprofen", "naproxen"]}, ["patients on NSAIDs", "pts taking nsaids",
                                          "who takes anti-inflammatories"]),
    ({"med": ["oxycodone", "tramadol"]}, ["patients on opioids", "pts on narcotics",
                                          "who takes opiods"]),
    ({"med": ["sertraline", "fluoxetine"]}, ["patients on SSRIs", "pts on antidepressants",
                                             "who takes an ssri"]),
    ({"med": ["prednisone"]}, ["patients on steroids", "pts on oral steroids",
                               "who takes prednisone"]),
    ({"med": ["albuterol"]}, ["patients on inhalers", "pts using an inhaler",
                              "who uses albuterol"]),
    ({"cond": ["E11"], "lab": [(A1C, "gt", "9")]},
     ["diabetics with an A1c over 9", "pts with dm2 and a1c > 9",
      "diabetes patients with hba1c above 9"]),
    ({"lab": [(A1C, "ge", "8")]}, ["a1c 8 or higher", "patients with hba1c >= 8",
                                   "pts with an a1c of at least 8"]),
    ({"lab": [(A1C, "lt", "7")]}, ["patients with a1c below 7", "hba1c under 7",
                                   "pts with a1c < 7"]),
    ({"lab": [(LDL, "gt", "190")]}, ["ldl over 190", "patients with ldl above 190",
                                     "pts with ldl > 190"]),
    ({"lab": [(EGFR, "lt", "30")]}, ["egfr below 30", "patients with gfr under 30",
                                     "pts with egfr < 30"]),
    ({"cond": ["I10"], "age": (66, None)}, ["hypertensives over 65", "pts w/ htn over 65",
                                             "patients over 65 with hypertension"]),
    ({"cond": ["E11"], "age": (65, None)}, ["elderly diabetics", "diabetic seniors",
                                            "diabetics 65 and older"]),
    ({"med": ["warfarin"], "sex": "female"}, ["women on blood thinners",
                                              "female pts on anticoagulants",
                                              "ladies taking warfarin"]),
    ({"cond": ["E11"], "sex": "male"}, ["men with diabetes", "male diabetics",
                                        "diabetic men"]),
    ({"cond": ["I48"]}, ["patients with atrial fibrillation", "afib pts", "a-fib patients"]),
    ({"cond": ["I48"], "med": ["warfarin"]}, ["afib patients on warfarin",
                                              "pts with a fib taking warfarin",
                                              "atrial fibrilation on warfarin"]),
    ({"cond": ["I50"]}, ["patients with heart failure", "chf pts",
                         "congestive heart failure patients"]),
    ({"cond": ["J44"]}, ["patients with COPD", "copd pts",
                         "chronic obstructive pulmonary disease"]),
    ({"cond": ["J45"]}, ["asthmatics", "patients with asthma", "pts with athsma"]),
    ({"cond": ["E78"]}, ["patients with high cholesterol", "hyperlipidemia pts",
                         "who has dyslipidemia"]),
    ({"cond": ["E03"]}, ["patients with hypothyroidism", "hypothyroid pts",
                         "underactive thyroid patients"]),
    ({"cond": ["I25"]}, ["patients with coronary artery disease", "cad pts",
                         "ischemic heart disease patients"]),
    ({"cond": ["G43"]}, ["patients with migraines", "migraine pts", "who gets migranes"]),
    ({"cond": ["K21"]}, ["patients with GERD", "acid reflux pts", "who has reflux"]),
    ({"cond": ["R73.03"]}, ["prediabetic patients", "pts with prediabetes",
                            "pre-diabetes patients"]),
    ({"cond": ["E11", "N18"]}, ["diabetics with ckd", "pts with dm2 and kidney disease",
                                "diabetes and chronic kidney disease"]),
    ({"cond": ["E11", "I10"]}, ["diabetics with hypertension", "pts with dm and htn",
                                "patients with diabetes and high blood pressure"]),
    ({"cond": ["E11"], "med": ["metformin"]}, ["diabetics on metformin",
                                               "dm2 pts taking metformin",
                                               "patients with diabetes on metfromin"]),
    ({"cond": ["E11"], "med": ["atorvastatin"]}, ["diabetics on statins",
                                                  "diabetic pts on a statin",
                                                  "patients with diabetes taking statins"]),
    ({"cond": ["N18"], "med": ["ibuprofen"]}, ["ckd patients on nsaids",
                                               "kidney disease pts taking nsaids",
                                               "patients with ckd on anti-inflammatories"]),
    ({"cond": ["F17", "J44"]},
     ["smokers with copd", "copd pts who smoke", "smoking patients with copd"]),
    ({"lab": [(BMI, "ge", "30")], "cond": ["E11"]}, ["obese diabetics",
                                                     "diabetic patients who are obese",
                                                     "obese pts with dm2"]),
    ({"reason": ["chest pain"]}, ["patients seen for chest pain",
                                  "pts who came in for chest pain",
                                  "visits for chest pain"]),
    ({"reason": ["headache"]}, ["patients seen for headache in the last 6 months",
                                "pts with visits for headache this year",
                                "who came in with headache"]),
    ({"cond": ["E11"], "lab": [(A1C,)]}, ["diabetics who had an a1c last year",
                                          "dm2 pts with an hba1c in 2025",
                                          "diabetes patients with a1c results last year"]),
    ({"cond": ["I10"], "age": (40, 60)}, ["hypertensives aged 40 to 60",
                                          "htn pts between 40 and 60",
                                          "patients 40-60 years old with hypertension"]),
    ({"cond": ["J45"], "age": (None, 17)}, ["children with asthma", "pediatric asthmatics",
                                             "kids with asthma"]),
    ({"lab": [(BMI, "ge", "25")]}, ["overweight patients", "who is overweight",
                                    "pts that are overweight"]),
    ({"cond": ["I10"], "med": ["amlodipine"]}, ["hypertensives on amlodipine",
                                                "htn pts taking amlodpine",
                                                "patients with high bp on amlodipine"]),
]

#: (intent, wordings), dashboard mode. 30 care-gap and schedule questions.
DASHBOARD: list[tuple[str, list[str]]] = [
    (routing.CARE_GAPS_TODAY, ["who has overdue care gaps today", "care gaps for today's pts",
                               "which of my patients are overdue for screening"]),
    (routing.CARE_GAPS_TODAY, ["who is due for a mammogram", "pts due for mammograms",
                               "mamogram due"]),
    (routing.CARE_GAPS_TODAY, ["who needs a colonoscopy", "colonoscopy overdue",
                               "patients overdue for colonoscopies"]),
    (routing.CARE_GAPS_TODAY, ["who is due for vaccines", "vaccinations due today",
                               "which pts need shots"]),
    (routing.CARE_GAPS_TODAY, ["flu shots due", "who needs a flu vaccine", "flu vacine due"]),
    (routing.CARE_GAPS_TODAY, ["diabetic eye exams overdue", "who needs a retinal exam",
                               "eye exam due"]),
    (routing.CARE_GAPS_TODAY, ["foot exams due", "who needs a diabetic foot exam",
                               "foot exam overdue"]),
    (routing.CARE_GAPS_TODAY, ["preventive care due today", "prevention gaps",
                               "gaps in care"]),
    (routing.CARE_GAPS_TODAY, ["what screenings are missing", "missing screenings today",
                               "screening due"]),
    (routing.CARE_GAPS_TODAY, ["who is behind on care", "patients not up to date",
                               "lapsed preventive care"]),
    ("summarize-my-day", ["summarize my day", "summarise my day", "how does my day look"]),
    ("summarize-my-day", ["what's on my schedule", "my schedule today", "show my schedul"]),
    ("summarize-my-day", ["who am I seeing today", "today's patients",
                          "patients today"]),
    ("summarize-my-day", ["who is next", "next patient", "who's next"]),
    ("summarize-my-day", ["who is waiting", "waiting room", "who's waiting now"]),
    ("summarize-my-day", ["my agenda", "clinic today", "today's clinic"]),
    ("summarize-my-day", ["who has arrived", "checked in patients", "who's checked in"]),
    ("pending-for-me", ["what's pending for me", "pending items", "whats pending"]),
    ("pending-for-me", ["unsigned notes", "notes to sign", "what do I need to sign"]),
    ("pending-for-me", ["results to acknowledge", "results to review", "unread results"]),
    ("pending-for-me", ["refill requests", "any refill requests", "refil requests"]),
    ("pending-for-me", ["my inbox", "messages for me", "unread messages"]),
    ("pending-for-me", ["my to do list", "my tasks", "todo list"]),
    ("pending-for-me", ["what's left", "what is outstanding", "waiting on me"]),
    ("consultations", ["upcoming consultations", "upcoming appointments", "upcoming visits"]),
    ("consultations", ["who am I seeing tomorrow", "tomorrow's appointments",
                       "appointments tomorrow"]),
    ("consultations", ["this week's consultations", "my visits this week",
                       "consultations this week"]),
    ("consultations", ["past consultations", "previous visits", "recent visits"]),
    ("consultations", ["who did I see yesterday", "yesterday's patients",
                       "visits yesterday"]),
    ("consultations", ["next week's schedule", "appointments next week",
                       "consultations next week"]),
]

#: (intent, wordings), a chart open. 30 questions about one patient.
PATIENT: list[tuple[str, list[str]]] = [
    ("history-summary", ["summarize this patient", "give me a summary", "summarise the chart"]),
    ("history-summary", ["what's his history", "past medical history", "medical histroy"]),
    ("history-summary", ["tell me about this patient", "catch me up", "brief me"]),
    ("history-summary", ["what are his problems", "active diagnoses", "what conditions"]),
    ("history-summary", ["overview please", "background", "what's going on with her"]),
    ("lab-trend", ["how is his a1c trending", "a1c trend", "hba1c over time"]),
    ("lab-trend", ["show the ldl trend", "ldl over time", "cholesterol trend"]),
    ("lab-trend", ["kidney function trend", "egfr trend", "creatinine over time"]),
    ("lab-trend", ["graph her glucose", "plot sugars", "blood sugar trend"]),
    ("lab-trend", ["latest labs", "recent results", "lab results"]),
    ("lab-trend", ["bp readings", "blood pressure trend", "how is his bp"]),
    ("medication-concerns", ["any medication concerns", "med concerns", "medicaton concerns"]),
    ("medication-concerns", ["drug interactions", "any interactions", "interaction check"]),
    ("medication-concerns", ["is metformin safe with his egfr", "metformin and kidney",
                             "should I stop metformin"]),
    ("medication-concerns", ["dose check", "dosing", "doses ok?"]),
    ("medication-concerns", ["side effects", "any side effects of his meds",
                             "polypharmacy"]),
    ("medication-concerns", ["allergies", "drug allergies", "is he allergic"]),
    ("care-gaps", ["care gaps", "what is he overdue for", "carre gaps"]),
    ("care-gaps", ["due for screening", "screenings due", "missing screenings"]),
    ("care-gaps", ["vaccines due", "immunizations due", "any shots due"]),
    ("care-gaps", ["eye exam due", "foot exam overdue", "retinal exam"]),
    ("investigations", ["what tests should I order", "which tests", "tests to order"]),
    ("investigations", ["suggest investigations", "workup", "work up"]),
    ("investigations", ["order labs", "labs to order", "what labs"]),
    ("investigations", ["referral suggestions", "should I refer", "refer to nephrology"]),
    ("follow-up-plan", ["follow up plan", "follow-up", "followup plan"]),
    ("follow-up-plan", ["when should he come back", "next visit", "return visit"]),
    ("follow-up-plan", ["recall", "book her again", "when should she follow up"]),
    ("free-text", ["is he married", "who is his emergency contact", "insurance?"]),
    ("free-text", ["anything else I should know", "what else", "any red flags"]),
]


def evaluate() -> tuple[int, int, int, list[str]]:
    """(wordings, passed, dead ends, failure lines)."""
    total = passed = dead = 0
    failures: list[str] = []
    for want, wordings in POPULATION:
        for q in wordings:
            total += 1
            mapped, _ = read(q)
            f = mapped.filter
            if not any(f.get(k) for k in ("conditions", "medications", "labs", "visitReasons")):
                dead += 1
                failures.append(f"DEAD END  {q!r}: unmapped {mapped.unmapped}")
                continue
            routed = routing.route(q, patient_open=False)
            if routed not in (None, "history-search"):
                failures.append(f"ROUTE     {q!r}: went to {routed}")
                continue
            missing = meets(f, want)
            if missing:
                failures.append(f"MISSING   {q!r}: {', '.join(missing)}")
                continue
            passed += 1
    for intent, wordings in DASHBOARD:
        for q in wordings:
            total += 1
            got = routing.route(q, patient_open=False)
            if got == intent:
                passed += 1
            else:
                if got is None:
                    dead += 1
                failures.append(f"ROUTE     {q!r}: {got} (wanted {intent})")
    for intent, wordings in PATIENT:
        for q in wordings:
            total += 1
            got = routing.route(q, patient_open=True)
            if got == intent:
                passed += 1
            else:
                failures.append(f"ROUTE     {q!r}: {got} (wanted {intent}, chart open)")
    return total, passed, dead, failures


def test_the_evaluation_set_has_the_planned_size() -> None:
    assert len(POPULATION) >= 60 and len(DASHBOARD) >= 30 and len(PATIENT) >= 30
    for _, wordings in POPULATION + DASHBOARD + PATIENT:
        assert 2 <= len(wordings) <= 3


def test_the_two_named_questions_work() -> None:
    mapped, _ = read("which patients have uncontroled diabeties")
    assert _codes(mapped.filter["conditions"]) == {"E11"}
    assert mapped.filter["labs"] == [{"code": A1C, "display": f"LOINC {A1C}", "comparator": "ge",
                                      "value": "9", "unit": "%", "latestOnly": True}]
    assert mapped.concepts == ["uncontrolled-diabetes"]
    # Or coded as uncontrolled (Vimal's "or E11.65/E10.65"): an "or" alternative.
    assert [[c["code"] for c in a["conditions"]] for a in mapped.filter["anyOf"]] == [
        ["E11.65"], ["E10.65"]]
    assert routing.route("who has overdue care gaps today", patient_open=False) \
        == routing.CARE_GAPS_TODAY


def test_uncontrolled_hypertension_is_either_reading() -> None:
    """Hypertension with the latest systolic of 140 or more, or with the latest diastolic of 90
    or more (#787): the diastolic is the filter's alternative, with the same diagnosis."""
    mapped, _ = read("which patients have uncontrolled hypertension")
    (group,) = mapped.filter["conditions"]   # one chip: hypertension, I10 to I16
    assert group["display"] == "Hypertension (I10-I16)"
    assert [c["code"] for c in group["anyOf"]] == ["I10", "I11", "I12", "I13", "I15", "I16"]
    assert [(lab["code"], lab["comparator"], lab["value"], lab["unit"], lab["latestOnly"])
            for lab in mapped.filter["labs"]] == [("8480-6", "ge", "140", "mm[Hg]", True)]
    (alt,) = mapped.filter["anyOf"]
    assert alt["conditions"] == [group]
    assert [(lab["code"], lab["comparator"], lab["value"], lab["latestOnly"])
            for lab in alt["labs"]] == [("8462-4", "ge", "90", True)]
    assert not [u for u in mapped.unmapped if "hypertension" in u["term"]]


def test_high_risk_of_diabetes_becomes_criteria_and_never_another_high_risk_code() -> None:
    mapped, _ = read("patient with high risk of diabetes")
    assert mapped.concepts == ["diabetes-risk"]
    assert "conditions" not in mapped.filter
    assert [[c["code"] for c in a["conditions"]] for a in mapped.filter["anyOf"]] == [
        ["R73.03"], ["R73.01"], ["R73.02"]]
    assert any("family history" in u["term"] for u in mapped.unmapped)


def test_pass_rate_is_at_least_95_percent_with_no_dead_end() -> None:
    total, passed, dead, failures = evaluate()
    report = "\n".join(failures)
    assert dead == 0, report
    assert passed / total >= 0.95, f"{passed}/{total}\n{report}"


@pytest.mark.parametrize(("term", "code", "display", "taken"), [
    ("high risk of heart disease", "Z72.51", "High risk heterosexual behavior", False),
    ("high risk diabetes", "O09.90", "Supervision of high risk pregnancy", False),
    ("drinking", "F10.20", "Alcohol dependence, uncomplicated", False),
    ("heart attack", "I21.9", "Acute myocardial infarction, unspecified", True),
    ("sugar diabetes", "E11.9", "Type 2 diabetes mellitus without complications", True),
])
def test_a_best_guess_is_never_sensitive_or_generic_only(term: str, code: str, display: str,
                                                        taken: bool) -> None:
    assert ht._best_guess_ok(term, code, display) is taken


def test_generic_words_alone_name_no_condition() -> None:
    assert ht._generic_only("high risk") and ht._generic_only("at risk of")
    assert not ht._generic_only("high cholesterol")
