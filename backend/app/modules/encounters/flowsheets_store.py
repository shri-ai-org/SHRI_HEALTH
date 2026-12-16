"""The flowsheet's writes (#635 W8). None commits.

- **Entries** go through the database package's helpers (``app.db.fhir_store``: record_assessment,
  correct_assessment, verify_assessment, vital_entered_in_error).
- **The neuro-check order** is a signed order of the visit whose ``ext_repeat_minutes`` is the
  interval (``app.db.neuro_checks``). It is signed and revoked by the orders module's own code, so
  it has the same Provenance as any order; a new interval revokes the current order and signs
  another, because a signed order never changes. It has a name only ("Neuro checks"): SNOMED isn't
  loaded, so a code couldn't be checked. It is never sent anywhere, and the order lists, which
  show laboratory and imaging orders, don't include it.
- **The warnings** go through ``app.db.neuro_warnings``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import session_user_id
from app.core.errors import Forbidden
from app.db.fhir_store import (
    InvalidInput,
    InvalidTransition,
    Reason,
    ScoreIn,
    SqlFhirStore,
    Written,
)
from app.db.models.fhir.orders import ServiceRequest
from app.db.neuro_warnings import (
    acknowledge_neuro_warning,
    raise_neuro_warning,
    withdraw_neuro_warning,
)

from ..orders.order_repository import SqlOrderRepository
from .flowsheets_rules import SCALES, Deterioration, Kind, Scored
from .repository import EncounterHead

ORDER_NAME = "Neuro checks"


def scores(kind: Kind, total: int, items: Sequence[Scored]
           ) -> tuple[ScoreIn, tuple[ScoreIn, ...]]:
    """The total and the items as the helpers take them, in the scale's own order."""
    scale, given = SCALES[kind], {i.code: i for i in items}
    return ScoreIn(scale.code, scale.display, total), tuple(
        ScoreIn(code, item.display, given[code].value, not_testable=given[code].not_testable)
        for code, item in scale.items.items() if code in given)


class SqlFlowsheetStore:
    def __init__(self) -> None:
        self._fhir, self._orders = SqlFhirStore(), SqlOrderRepository()

    # -------------------------------------------------------------------------------- entries
    async def record(self, db: AsyncSession, head: EncounterHead, kind: Kind, total: int,
                     items: Sequence[Scored], *, effective_at: datetime, verified: bool
                     ) -> Written:
        whole, parts = scores(kind, total, items)
        return await self._fhir.record_assessment(db, head.patient_id, head.id, whole, parts,
                                                  effective_at=effective_at, verified=verified)

    async def correct(self, db: AsyncSession, entry_id: UUID, reason: Reason, kind: Kind,
                      total: int, items: Sequence[Scored], *, effective_at: datetime,
                      verified: bool, if_version: int) -> Written:
        whole, parts = scores(kind, total, items)
        return await self._fhir.correct_assessment(db, entry_id, reason, whole, parts,
                                                   effective_at=effective_at,
                                                   if_version=if_version, verified=verified)

    async def verify(self, db: AsyncSession, entry_id: UUID, *, if_version: int) -> Written:
        return await self._fhir.verify_assessment(db, entry_id, if_version=if_version)

    async def enter_in_error(self, db: AsyncSession, entry_id: UUID, reason: Reason, *,
                             if_version: int) -> Written:
        return await self._fhir.vital_entered_in_error(db, entry_id, reason,
                                                       if_version=if_version)

    # ----------------------------------------------------------------------- the interval
    async def _current(self, db: AsyncSession, encounter_id: UUID) -> ServiceRequest | None:
        return (await db.execute(
            select(ServiceRequest).where(
                ServiceRequest.encounter_id == encounter_id, ServiceRequest.status == "active",
                ServiceRequest.ext_repeat_minutes.is_not(None))
            .with_for_update().execution_options(populate_existing=True))).scalar_one_or_none()

    async def _revoke(self, db: AsyncSession, order: ServiceRequest, reason: str,
                      user_id: UUID) -> None:
        await self._orders.cancel(db, order.id, reason, if_version=order.meta_version_id,
                                  user_id=user_id, message_id=None)

    async def set_interval(self, db: AsyncSession, encounter_id: UUID, minutes: int) -> bool:
        """Signs an order for checks every ``minutes``, as the current user. False when that is
        the interval already. The caller holds the visit's row lock."""
        user_id = _user(db)
        signer = await self._orders.practitioner_of_user(db, user_id)
        if signer is None:
            raise _not_linked()
        current = await self._current(db, encounter_id)
        if current is not None:
            before = current.ext_repeat_minutes
            if before == minutes:
                return False
            await self._revoke(db, current,
                               f"Interval changed from {before} to {minutes} minutes.", user_id)
        visit = await self._orders.encounter(db, encounter_id)
        if visit is None:
            raise InvalidTransition("not-found")
        order = ServiceRequest(
            status="draft", intent="order", priority="routine", code_text=ORDER_NAME,
            subject_patient_id=visit.patient_id, encounter_id=encounter_id,
            requester_practitioner_id=signer, ext_repeat_minutes=minutes,
            created_by_user_id=user_id, updated_by_user_id=user_id)
        db.add(order)
        await db.flush()
        await db.refresh(order, attribute_names=["meta_version_id"])
        await self._orders.sign(db, order.id, if_version=order.meta_version_id, user_id=user_id,
                                practitioner_id=signer)
        return True

    async def stop_checks(self, db: AsyncSession, encounter_id: UUID, reason: Reason) -> None:
        current = await self._current(db, encounter_id)
        if current is None:
            raise InvalidTransition("not-ordered")
        await self._revoke(db, current, reason.text, _user(db))

    # -------------------------------------------------------------------------- the warnings
    async def raise_warning(self, db: AsyncSession, head: EncounterHead, warning: Deterioration
                            ) -> UUID:
        name = "NIHSS" if warning.rule == "nihss-rise" else "GCS"
        written = await raise_neuro_warning(
            db, warning.rule, warning.best.entry_id, warning.latest.entry_id,
            f"{name} from {warning.best.total} to {warning.latest.total}")
        return written.id

    async def withdraw_warning(self, db: AsyncSession, warning_id: UUID) -> None:
        await withdraw_neuro_warning(db, warning_id)

    async def acknowledge_warning(self, db: AsyncSession, warning_id: UUID) -> None:
        try:
            await acknowledge_neuro_warning(db, warning_id)
        except InvalidInput as refused:  # it needs a practitioner to name
            raise _not_linked() from refused


def _not_linked() -> Forbidden:
    return Forbidden("Your account is not linked to a practitioner")


def _user(db: AsyncSession) -> UUID:
    user_id = session_user_id(db)
    if user_id is None:
        raise RuntimeError("the flowsheet's writes need a signed-in user's session")
    return user_id
