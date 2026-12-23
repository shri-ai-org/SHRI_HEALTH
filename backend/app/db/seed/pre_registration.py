"""The demo clinic's online pre-registration (D96): the clinic's public form link turned on, and
two synthetic requests waiting in the front office's queue, so "Accept" and "Reject" have
something to show after a reset.

- **The link:** ``admin.tenant.pre_registration_code`` (``CODE``, fixed) and
  ``pre_registration_enabled`` for the demo clinic, set once; a code the clinic already has is
  kept, and a form the clinic turned off stays off (nothing is sent). The form is public by
  design (D96), so on a demo server anyone with the link can submit to it: only synthetic data
  is ever entered there.
- **The requests** (``REQUESTS``): realistic invented names (D112) and the demo's fictional
  contact details (555-01xx numbers, example.com addresses). They arrive as the form's own do:
  checked against the contract's ``PreRegistrationDetails``, each value encrypted through core's
  key service (``pre_registration_service.seal``, so the queue decrypts them like any other),
  and stored by ``admin.submit_pre_registration()``, which writes the row and its ``anonymous``
  audit row. No role inserts a request directly, so a request's ID is the function's. Each has
  a fixed Idempotency-Key (kind ``PRE_REGISTRATION_KEY``) and a fixed body, whose hash is the
  form's (``pre_registration_service.request_hash``), so a rerun stores nothing: the function
  takes it as the same request again.
- **The 14-day window** (``demo.WINDOW_DAYS``): a pending request is kept for 30 days from its
  arrival (``RETENTION_DAYS``, the purge in 0009), so both stay in the queue on every day of it.

As shri_migrator, after the demo layer, with the key service the environment configures (as
``linda.py``). Synthetic data only.
"""
from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.crypto import FieldCrypto
from app.core.deps import CLINIC_A
from app.core.settings import get_settings
from app.db.seed.starter import require_dev_environment, sid
from app.modules.patients import schemas
from app.modules.patients.pre_registration_service import request_hash, seal
from app.modules.patients.public_form import FieldCipher

#: Kinds of fixed ID (app/db/CLAUDE.md's table), after #694's 100: a seeded request's
#: Idempotency-Key (n = the request).
PRE_REGISTRATION_KEY = 101
#: The demo clinic's pre-registration link (``ck_tenant_pre_registration_code_format``).
CODE = "riverbend-demo-preregistration"
#: How long a pending request stays before the purge (0009's 30 days).
RETENTION_DAYS = 30
#: Where a seeded request "came from": the documentation address range (RFC 5737).
SOURCE_IP = "192.0.2.10"
#: The form's bot check has no answer here; the body's hash needs a fixed one.
BOT_CHECK = "demo-seed"


@dataclass(frozen=True)
class Request:
    n: int
    given: str
    family: str
    birth_date: str
    gender: str
    phone: str                                # E.164, in the fictional 555-01xx range
    reason: str
    insurance: dict[str, str] | None = None

    def body(self) -> schemas.PreRegistrationCreate:
        """What the form posts, checked against the contract's shape."""
        details: dict[str, Any] = {
            "name": {"given": [self.given], "family": self.family},
            "birthDate": self.birth_date, "gender": self.gender,
            "phones": [{"number": self.phone, "use": "mobile"}],
            "email": f"{self.given}.{self.family}@example.com".lower(),
            "preferredLanguage": "en", "reasonForVisit": self.reason}
        if self.insurance:
            details["insurance"] = self.insurance
        return schemas.PreRegistrationCreate.model_validate(
            {"details": details, "contactConsent": True, "botCheck": BOT_CHECK})


REQUESTS = (
    Request(1, "Rebecca", "Lawson", "1987-06-21", "female", "+14085550195",
            "New patient: annual physical and a check on my blood pressure.",
            {"payerName": "Test Health Plan (synthetic)", "memberId": "SYN-PR-0001"}),
    Request(2, "Owen", "Fletcher", "1979-11-04", "male", "+14085550196",
            "Knee pain after running, for about three weeks."),
)

_SUBMIT = text("SELECT admin.submit_pre_registration(:code, :key, :hash, CAST(:details AS jsonb), "
               "true, CAST(:ip AS inet), 'demo seed', 'seed-pre-registration')")


async def write(db: AsyncSession, cipher: FieldCipher, *, tenant: uuid.UUID = CLINIC_A,
                new_code: str = CODE) -> int:
    """The link and both requests in the caller's transaction; returns how many requests it
    sent (a rerun sends them again and stores nothing). ``tenant`` and ``new_code`` are the
    demo clinic and its code except in tests."""
    await db.execute(text("SELECT set_config('app.current_tenant_id', :t, true), "
                          "set_config('app.correlation_id', 'seed-pre-registration', true)"),
                     {"t": str(tenant)})
    await db.execute(text("UPDATE admin.tenant SET pre_registration_code = :code, "
                          "pre_registration_enabled = true WHERE id = :t "
                          "AND pre_registration_code IS NULL"), {"code": new_code, "t": tenant})
    code = (await db.execute(text("SELECT pre_registration_code FROM admin.tenant WHERE id = :t "
                                  "AND pre_registration_enabled"),
                             {"t": tenant})).scalar_one_or_none()
    if code is None:
        return 0
    for request in REQUESTS:
        body = request.body()
        await db.execute(_SUBMIT, {
            "code": code, "key": sid(PRE_REGISTRATION_KEY, request.n),
            "hash": request_hash(body), "ip": SOURCE_IP,
            "details": json.dumps(await seal(cipher, body.details))})
    return len(REQUESTS)


async def load_pre_registration(engine: AsyncEngine, cipher: FieldCipher) -> int:
    async with AsyncSession(engine) as db, db.begin():
        return await write(db, cipher)


def run(engine: Engine) -> int:
    """``load_pre_registration`` for the seed's synchronous callers, with core's key service
    from the environment (a ValueError names what's missing)."""
    require_dev_environment()
    async_engine = create_async_engine(engine.url.set(drivername="postgresql+psycopg"),
                                       poolclass=NullPool)

    async def go() -> int:
        keys = FieldCrypto(get_settings())
        try:
            return await load_pre_registration(async_engine, keys)
        finally:
            await keys.aclose()
            await async_engine.dispose()

    return asyncio.run(go())
