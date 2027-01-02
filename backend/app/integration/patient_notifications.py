"""The patient's email notifications (#635 Stage 5; D81, D25): "You have a new item in Shri-AI
Health", nothing more.

- **Queue** (`notify_patient`, in the caller's transaction): one outbox message (partner
  `notification`, type `patient-new-item`) whose payload is the patient's ID, a kind code and the
  item's ID, never text. Its idempotency key is the item's (`notify:<kind>:<id>`), so a retry or
  a second trigger never sends twice. It queues nothing, and never raises, when the setting is
  off (``PATIENT_NOTIFICATIONS``, the default), when the clinic has no notification connection,
  or when the patient has no active portal account: the clinical write it rides on never fails
  because of it. The account check reads ``admin.portal_account``, which only the API's role may
  (``shri_app``); reminders skip it (``account_checked``), since the function that finds them
  already answers only for an active account, and the builder checks again at send time.
- **Send** (the builder, in the worker as ``shri_integration``): the address and the clinic's
  name come from ``admin.patient_notification_email(patient)`` at send time (Anand), which
  answers only for a chart with an active portal account and a current email; no row is a
  permanent ``no-address`` (dead-lettered, not retried). The email names the clinic and says
  there is something new; never the kind, the patient's name, a result, a message or a time.
- **Reminders** (`remind_due`, run hourly: ``python -m app.integration.patient_notifications``,
  as ``shri_integration``): booked appointments 23 to 25 hours ahead whose patient has an active
  portal account (``admin.appointments_to_remind``, called with no clinic set, Anand), each
  queued in its own clinic's session as above. The windows overlap, and the key is the
  appointment's, so a late or repeated run never sends a reminder twice. One clinic's failure is
  logged (no IDs) and the others still run; the job then exits non-zero.

Nothing here logs an address, a name or a patient ID.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, get_args
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.db import Database
from app.core.errors import InternalError, ServiceUnavailable
from app.integration.api import _endpoint, enqueue
from app.integration.outbound import builds
from app.integration.worker import DeliveryError

log = logging.getLogger(__name__)

PARTNER, MESSAGE_TYPE = "notification", "patient-new-item"
Kind = Literal["result", "message", "appointment-reminder"]
KINDS: frozenset[str] = frozenset(get_args(Kind))
SUBJECT = "You have a new item in Shri-AI Health"
TEXT = ("You have a new item in Shri-AI Health from {clinic}.\n\n"
        "Sign in to your patient portal to see it.\n\n"
        "This message has no details on purpose. If you did not expect it, you can ignore it.")

_ACTIVE_ACCOUNT = text("SELECT 1 FROM admin.portal_account "
                       "WHERE patient_id = :patient AND status = 'active'")
_ADDRESS = text("SELECT address, clinic_name FROM admin.patient_notification_email(:patient)")
_TO_REMIND = text("SELECT tenant_id, appointment_id, patient_id "
                  "FROM admin.appointments_to_remind(:start, :end)")


async def notify_patient(db: AsyncSession, patient_id: UUID, kind: Kind, ref_id: UUID, *,
                         settings: Settings | None = None, account_checked: bool = False) -> bool:
    """Queues the email in the caller's transaction; True when queued. ``account_checked``: the
    caller already knows the patient has an active portal account (the reminders, which run as
    ``shri_integration`` and may not read ``admin.portal_account``)."""
    if kind not in KINDS:
        raise ValueError(f"kind {kind!r} is not one of {sorted(KINDS)}")
    if not (settings or get_settings()).patient_notifications:
        return False
    try:
        await _endpoint(db, PARTNER)
    except ServiceUnavailable:
        return False  # this clinic sends no email
    except InternalError:
        log.warning("patient notification skipped: more than one notification connection")
        return False
    if not account_checked and (
            await db.execute(_ACTIVE_ACCOUNT, {"patient": patient_id})).first() is None:
        return False  # no portal to sign in to
    await enqueue(db, PARTNER, MESSAGE_TYPE,
                  {"patientId": str(patient_id), "kind": kind, "refId": str(ref_id)},
                  idempotency_key=f"notify:{kind}:{ref_id}")
    return True


@builds(PARTNER, MESSAGE_TYPE)
async def build_new_item(db: AsyncSession, payload: dict[str, Any]) -> dict[str, Any]:
    """The email, at send time; never the kind or anything about the item (D81)."""
    try:
        patient = UUID(str(payload["patientId"]))
    except (KeyError, ValueError):
        raise DeliveryError("bad-payload", permanent=True) from None
    found = (await db.execute(_ADDRESS, {"patient": patient})).first()
    if found is None or not found.address:
        raise DeliveryError("no-address", permanent=True)
    clinic = (found.clinic_name or "your clinic")[:200]
    return {"to": found.address, "subject": SUBJECT, "text": TEXT.format(clinic=clinic)}


REMIND_FROM, REMIND_TO = timedelta(hours=23), timedelta(hours=25)


@dataclass(frozen=True)
class Reminded:
    """One run: the reminders queued, and the clinics whose reminders failed."""
    queued: int = 0
    failed_clinics: int = 0


async def remind_due(settings: Settings, *, now: datetime | None = None,
                     database: Database | None = None) -> Reminded:
    """Queues the reminders due now. ``database``: an open one as ``shri_integration`` (tests);
    otherwise one on INTEGRATION_DATABASE_URL, closed at the end."""
    if not settings.patient_notifications:
        return Reminded()
    if database is None and settings.integration_database_url is None:
        raise SystemExit("INTEGRATION_DATABASE_URL is not configured (the shri_integration role)")
    at = now or datetime.now(UTC)
    db = database or Database(settings, settings.integration_database_url)
    try:
        async with db.sessions() as plain:  # no clinic: the function spans clinics
            rows = (await plain.execute(_TO_REMIND, {"start": at + REMIND_FROM,
                                                     "end": at + REMIND_TO})).all()
        by_clinic: dict[UUID, list[tuple[UUID, UUID]]] = defaultdict(list)
        for row in rows:
            by_clinic[row.tenant_id].append((row.appointment_id, row.patient_id))
        queued = failed = 0
        for clinic, items in by_clinic.items():
            try:
                async with db.system_session(clinic) as session:
                    count = 0
                    for appointment, patient in items:
                        if await notify_patient(session, patient, "appointment-reminder",
                                                appointment, settings=settings,
                                                account_checked=True):
                            count += 1
                    await session.commit()
                queued += count
            except Exception as error:  # one clinic never stops the others; no IDs logged
                failed += 1
                log.warning("Appointment reminders failed for one clinic: %s",
                            type(error).__name__)
        return Reminded(queued, failed)
    finally:
        if database is None:
            await db.dispose()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    run = asyncio.run(remind_due(get_settings()))
    log.info("Appointment reminders queued: %d; clinics failed: %d", run.queued,
             run.failed_clinics)
    return 1 if run.failed_clinics else 0


if __name__ == "__main__":
    sys.exit(main())
