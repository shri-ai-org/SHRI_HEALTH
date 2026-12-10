"""The clinic's AI switches (inventory #114-115; FRS §3.4 kill switch): getAiSettings and
replaceAiSettings.

The clinic-wide switch is ``admin.tenant.ai_enabled``; each feature's is its
``admin.ai_feature_setting`` row, and a feature never set is off. Only this batch's features are
listed (``ambient-documentation``, ``chart-summary``; D68). The ``ETag`` is a hash of the whole
state (both switches, every feature's setting and when it changed), so ``PUT`` with a stale
``If-Match`` gets ``412`` with the current ``ETag`` instead of overwriting another admin's change.

**Per-role switches (D125, D128):** ``history-search`` and ``assistant`` also carry the roles
they are on for (``admin.ai_feature_setting.roles``, Anand's migration 0035, #514). ``GET`` shows
the stored roles, or the feature's default (MD, APP, RN and MA) while none are stored; ``PUT``
with ``roles`` replaces them, and without keeps them. ``roles`` on another feature, a code that
isn't a staff role, or an empty list is ``422`` (to turn a feature off for everyone, set
``enabled`` to false with a reason). A feature this server's database doesn't know yet (until
0035 for ``history-search``; ``assistant`` until its migration) is ``422
business-rule-violation`` and isn't listed. Core's per-role gate (``core/role_features.py``,
``StoredSwitches``, #594) reads these rows on every request.

``PUT`` sets the clinic switch and the features listed; a feature left out keeps its setting.
Turning a feature off needs a ``reason`` (``422 validation-failed`` without one, or with one
while turning it on); the same feature twice is ``422 business-rule-violation``
(``conflicting-fields``). Switching off applies from the next AI request: drafts and suggestions
already made stay readable and decidable, and nothing in the visit workflow depends on it.
"""

from __future__ import annotations

import hashlib
import json

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import PreconditionFailed, PreconditionRequired, ValidationFailed, field_error
from app.core.permissions import ROLE_PERMISSIONS
from app.db.models.enums import AIFeature

from .config import features_on_by_default
from .repository import PER_ROLE_STORAGE, AIRepository, FeatureState, SettingsState
from .schemas import AiFeatureSetting, AiSettings, AiSettingsUpdate

#: Features set per role (D125 history search, D128 the assistant bubble).
PER_ROLE = ("history-search", "assistant")
#: Their default roles while none are stored: the clinical roles (D125, D128).
DEFAULT_ROLES = ("APP", "MA", "MD", "RN")
#: The staff roles a feature can be switched on for (core's roles; admin.ai_feature_setting's
#: CHECK, 0035).
STAFF_ROLES = frozenset(ROLE_PERMISSIONS)


def known(feature: str) -> AIFeature | None:
    """The feature, when this server's database has it (AIFeature, kept equal to its CHECKs)."""
    try:
        return AIFeature(feature)
    except ValueError:
        return None


#: The features listed, in order (D68: later batches add theirs; D127; D125 and D128 once the
#: database has them).
FEATURES = (AIFeature.AMBIENT_DOCUMENTATION, AIFeature.CHART_SUMMARY,
            AIFeature.MEDICATION_ASSISTANCE, AIFeature.ORDER_SUGGESTION) + tuple(
    f for f in (known(name) for name in PER_ROLE) if f is not None)


def roles_of(state: FeatureState) -> list[str] | None:
    """A per-role feature's roles: the stored ones, else the default; None for the others."""
    if state.feature.value not in PER_ROLE:
        return None
    return sorted(state.roles) if state.roles else list(DEFAULT_ROLES)


def as_contract(state: SettingsState) -> AiSettings:
    features = []
    for feature in FEATURES:
        found = state.features.get(feature, FeatureState(feature, features_on_by_default()))
        features.append(AiFeatureSetting(feature=feature.value, enabled=found.enabled,
                                         reason=None if found.enabled else found.reason,
                                         updated_at=found.updated_at, roles=roles_of(found)))
    return AiSettings(clinic_enabled=state.clinic_enabled, features=features)


def etag(state: SettingsState) -> str:
    """A strong ETag over everything the settings show and when each part last changed."""
    stamp = {"clinic": [state.clinic_enabled, str(state.clinic_updated_at)],
             "features": {f.value: [s.enabled, s.reason, str(s.updated_at), sorted(s.roles)]
                          for f, s in sorted(state.features.items())}}
    digest = hashlib.sha256(json.dumps(stamp, sort_keys=True).encode()).hexdigest()
    return f'"{digest[:20]}"'


async def get(db: AsyncSession, repo: AIRepository) -> tuple[AiSettings, str]:
    state = await repo.settings(db)
    return as_contract(state), etag(state)


def _check(body: AiSettingsUpdate) -> None:
    errors, seen, rules = [], set(), []
    for i, f in enumerate(body.features or []):
        where = f"/features/{i}"
        if not f.enabled and f.reason is None:
            errors.append(field_error("body", f"{where}/reason", "required"))
        if f.enabled and f.reason is not None:
            errors.append(field_error("body", f"{where}/reason", "not-allowed-value"))
        if f.roles is not None:
            if f.feature not in PER_ROLE:
                errors.append(field_error("body", f"{where}/roles", "not-allowed-value"))
            if len(set(f.roles)) != len(f.roles):
                errors.append(field_error("body", f"{where}/roles", "conflicting-fields"))
            errors.extend(field_error("body", f"{where}/roles/{j}", "not-allowed-value")
                          for j, role in enumerate(f.roles) if role not in STAFF_ROLES)
        if f.feature in seen:
            rules.append(field_error("body", f"{where}/feature", "conflicting-fields"))
        elif known(f.feature) is None or (f.roles is not None and not PER_ROLE_STORAGE):
            rules.append(field_error("body", f"{where}/feature", "not-allowed-value"))
        seen.add(f.feature)
    if errors:
        raise ValidationFailed(errors=errors)
    if rules:
        raise ValidationFailed(code="business-rule-violation", errors=rules)


async def replace(db: AsyncSession, repo: AIRepository, body: AiSettingsUpdate,
                  if_match: str | None) -> tuple[AiSettings, str]:
    if if_match is None:
        raise PreconditionRequired()
    _check(body)
    current = await repo.settings(db, lock=True)   # the clinic's row: one PUT at a time
    if if_match.strip() != etag(current):
        raise PreconditionFailed(headers={"ETag": etag(current)})
    if body.clinic_enabled != current.clinic_enabled:
        await repo.set_clinic(db, body.clinic_enabled)
    for f in body.features or []:
        feature = AIFeature(f.feature)
        now = current.features.get(feature)
        roles = tuple(sorted(f.roles)) if f.roles is not None else None
        if now is None or now.enabled != f.enabled or (not f.enabled and now.reason != f.reason) \
                or (roles is not None and roles != tuple(sorted(now.roles))):
            await repo.set_feature(db, feature, f.enabled, f.reason, roles)
    await db.commit()
    saved = await repo.settings(db)
    return as_contract(saved), etag(saved)
