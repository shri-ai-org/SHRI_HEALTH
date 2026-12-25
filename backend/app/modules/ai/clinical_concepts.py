"""Clinical concepts for search by history (#635 Plan v2 item 0.1; D125, D128).

The reviewed, versioned table that turns a clinician's everyday words ("uncontrolled diabetes",
"smokers", "on blood thinners") into the history filter's criteria. It lives here, in code with
its tests, never in a prompt: the model never decides what a concept means.

**Every assumption is a criterion the clinician sees.** A concept becomes ordinary criteria
(diagnoses, lab results with a threshold, medicines), each one an editable chip on the screen.
A part of a concept the database search can't apply yet is listed in ``not_applied`` and said
plainly in the answer ("blood-pressure readings can't be searched yet"), never dropped silently.

**Codes still come from our code tables.** Conditions and labs name their ICD-10-CM category or
LOINC code, which the translation checks in our tables before using; a medicine class names its
ingredients, each resolved to its RxNorm RXCUI through our tables (history_translation.lookup).

**Changing an entry** is a reviewed PR that bumps ``CONCEPTS_VERSION`` and updates
tests/test_clinical_concepts.py. The thresholds (HbA1c 9%, LDL 160 mg/dL, eGFR 60, BMI 30) are
Vimal's (Plan v2, 18 Dec 2026), for the clinical advisors to confirm with the D127 rules (Q38).
"""

from __future__ import annotations

from dataclasses import dataclass

CONCEPTS_VERSION = "2026-12-23.1"


@dataclass(frozen=True)
class LabRule:
    """A lab criterion: the latest result (``latest_only``) compared with a threshold."""
    loinc: str
    comparator: str        # gt, ge, lt, le
    value: str             # an exact decimal string
    unit: str              # UCUM
    latest_only: bool = True


@dataclass(frozen=True)
class Concept:
    key: str
    label: str                                  # how the answer names it
    phrases: tuple[str, ...]                    # lower case; matched after spelling fixes
    conditions: tuple[str, ...] = ()            # ICD-10-CM categories (every code under each)
    labs: tuple[LabRule, ...] = ()
    ingredients: tuple[str, ...] = ()           # a medicine class: RxNorm ingredient names
    not_applied: tuple[str, ...] = ()           # parts the search can't apply yet, said plainly
    #: Or any of these diagnoses (each an ICD-10-CM code, descendants included): a patient
    #: matches the criteria above, or one of these (the filter's ``anyOf``).
    or_conditions: tuple[str, ...] = ()
    #: Or the concept's diagnoses with one of these instead of its own labs (the filter's
    #: ``anyOf``): systolic 140 or more, or diastolic 90 or more (#694).
    or_labs: tuple[LabRule, ...] = ()
    #: One diagnosis item matching any of these ICD-10-CM codes (the condition's ``anyOf``).
    any_conditions: tuple[str, ...] = ()
    #: The name of that item on its chip.
    group: str = ""


A1C, LDL, EGFR, BMI = "4548-4", "13457-7", "98979-8", "39156-5"
SYSTOLIC, DIASTOLIC = "8480-6", "8462-4"
EGFR_UNIT = "mL/min/{1.73_m2}"

CONCEPTS: tuple[Concept, ...] = (
    # "High risk of diabetes" (Vimal, 23 Dec): the latest A1c in the prediabetes range (5.7 to
    # 6.4 %), or a prediabetes / impaired glucose diagnosis. BMI and family history are said
    # plainly as not applied: an "or" here holds diagnoses only.
    Concept(
        "diabetes-risk", "high risk of diabetes",
        ("high risk of diabetes", "high risk for diabetes", "high risk diabetes",
         "high risk of developing diabetes", "at risk of diabetes", "at risk for diabetes",
         "risk of diabetes", "risk for diabetes", "diabetes risk", "high diabetes risk",
         "at high risk of diabetes", "high risk of type 2 diabetes",
         "high risk for type 2 diabetes", "high risk of prediabetes", "at risk of prediabetes",
         "prediabetes risk"),
        labs=(LabRule(A1C, "ge", "5.7", "%"), LabRule(A1C, "lt", "6.5", "%")),
        or_conditions=("R73.03", "R73.01", "R73.02"),
        not_applied=("BMI of 30 or more", "family history of diabetes")),
    # --- Conditions with a measured threshold (the filter's criteria all apply together).
    Concept(
        "uncontrolled-diabetes", "uncontrolled diabetes",
        ("uncontrolled diabetes", "uncontrolled type 2 diabetes", "uncontrolled diabetics",
         "uncontrolled dm", "uncontrolled dm2", "uncontrolled t2dm", "uncontrolled sugar",
         "uncontrolled sugars", "uncontrolled blood sugar", "poorly controlled diabetes",
         "poorly controlled diabetics", "poorly controlled dm", "poorly controlled dm2",
         "badly controlled diabetes", "diabetes not controlled", "diabetes poorly controlled",
         "diabetes uncontrolled", "diabetes out of control", "diabetics out of control",
         "diabetics not controlled", "not controlled diabetes", "diabetes not under control",
         "diabetes not well controlled", "diabetics not well controlled",
         "not well controlled diabetes", "diabetes poorly managed", "uncontrolled type 2 dm",
         "dm2 uncontrolled", "dm uncontrolled", "out of control diabetes",
         "diabetes with high a1c", "diabetics with high a1c", "diabetes high a1c",
         "diabetics high a1c"),
        conditions=("E11",), labs=(LabRule(A1C, "ge", "9", "%"),),
        or_conditions=("E11.65", "E10.65")),
    Concept(
        "uncontrolled-type-1-diabetes", "uncontrolled type 1 diabetes",
        ("uncontrolled type 1 diabetes", "uncontrolled t1dm", "uncontrolled dm1",
         "poorly controlled type 1 diabetes", "type 1 diabetes uncontrolled",
         "type 1 diabetes not controlled"),
        conditions=("E10",), labs=(LabRule(A1C, "ge", "9", "%"),), or_conditions=("E10.65",)),
    Concept(
        "high-a1c", "a high HbA1c",
        ("high a1c", "elevated a1c", "raised a1c", "a1c high", "a1c elevated", "high hba1c",
         "elevated hba1c", "hba1c high", "high hemoglobin a1c", "high sugars", "high sugar",
         "high blood sugar", "high glucose control"),
        labs=(LabRule(A1C, "ge", "9", "%"),)),
    Concept(
        "uncontrolled-hypertension", "uncontrolled hypertension",
        ("uncontrolled hypertension", "uncontrolled htn", "uncontrolled blood pressure",
         "uncontrolled bp", "poorly controlled hypertension", "poorly controlled htn",
         "poorly controlled blood pressure", "poorly controlled bp",
         "hypertension not controlled", "hypertension uncontrolled", "htn uncontrolled",
         "htn not controlled", "bp not controlled", "bp uncontrolled", "bp out of control",
         "blood pressure not controlled", "blood pressure out of control",
         "blood pressure uncontrolled", "high bp", "high blood pressure", "elevated bp",
         "elevated blood pressure", "high bp readings", "high blood pressure readings",
         "raised blood pressure", "raised bp", "bp high", "blood pressure high"),
        # Hypertension is I10 to I16 (I14 isn't a code), with either reading: the latest
        # systolic of 140 or more, or the latest diastolic of 90 or more (Vimal, 23 Dec).
        any_conditions=("I10", "I11", "I12", "I13", "I15", "I16"),
        group="Hypertension (I10-I16)", labs=(LabRule(SYSTOLIC, "ge", "140", "mm[Hg]"),),
        or_labs=(LabRule(DIASTOLIC, "ge", "90", "mm[Hg]"),)),
    Concept(
        "high-ldl", "a high LDL",
        ("high ldl", "elevated ldl", "raised ldl", "ldl high", "ldl elevated", "high ldl-c",
         "high ldl cholesterol", "elevated ldl cholesterol", "high bad cholesterol",
         "bad cholesterol high"),
        labs=(LabRule(LDL, "ge", "160", "mg/dL"),)),
    Concept(
        "ckd", "chronic kidney disease",
        ("ckd", "chronic kidney disease", "kidney disease", "chronic renal disease",
         "chronic renal failure", "ckd patients"),
        conditions=("N18",),
        not_applied=("an eGFR under 60 without the diagnosis (ask for \"latest eGFR under 60\" "
                     "for that list)",)),
    Concept(
        "low-egfr", "a low eGFR",
        ("low egfr", "reduced egfr", "decreased egfr", "egfr low", "poor kidney function",
         "reduced kidney function", "impaired kidney function", "decreased kidney function",
         "low kidney function", "renal impairment", "kidney impairment",
         "impaired renal function", "reduced renal function"),
        labs=(LabRule(EGFR, "lt", "60", EGFR_UNIT),)),
    Concept(
        "obese", "obesity",
        ("obese", "obesity", "obese patients", "morbidly obese", "morbid obesity"),
        labs=(LabRule(BMI, "ge", "30", "kg/m2"),)),
    Concept(
        "overweight", "overweight",
        ("overweight",),
        labs=(LabRule(BMI, "ge", "25", "kg/m2"),)),
    Concept(
        "smokers", "smokers",
        ("smokers", "smoker", "smoking", "smoke", "current smokers", "current smoker",
         "tobacco users", "tobacco user", "tobacco use", "cigarette smokers", "who smoke",
         "nicotine dependence", "nicotine users"),
        conditions=("F17",),
        not_applied=("the recorded smoking status (searched by the nicotine dependence "
                     "diagnosis instead)",)),
    # --- Medicine classes: any of the ingredients matches (at most 12).
    Concept("statins", "statins",
            ("statin", "statins", "cholesterol medication", "cholesterol medications",
             "cholesterol medicine", "cholesterol meds", "lipid lowering"),
            ingredients=("atorvastatin", "rosuvastatin", "simvastatin", "pravastatin",
                         "lovastatin", "fluvastatin", "pitavastatin")),
    Concept("blood-thinners", "blood thinners",
            ("blood thinner", "blood thinners", "anticoagulant", "anticoagulants",
             "anticoagulation", "anti coagulants", "thinners", "doac", "doacs", "noac",
             "noacs"),
            ingredients=("warfarin", "apixaban", "rivaroxaban", "dabigatran", "edoxaban",
                         "enoxaparin", "heparin")),
    Concept("antiplatelets", "antiplatelet medicines",
            ("antiplatelet", "antiplatelets", "antiplatelet agents", "platelet inhibitors"),
            ingredients=("aspirin", "clopidogrel", "prasugrel", "ticagrelor")),
    Concept("insulin", "insulin",
            ("insulin", "insulins", "on insulin", "insulin users", "insulin dependent"),
            ingredients=("insulin glargine", "insulin lispro", "insulin aspart",
                         "insulin detemir", "insulin degludec", "insulin, regular, human",
                         "insulin isophane, human")),
    Concept("ace-inhibitors", "ACE inhibitors",
            ("ace inhibitor", "ace inhibitors", "acei", "ace-i"),
            ingredients=("lisinopril", "enalapril", "ramipril", "benazepril", "captopril",
                         "quinapril", "fosinopril")),
    Concept("arbs", "ARBs",
            ("arb", "arbs", "angiotensin receptor blocker", "angiotensin receptor blockers"),
            ingredients=("losartan", "valsartan", "irbesartan", "olmesartan", "candesartan",
                         "telmisartan")),
    Concept("beta-blockers", "beta blockers",
            ("beta blocker", "beta blockers", "beta-blocker", "beta-blockers"),
            ingredients=("metoprolol", "atenolol", "carvedilol", "propranolol", "bisoprolol",
                         "nebivolol", "labetalol")),
    Concept("sglt2-inhibitors", "SGLT2 inhibitors",
            ("sglt2", "sglt2 inhibitor", "sglt2 inhibitors", "sglt-2", "sglt-2 inhibitors"),
            ingredients=("empagliflozin", "dapagliflozin", "canagliflozin", "ertugliflozin")),
    Concept("glp1-agonists", "GLP-1 medicines",
            ("glp-1", "glp1", "glp-1 agonist", "glp-1 agonists", "glp1 agonists",
             "glp-1 ra", "glp 1"),
            ingredients=("semaglutide", "liraglutide", "dulaglutide", "exenatide",
                         "tirzepatide")),
    Concept("diuretics", "diuretics",
            ("diuretic", "diuretics", "water pill", "water pills"),
            ingredients=("hydrochlorothiazide", "chlorthalidone", "furosemide", "torsemide",
                         "bumetanide", "spironolactone")),
    Concept("ppis", "PPIs",
            ("ppi", "ppis", "proton pump inhibitor", "proton pump inhibitors"),
            ingredients=("omeprazole", "pantoprazole", "esomeprazole", "lansoprazole",
                         "rabeprazole")),
    Concept("nsaids", "NSAIDs",
            ("nsaid", "nsaids", "anti-inflammatories", "anti inflammatories"),
            ingredients=("ibuprofen", "naproxen", "meloxicam", "diclofenac", "celecoxib")),
    Concept("opioids", "opioids",
            ("opioid", "opioids", "narcotics", "opiates", "pain killers", "painkillers"),
            ingredients=("oxycodone", "hydrocodone", "morphine", "tramadol", "fentanyl",
                         "hydromorphone", "codeine")),
    Concept("ssris", "SSRIs",
            ("ssri", "ssris", "antidepressant", "antidepressants"),
            ingredients=("sertraline", "fluoxetine", "citalopram", "escitalopram",
                         "paroxetine")),
    Concept("steroids", "steroids",
            ("steroid", "steroids", "corticosteroids", "oral steroids"),
            ingredients=("prednisone", "prednisolone", "methylprednisolone", "dexamethasone",
                         "hydrocortisone")),
    Concept("inhalers", "inhalers",
            ("inhaler", "inhalers"),
            ingredients=("albuterol", "fluticasone", "budesonide", "tiotropium", "salmeterol",
                         "formoterol")),
    Concept("antibiotics", "antibiotics",
            ("antibiotic", "antibiotics", "abx"),
            ingredients=("amoxicillin", "azithromycin", "doxycycline", "cephalexin",
                         "ciprofloxacin", "levofloxacin", "nitrofurantoin",
                         "sulfamethoxazole")),
    Concept("diabetes-medicines", "diabetes medicines",
            ("diabetes medication", "diabetes medications", "diabetes medicine",
             "diabetes meds", "diabetic medications", "oral hypoglycemics"),
            ingredients=("metformin", "glipizide", "glimepiride", "sitagliptin", "pioglitazone",
                         "empagliflozin", "dapagliflozin", "semaglutide", "liraglutide",
                         "dulaglutide", "insulin glargine")),
    Concept("blood-pressure-medicines", "blood pressure medicines",
            ("blood pressure medication", "blood pressure medications",
             "blood pressure medicine", "bp meds", "bp medication", "antihypertensives",
             "antihypertensive"),
            ingredients=("lisinopril", "losartan", "amlodipine", "hydrochlorothiazide",
                         "metoprolol", "valsartan", "chlorthalidone", "carvedilol",
                         "olmesartan", "enalapril", "nifedipine", "diltiazem")),
)

#: Each phrase -> its concept (built once; a phrase belongs to one concept).
BY_PHRASE: dict[str, Concept] = {p: c for c in CONCEPTS for p in c.phrases}
BY_KEY: dict[str, Concept] = {c.key: c for c in CONCEPTS}


def find(phrase: str) -> Concept | None:
    """The concept a whole phrase names (lower case, single-spaced), if any."""
    return BY_PHRASE.get(" ".join(phrase.casefold().split()))
