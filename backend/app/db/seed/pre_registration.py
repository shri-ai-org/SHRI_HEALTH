"""The demo clinic's online pre-registration (D96): the clinic's public form link turned on, and
two synthetic requests waiting in the front office's queue, so "Accept" and "Reject" have
something to show after a reset.

- **The link (D96, amended 23 Dec):** only when the server's private settings give the seed a
  code (``SHRI_PREREG_CODE``, from OpenBao or a ``deploy.env`` secret), the demo clinic's
  ``pre_registration_code`` becomes it and ``pre_registration_enabled`` is set. Without one the
  clinic is left as it is and nothing is sent, so the form stays off on a fresh reset. The code
  is never in the repository and never printed: an invalid one is refused without showing it.
  The form is public by design, so on a demo server anyone with the link can submit to it: only
  synthetic data is ever entered there.
- **The requests** (``REQUESTS``): realistic invented names (D112) and the demo's fictional
  contact details (555-01xx numbers, the seed's own email domain). They arrive as the form's own do:
  checked against the contract's ``PreRegistrationDetails``, each value encrypted through core's
  key service (``pre_registration_service.seal``, so the queue decrypts them like any other),
  and stored by ``admin.submit_pre_registration()``, which writes the row and its ``anonymous``
  audit row. No role inserts a request directly, so a request's ID is the function's. Each has
  a fixed Idempotency-Key (kind ``PRE_REGISTRATION_KEY``) and a fixed body, whose hash is the
  form's (``pre_registration_service.request_hash``), so a rerun stores nothing: the function
  takes it as the same request again.
- **Seven days (D96, amended 23 Dec; 0054):** with the code, the seed also turns on the demo
  purge, the clinic's ``demo.pre_registration_retention_days`` setting (7; kind
  ``RETENTION_SETTING``), which only the seed may write. The maintenance job then deletes every
  request older than 7 days on a demo server, so the two seeded requests show for the first 7
  days after a reset (``RETENTION_DAYS``), and the next reset, or ``seed demo``, sends them
  again.

As shri_migrator, after the demo layer, with the key service the environment configures (as
``linda.py``). Synthetic data only.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.crypto import FieldCrypto
from app.core.deps import CLINIC_A
from app.core.settings import get_settings
from app.db.seed.starter import EMAIL_DOMAIN, require_dev_environment, sid
from app.modules.patients import schemas
from app.modules.patients.pre_registration_service import request_hash, seal
from app.modules.patients.public_form import FieldCipher

#: Kinds of fixed ID (app/db/CLAUDE.md's table), after #694's 100: a seeded request's
#: Idempotency-Key (n = the request).
PRE_REGISTRATION_KEY = 101
#: Where the demo clinic's link code comes from: the server's private settings, never the
#: repository (D96, amended 23 Dec).
CODE_VARIABLE = "SHRI_PREREG_CODE"
#: ``ck_tenant_pre_registration_code_format``.
CODE_FORMAT = re.compile(r"[A-Za-z0-9_-]{16,64}")
#: Kinds of fixed ID: the demo clinic's retention setting (n = 1).
RETENTION_SETTING = 102
#: How long a demo request stays before the demo purge (0054's 7 days).
RETENTION_DAYS = 7
#: The setting that turns the demo purge on (0054); only the seed writes it.
RETENTION_KEY = "demo.pre_registration_retention_days"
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
            "email": f"{self.given}.{self.family}@{EMAIL_DOMAIN}".lower(),
            "preferredLanguage": "en", "reasonForVisit": self.reason}
        if self.insurance:
            details["insurance"] = self.insurance
        return schemas.PreRegistrationCreate.model_validate(
            {"details": details, "contactConsent": True, "botCheck": BOT_CHECK})


REQUESTS = (
    Request(1, "Rebecca", "Lawson", "1987-06-21", "female", "+14085550195",
            "New patient: annual physical and a check on my blood pressure.",
            {"payerName": "Calvara Health Plan", "memberId": "CHP900001"}),
    Request(2, "Owen", "Fletcher", "1979-11-04", "male", "+14085550196",
            "Knee pain after running, for about three weeks."),
)

_SUBMIT = text("SELECT admin.submit_pre_registration(:code, :key, :hash, CAST(:details AS jsonb), "
               "true, CAST(:ip AS inet), 'demo seed', 'seed-pre-registration')")


def configured_code() -> str | None:
    """``SHRI_PREREG_CODE``, or None when it isn't set; ValueError (without the value) when it
    isn't a code the table accepts."""
    code = os.environ.get(CODE_VARIABLE, "").strip()
    if not code:
        return None
    if not CODE_FORMAT.fullmatch(code):
        raise ValueError(f"{CODE_VARIABLE} is not a pre-registration code (16 to 64 letters, "
                         "digits, '-' or '_')")
    return code


async def write(db: AsyncSession, cipher: FieldCipher, code: str | None, *,
                tenant: uuid.UUID = CLINIC_A) -> int:
    """The link, the 7-day purge's switch and both requests in the caller's transaction, only
    with a ``code``; returns
    how many requests it sent (a rerun sends them again and stores nothing). ``tenant`` is the
    demo clinic except in tests."""
    if code is None:
        return 0
    await db.execute(text("SELECT set_config('app.current_tenant_id', :t, true), "
                          "set_config('app.correlation_id', 'seed-pre-registration', true)"),
                     {"t": str(tenant)})
    await db.execute(text("UPDATE admin.tenant SET pre_registration_code = :code, "
                          "pre_registration_enabled = true WHERE id = :t "
                          "AND (pre_registration_code IS DISTINCT FROM :code "
                          "OR NOT pre_registration_enabled)"), {"code": code, "t": tenant})
    await db.execute(text(
        "INSERT INTO admin.tenant_setting (id, tenant_id, setting_key, value) "
        "VALUES (:id, :t, :key, :days) ON CONFLICT (tenant_id, setting_key) "
        "DO UPDATE SET value = EXCLUDED.value WHERE admin.tenant_setting.value <> EXCLUDED.value"),
        {"id": sid(RETENTION_SETTING, 1) if tenant == CLINIC_A else uuid.uuid4(), "t": tenant,
         "key": RETENTION_KEY, "days": str(RETENTION_DAYS)})
    for request in REQUESTS:
        body = request.body()
        await db.execute(_SUBMIT, {
            "code": code, "key": sid(PRE_REGISTRATION_KEY, request.n),
            "hash": request_hash(body), "ip": SOURCE_IP,
            "details": json.dumps(await seal(cipher, body.details))})
    return len(REQUESTS)


async def load_pre_registration(engine: AsyncEngine, cipher: FieldCipher, code: str | None
                                ) -> int:
    async with AsyncSession(engine) as db, db.begin():
        return await write(db, cipher, code)


def run(engine: Engine) -> int:
    """``load_pre_registration`` for the seed's synchronous callers, with the code and core's
    key service from the environment (a ValueError names what's missing); nothing without a
    code."""
    require_dev_environment()
    code = configured_code()
    if code is None:
        return 0
    async_engine = create_async_engine(engine.url.set(drivername="postgresql+psycopg"),
                                       poolclass=NullPool)

    async def go() -> int:
        keys = FieldCrypto(get_settings())
        try:
            return await load_pre_registration(async_engine, keys, code)
        finally:
            await keys.aclose()
            await async_engine.dispose()

    return asyncio.run(go())
