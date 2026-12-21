"""Gerald Whitaker's visit under observation for the stroke flowsheet (#635 W8, Plan v2 Stage 1;
proposed on #85 7859987060, Anand agreed 19 Dec; Vimal's provisional yes 7862409156).

**Synthetic demo data** (D12, D112), like the rest of the stroke seed: a story that fits Gerald's
chart (``seed/stroke.py``: a left putaminal hemorrhage in 2022, mild dysarthria and right arm and
leg weakness since), not clinical advice or a clinician's review. NIHSS and GCS items are the
service's own (``modules.encounters.flowsheets_rules.SCALES``).

- **The visit:** an ambulatory visit (class ``AMB``; the contract allows only ``AMB`` and ``VR``,
  and inpatient flowsheets are out of #635's scope) at the main office, in progress, with
  demo.doctor attending: new left-sided weakness, kept under observation. **No appointment**, so
  no schedule, "Patients today", My Day or the server check's visit counts change; the doctors'
  portal opens it by its ID.
- **The neuro-check order:** checks every 30 minutes, signed by demo.doctor as the stay starts
  (the shape ``flowsheets_store.set_interval`` signs: a "Neuro checks" order with
  ``ext_repeat_minutes``, never sent anywhere).
- **The checks:** NIHSS and GCS every 20 to 30 minutes over the 4 hours before the seed runs
  (``CHECKS``). The MA's are verified by the RN ten minutes later, except the last, which is
  still pending (two entries); the RN's are verified as she saves them. The sixth comes 45
  minutes after the fifth (one late check) and finds the NIHSS 4 above the stay's best, so it
  raises the ``nihss-rise`` warning, which demo.doctor acknowledges ten minutes later.

Everything is timed back from ``now``, the seed's clock: on a reset at 00:05 in San Jose the visit
starts the evening before the demo day and is still in progress on it, and the next check shows
as overdue until someone enters one (Vimal: the demo's next step). Written once: a second run
finds the visit (Gerald's only one without an appointment) and writes nothing.
"""
from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import FACILITY_A
from app.db import fhir_store as fs
from app.db import neuro_warnings as nw
from app.db.models.fhir.orders import ServiceRequest
from app.db.seed.demo import DEMO_USER, PATIENT
from app.db.seed.history import DOCTOR, DOCTOR_USER, MA_USER, _as_user
from app.db.seed.starter import sid
from app.modules.encounters.flowsheets_rules import SCALES

GERALD = 20
RN_USER = sid(DEMO_USER, 5)
#: The stay starts this long before the seed runs, the order 5 minutes later.
STAY_STARTS = dt.timedelta(minutes=250)
ORDER_SIGNED = dt.timedelta(minutes=245)
INTERVAL_MINUTES = 30
ORDER_NAME = "Neuro checks"  # flowsheets_store.ORDER_NAME
REASON = "New left-sided weakness; under observation with neuro checks"

#: NIHSS items by code: his lasting deficits (dysarthria 1, right arm 1, right leg 1) and the new
#: left-sided ones. Every other item is 0.
_BASE = {"70967-5": 1, "70968-3": 1, "70195-3": 1}
NIHSS = {
    "admission": _BASE | {"70189-6": 1, "70190-4": 2, "70191-2": 1},        # 7
    "better": _BASE | {"70189-6": 1, "70190-4": 1, "70191-2": 1},           # 6
    "worse": _BASE | {"70189-6": 2, "70190-4": 3, "70191-2": 2},            # 10
    "settling": _BASE | {"70189-6": 2, "70190-4": 3, "70191-2": 1},         # 9
}
#: GCS: eye opening, verbal, motor.
GCS = {"alert": (4, 5, 6), "drowsy": (3, 5, 6)}


@dataclass(frozen=True)
class Check:
    before: int        # minutes before the seed runs
    by: str            # "ma" or "rn"
    nihss: str
    gcs: str
    pending: bool = False


CHECKS = (
    Check(240, "rn", "admission", "alert"),
    Check(215, "ma", "better", "alert"),
    Check(190, "ma", "better", "alert"),
    Check(160, "rn", "better", "alert"),
    Check(135, "ma", "better", "alert"),
    Check(90, "rn", "worse", "drowsy"),       # 45 minutes late; NIHSS 6 -> 10
    Check(65, "ma", "worse", "drowsy"),
    Check(40, "rn", "settling", "alert"),
    Check(15, "ma", "settling", "alert", pending=True),
)
WORSE = 5               # the check that raises the warning
VERIFIED_AFTER = dt.timedelta(minutes=10)
ACKNOWLEDGED_AFTER = dt.timedelta(minutes=10)


def nihss_total(profile: str) -> int:
    return sum(NIHSS[profile].values())


def _nihss(profile: str) -> tuple[fs.ScoreIn, tuple[fs.ScoreIn, ...]]:
    scale, given = SCALES["nihss"], NIHSS[profile]
    return fs.ScoreIn(scale.code, scale.display, nihss_total(profile)), tuple(
        fs.ScoreIn(code, item.display, given.get(code, 0)) for code, item in scale.items.items())


def _gcs(state: str) -> tuple[fs.ScoreIn, tuple[fs.ScoreIn, ...]]:
    scale, values = SCALES["gcs"], GCS[state]
    return fs.ScoreIn(scale.code, scale.display, sum(values)), tuple(
        fs.ScoreIn(code, item.display, v)
        for (code, item), v in zip(scale.items.items(), values, strict=True))


async def _stay(db: AsyncSession) -> uuid.UUID | None:
    """Gerald's visit under observation: his only visit without an appointment."""
    found: uuid.UUID | None = (await db.execute(text(
        "SELECT id FROM clinical.encounter WHERE subject_patient_id = :p "
        "AND appointment_id IS NULL AND status <> 'entered-in-error'"),
        {"p": sid(PATIENT, GERALD)})).scalar_one_or_none()
    return found


async def load_stay(store: fs.SqlFhirStore, db: AsyncSession, now: dt.datetime) -> int:
    """Writes the visit, its order, its checks and the warning once; returns how many records it
    wrote (0 when the visit exists). The session is the stroke seed's, as demo.doctor."""
    if await _stay(db) is not None:
        return 0
    patient = sid(PATIENT, GERALD)
    stay = await store.create_encounter(db, fs.EncounterIn(
        patient_id=patient, facility_id=FACILITY_A, class_code="AMB", status="in-progress",
        started_at=now - STAY_STARTS, reasons=(fs.Coded(text=REASON),),
        participants=(fs.ParticipantIn(practitioner_id=DOCTOR, role="ATND"),)))
    signed = now - ORDER_SIGNED
    db.add(await fs._new(db, ServiceRequest(
        status="active", intent="order", priority="routine", code_text=ORDER_NAME,
        subject_patient_id=patient, encounter_id=stay.id, authored_on=signed,
        requester_practitioner_id=DOCTOR, ext_repeat_minutes=INTERVAL_MINUTES,
        ext_signed_at=signed, ext_signed_by_user_id=DOCTOR_USER,
        ext_signed_by_practitioner_id=DOCTOR, updated_by_user_id=DOCTOR_USER)))
    await db.flush()
    written, entries = 2, []
    for check in CHECKS:
        at = now - dt.timedelta(minutes=check.before)
        await _as_user(db, MA_USER if check.by == "ma" else RN_USER)
        pair = []
        for total, items in (_nihss(check.nihss), _gcs(check.gcs)):
            entry = await store.record_assessment(db, patient, stay.id, total, items,
                                                  effective_at=at, verified=False)
            pair.append(entry.id)
            written += 1
        if not check.pending:
            await _as_user(db, RN_USER)
            verified_at = at if check.by == "rn" else at + VERIFIED_AFTER
            for entry_id in pair:
                await fs._verify_assessment(db, entry_id, None, verified_at)
        entries.append(pair)
    await _as_user(db, DOCTOR_USER)
    best, worse = CHECKS[1], CHECKS[WORSE]
    raised_at = now - dt.timedelta(minutes=worse.before)
    warning = await nw._raise_neuro_warning(
        db, "nihss-rise", entries[1][0], entries[WORSE][0],
        f"NIHSS from {nihss_total(best.nihss)} to {nihss_total(worse.nihss)}", raised_at)
    await nw._acknowledge_neuro_warning(db, warning.id, raised_at + ACKNOWLEDGED_AFTER)
    return written + 1
