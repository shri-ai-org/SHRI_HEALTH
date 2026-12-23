"""Staff actions on a patient's portal account (ADR-0013 §2, D92; x-owner Thulasi, core):

    POST /patients/{patientId}/portal-account/disable        disablePortalAccount (ADM)
    POST /patients/{patientId}/portal-account/enable         enablePortalAccount (ADM)
    POST /patients/{patientId}/portal-account/reset-factors  resetPortalSignInFactors (FD, ADM)

- **Disable** ends every portal session of the account at once (ours, and its realm sessions
  through the admin API) and disables the realm user; nothing is deleted. A suspended account
  (its chart merged into another) that is disabled stays disabled if the merge is undone, so
  its suspension columns are cleared.
- **Enable** reopens a disabled account as it was (active, or pending set-up if the patient
  never finished it); the password and second factors are unchanged. Refused for a merged chart.
- **Reset factors** after a photo-ID check at the desk: the realm removes the second factors and
  recovery codes and asks for a new one at the next sign-in. The password is unchanged and our
  API never sees it (D3). Every portal session of the account ends too, since a lost factor
  may be in someone else's hands.

The account row is locked first, then the realm is called, then the transaction commits: a
realm failure is a 503 and changes nothing here. A demo-phone account (D121) has no realm user,
so disable and enable change only our row and sessions, and it has no factors to reset.
Each action is audited `security` with the patient (x-audit); the reason or note goes in the
audit row's reason, never in a log. The response is the account state without the sign-in email
or the invitation, which getPortalAccount gives.
"""

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Path, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.access import ChartAccess, chart_access
from app.core.audit import audit_detail
from app.core.config import Settings
from app.core.deps import CurrentUser, require, tenant_db
from app.core.errors import Conflict, NotFound, ServiceUnavailable, ValidationFailed, field_error
from app.core.portal_sign_in import PatientAccounts
from app.core.routing import API_PREFIX

router = APIRouter(tags=["patients"])

_ACCOUNT = text("""
SELECT id, keycloak_user_id, status, enrolled_at, factors_reset_at, disabled_at
FROM admin.portal_account WHERE patient_id = :patient FOR UPDATE
""")
_INVITED = text("SELECT EXISTS (SELECT 1 FROM admin.portal_invitation WHERE patient_id = :patient "
                "AND used_at IS NULL AND revoked_at IS NULL AND expires_at > now())")
_MERGED = text("SELECT EXISTS (SELECT 1 FROM clinical.patient_link "
               "WHERE patient_id = :patient AND type = 'replaced-by')")
_DISABLE = text("UPDATE admin.portal_account SET status = 'disabled', disabled_at = now(), "
                "disabled_reason = :reason, status_before_suspension = NULL, "
                "suspended_by_merge_id = NULL, updated_at = now() WHERE id = :id "
                "RETURNING status, enrolled_at, factors_reset_at, disabled_at")
_ENABLE = text("UPDATE admin.portal_account SET status = CASE WHEN enrolled_at IS NULL "
               "THEN 'pending-setup' ELSE 'active' END, disabled_at = NULL, "
               "disabled_reason = NULL, updated_at = now() WHERE id = :id "
               "RETURNING status, enrolled_at, factors_reset_at, disabled_at")
_FACTORS_RESET = text("UPDATE admin.portal_account SET factors_reset_at = now(), "
                      "updated_at = now() WHERE id = :id "
                      "RETURNING status, enrolled_at, factors_reset_at, disabled_at")
_END_SESSIONS = text("UPDATE admin.portal_session SET revoked_at = now(), updated_at = now() "
                     "WHERE account_id = :id AND revoked_at IS NULL")

_DISABLE_FROM = frozenset({"active", "pending-setup", "suspended"})
_RESET_FROM = frozenset({"active", "pending-setup"})


class StatusChange(BaseModel):
    """PortalAccountStatusChange."""
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=500)


class FactorReset(BaseModel):
    """PortalFactorResetRequest."""
    model_config = ConfigDict(extra="forbid")

    id_checked: Literal[True] = Field(alias="idChecked")
    note: str | None = Field(default=None, max_length=500)


def _time(value: Any) -> str | None:
    return None if value is None else str(value.isoformat().replace("+00:00", "Z"))


def _state(patient_id: UUID, row: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"patientId": str(patient_id), "status": row.status}
    for key, value in (("enrolledAt", row.enrolled_at), ("factorsResetAt", row.factors_reset_at),
                       ("disabledAt", row.disabled_at)):
        if value is not None:
            body[key] = _time(value)
    return body


def _realm(request: Request) -> PatientAccounts:
    accounts: PatientAccounts | None = getattr(request.app.state, "patient_accounts", None)
    if accounts is None:
        raise ServiceUnavailable("Patient sign-in is not set up on this server")
    return accounts


async def _account(db: AsyncSession, user: CurrentUser, patient_id: UUID,
                   allowed: frozenset[str]) -> Any:
    """The patient's account, locked, in one of the allowed states: 404 for a patient not in
    this clinic, 409 with currentState otherwise. A restricted chart is no reason to refuse:
    these actions read nothing from it."""
    if await chart_access(db, user, patient_id) is ChartAccess.NOT_FOUND:
        raise NotFound()
    row = (await db.execute(_ACCOUNT, {"patient": patient_id})).one_or_none()
    if row is None:
        invited = (await db.execute(_INVITED, {"patient": patient_id})).scalar_one()
        raise Conflict("This patient has no portal account",
                       currentState="invited" if invited else "none")
    if row.status not in allowed:
        raise Conflict(f"The portal account is {row.status}", currentState=row.status)
    return row


def _reason(text_: str) -> str:
    reason = text_.strip()
    if not reason:  # whitespace only: the same refusal as an empty string
        raise ValidationFailed(errors=[field_error("body", "/reason", "required")])
    return reason


@router.post("/patients/{patientId}/portal-account/disable", operation_id="disablePortalAccount")
async def disable_portal_account(
    request: Request,
    patient_id: Annotated[UUID, Path(alias="patientId")],
    body: StatusChange,
    user: CurrentUser = Depends(require("portal-accounts:disable")),
    db: AsyncSession = Depends(tenant_db),
) -> dict[str, Any]:
    reason = _reason(body.reason)
    account = await _account(db, user, patient_id, _DISABLE_FROM)
    row = (await db.execute(_DISABLE, {"id": account.id, "reason": reason})).one()
    await db.execute(_END_SESSIONS, {"id": account.id})
    if account.keycloak_user_id:
        realm = _realm(request)
        await realm.set_enabled(account.keycloak_user_id, False)
        await realm.sign_out(account.keycloak_user_id)
    audit_detail(request, action="update", reason=f"portal account disabled: {reason}"[:500])
    await db.commit()
    return _state(patient_id, row)


@router.post("/patients/{patientId}/portal-account/enable", operation_id="enablePortalAccount")
async def enable_portal_account(
    request: Request,
    patient_id: Annotated[UUID, Path(alias="patientId")],
    body: StatusChange,
    user: CurrentUser = Depends(require("portal-accounts:enable")),
    db: AsyncSession = Depends(tenant_db),
) -> dict[str, Any]:
    reason = _reason(body.reason)
    account = await _account(db, user, patient_id, frozenset({"disabled"}))
    if (await db.execute(_MERGED, {"patient": patient_id})).scalar_one():
        raise Conflict("This chart has been merged into another", currentState="disabled")
    row = (await db.execute(_ENABLE, {"id": account.id})).one()
    if account.keycloak_user_id:
        await _realm(request).set_enabled(account.keycloak_user_id, True)
    audit_detail(request, action="update", reason=f"portal account enabled: {reason}"[:500])
    await db.commit()
    return _state(patient_id, row)


@router.post("/patients/{patientId}/portal-account/reset-factors",
             operation_id="resetPortalSignInFactors")
async def reset_portal_sign_in_factors(
    request: Request,
    patient_id: Annotated[UUID, Path(alias="patientId")],
    body: FactorReset,
    user: CurrentUser = Depends(require("portal-accounts:reset-factors")),
    db: AsyncSession = Depends(tenant_db),
) -> dict[str, Any]:
    account = await _account(db, user, patient_id, _RESET_FROM)
    if not account.keycloak_user_id:  # a demo-phone account has no second factors (D121)
        raise Conflict("This portal account has no sign-in factors", currentState=account.status)
    row = (await db.execute(_FACTORS_RESET, {"id": account.id})).one()
    await db.execute(_END_SESSIONS, {"id": account.id})
    realm = _realm(request)
    await realm.reset_factors(account.keycloak_user_id)
    await realm.sign_out(account.keycloak_user_id)
    note = (body.note or "").strip()
    audit_detail(request, action="update",
                 reason=("factors reset after a photo-ID check" + (f": {note}" if note else ""))
                 [:500])
    await db.commit()
    return _state(patient_id, row)


def register(app: FastAPI, settings: Settings) -> None:
    app.include_router(router, prefix=API_PREFIX)
