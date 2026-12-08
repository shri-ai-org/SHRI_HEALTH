"""The medication rules (D127, `listMedicationAlerts`): fixed rules in code, each a pure function
with its own tests (tests/test_medication_rules.py). Never AI (D99): the Copilot only explains
their results, and never adds, ranks or suppresses one.

Each rule takes the patient's active medications (with their RxNorm ingredients, as the safety
check matches them) and the results it needs, oldest first, and returns its alerts. A result
counts only with a numeric value in the rule's unit; anything else is left alone, never guessed.

- **`metformin-egfr`** (renal-function): metformin with the latest eGFR below 45 is `warning`
  (review the dose), below 30 `high` (stop: contraindicated). FDA label, as D127 states.
- **`acei-arb-potassium`** (lab-monitoring): an ACE inhibitor or ARB with the latest potassium
  above 5.0 mmol/L is `warning`, above 5.5 `high`. FDA labels (hyperkalemia).
- **`acei-arb-egfr-fall`** (renal-function): an ACE inhibitor or ARB with the latest eGFR at
  least 30% below the one before it is `warning`. FDA labels (impaired renal function).

Thresholds are the clinical advisors' to confirm (Q38); until then they are as written here.

`evaluate` also reports every rule it ran, fired or not, with the records it read (the
medications it looked at and the results it compared), so the Copilot can cite them when
nothing fires (D127, #550). Rules that are left out because their input can't be read are not
listed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

#: LOINC codes the rules read (the demo seed's and the current standard ones).
EGFR = "98979-8"  # eGFR (CKD-EPI 2021)
POTASSIUM = "2823-3"  # Potassium, serum or plasma

#: RxNorm ingredient (IN) codes.
METFORMIN = "6809"
ACE_INHIBITORS = {
    "18867": "benazepril", "1998": "captopril", "3827": "enalapril", "50166": "fosinopril",
    "29046": "lisinopril", "35208": "quinapril", "35296": "ramipril",
}
ARBS = {
    "214354": "candesartan", "83818": "irbesartan", "52175": "losartan",
    "321064": "olmesartan", "73494": "telmisartan", "69749": "valsartan",
}
ACE_OR_ARB = frozenset(ACE_INHIBITORS) | frozenset(ARBS)

#: Units a result must carry to count (compared without spaces, ignoring case).
EGFR_UNITS = frozenset({"ml/min/{1.73_m2}", "ml/min/1.73m2", "ml/min/1.73_m2"})
POTASSIUM_UNITS = frozenset({"mmol/l", "meq/l"})

METFORMIN_REVIEW = Decimal(45)
METFORMIN_STOP = Decimal(30)
POTASSIUM_WARNING = Decimal("5.0")
POTASSIUM_HIGH = Decimal("5.5")
EGFR_FALL = Decimal("0.30")

FDA = "FDA label"
SOURCES = {
    "metformin-egfr": (FDA, "Metformin hydrochloride label: Contraindications and Dosage and "
                            "Administration, use in patients with renal impairment"),
    "acei-arb-potassium": (FDA, "ACE inhibitor and angiotensin receptor blocker labels: "
                                "Warnings and Precautions, hyperkalemia"),
    "acei-arb-egfr-fall": (FDA, "ACE inhibitor and angiotensin receptor blocker labels: "
                                "Warnings and Precautions, impaired renal function"),
}
RULE_INPUTS = {"metformin-egfr": EGFR, "acei-arb-potassium": POTASSIUM,
               "acei-arb-egfr-fall": EGFR}
MESSAGE_MAX = 500  # MedicationRuleAlert.message maxLength
_RANK = {"high": 0, "warning": 1, "info": 2}


@dataclass(frozen=True)
class Medication:
    id: UUID
    name: str
    ingredients: frozenset[str]
    recorded_at: datetime | None = None


@dataclass(frozen=True)
class LabValue:
    observation_id: UUID
    value: Decimal
    unit: str | None
    at: datetime


@dataclass(frozen=True)
class RuleAlert:
    rule_id: str
    kind: str
    severity: str
    message: str
    medication_id: UUID
    observation_id: UUID | None
    source_text: str
    source_citation: str


@dataclass(frozen=True)
class Evaluation:
    """One rule as it ran: whether it fired, and what it read."""
    rule_id: str
    fired: bool
    medications: tuple[Medication, ...]
    labs: tuple[LabValue, ...]
    source_text: str
    source_citation: str


def _unit(unit: str | None) -> str:
    return (unit or "").replace(" ", "").lower()


def _usable(values: Iterable[LabValue], units: frozenset[str]) -> list[LabValue]:
    return sorted((v for v in values if _unit(v.unit) in units), key=lambda v: v.at)


def _number(value: Decimal) -> str:
    return f"{value.normalize():f}"


def _alert(rule_id: str, kind: str, severity: str, message: str, medication: Medication,
           observation: LabValue | None) -> RuleAlert:
    text, citation = SOURCES[rule_id]
    return RuleAlert(rule_id, kind, severity, message[:MESSAGE_MAX], medication.id,
                     observation.observation_id if observation else None, text, citation)


def _wanted(rule_id: str) -> frozenset[str]:
    return frozenset({METFORMIN}) if rule_id == "metformin-egfr" else ACE_OR_ARB


def applies(rule_id: str, medications: Iterable[Medication]) -> bool:
    """Whether a rule has a medication to look at (so its input is worth reading)."""
    return any(m.ingredients & _wanted(rule_id) for m in medications)


def _compared(rule_id: str, values: Sequence[LabValue]) -> tuple[LabValue, ...]:
    """The results a rule compares: the latest usable one (the last two for the eGFR fall)."""
    units = POTASSIUM_UNITS if RULE_INPUTS[rule_id] == POTASSIUM else EGFR_UNITS
    usable = _usable(values, units)
    return tuple(usable[-2:] if rule_id == "acei-arb-egfr-fall" else usable[-1:])


def metformin_egfr(medications: Iterable[Medication], egfr: Sequence[LabValue]
                   ) -> list[RuleAlert]:
    values = _usable(egfr, EGFR_UNITS)
    if not values:
        return []
    latest = values[-1]
    if latest.value < METFORMIN_STOP:
        severity, words = "high", "below 30; stop metformin (contraindicated)"
    elif latest.value < METFORMIN_REVIEW:
        severity, words = "warning", "below 45; review the dose"
    else:
        return []
    return [_alert("metformin-egfr", "renal-function", severity,
                   f"{m.name} with eGFR {_number(latest.value)} mL/min/1.73m2 ({words}).",
                   m, latest)
            for m in medications if METFORMIN in m.ingredients]


def acei_arb_potassium(medications: Iterable[Medication], potassium: Sequence[LabValue]
                       ) -> list[RuleAlert]:
    values = _usable(potassium, POTASSIUM_UNITS)
    if not values:
        return []
    latest = values[-1]
    if latest.value > POTASSIUM_HIGH:
        severity, words = "high", "above 5.5; hold or change it and recheck potassium"
    elif latest.value > POTASSIUM_WARNING:
        severity, words = "warning", "above 5.0; recheck potassium and review the dose"
    else:
        return []
    return [_alert("acei-arb-potassium", "lab-monitoring", severity,
                   f"{m.name} with potassium {_number(latest.value)} mmol/L ({words}).",
                   m, latest)
            for m in medications if m.ingredients & ACE_OR_ARB]


def acei_arb_egfr_fall(medications: Iterable[Medication], egfr: Sequence[LabValue]
                       ) -> list[RuleAlert]:
    values = _usable(egfr, EGFR_UNITS)
    if len(values) < 2 or values[-2].value <= 0:
        return []
    before, latest = values[-2], values[-1]
    fall = (before.value - latest.value) / before.value
    if fall < EGFR_FALL:
        return []
    percent = int(fall * 100)
    return [_alert("acei-arb-egfr-fall", "renal-function", "warning",
                   f"{m.name} with eGFR down {percent}% (from {_number(before.value)} to "
                   f"{_number(latest.value)} mL/min/1.73m2); review renal function and the "
                   "dose.", m, latest)
            for m in medications if m.ingredients & ACE_OR_ARB]


RULES = {"metformin-egfr": metformin_egfr, "acei-arb-potassium": acei_arb_potassium,
         "acei-arb-egfr-fall": acei_arb_egfr_fall}


def evaluate(medications: Sequence[Medication], labs: Mapping[str, Sequence[LabValue] | None]
             ) -> tuple[list[RuleAlert], bool, list[Evaluation]]:
    """Every rule that has a medication to look at. A rule whose input the caller may not read
    (None in `labs`) is not run or listed, and the result is partial. A rule with nothing to
    look at is listed as run, with nothing read. Alerts most serious first."""
    alerts: list[RuleAlert] = []
    evaluations: list[Evaluation] = []
    partial = False
    for rule_id, rule in RULES.items():
        text, citation = SOURCES[rule_id]
        if not applies(rule_id, medications):
            evaluations.append(Evaluation(rule_id, False, (), (), text, citation))
            continue
        values = labs.get(RULE_INPUTS[rule_id])
        if values is None:
            partial = True
            continue
        found = rule(medications, values)
        alerts += found
        looked_at = tuple(m for m in medications if m.ingredients & _wanted(rule_id))
        evaluations.append(Evaluation(rule_id, bool(found), looked_at,
                                      _compared(rule_id, values), text, citation))
    alerts.sort(key=lambda a: (_RANK[a.severity], a.rule_id, str(a.medication_id)))
    return alerts, partial, evaluations


def run(medications: Sequence[Medication], labs: Mapping[str, Sequence[LabValue] | None]
        ) -> tuple[list[RuleAlert], bool]:
    """`evaluate` without the list of rules run."""
    alerts, partial, _ = evaluate(medications, labs)
    return alerts, partial
