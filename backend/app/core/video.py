"""Join tokens for video visits on our own Jitsi (D134; #635 W1).

A token opens one room for two minutes: Jitsi's token authentication (HS256, ``aud`` "jitsi",
``iss`` the app ID, ``sub`` Jitsi's XMPP domain, ``room`` the room). The caller passes it to the
video client in the page, never in a URL; it is never logged, and never in an event or an audit row.
Room names are random (``new_room``) and never carry a patient's name or any of our IDs; the
patient is shown in the call only as "Patient". Endpoints call these helpers and never handle
the signing key themselves (D3).
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

import jwt

from app.core.config import Settings
from app.core.errors import AppError, ServiceUnavailable
from app.core.shared_limits import LimitStore

TOKEN_LIFETIME = timedelta(minutes=2)
PATIENT_NAME = "Patient"
Role = Literal["moderator", "participant"]


@dataclass(frozen=True)
class Join:
    """What the video client needs (the contract's ``VideoVisitJoin``)."""
    domain: str
    room_name: str
    token: str
    expires_at: datetime
    role: Role


def new_room() -> str:
    """A random room name: 128 bits as 32 lowercase hex characters (the table's check, 0048),
    unrelated to the patient or any of our IDs."""
    return secrets.token_hex(16)


def configured(settings: Settings) -> bool:
    return bool(settings.video_domain and settings.video_app_id and settings.video_app_secret)


def join(settings: Settings, room_name: str, *, display_name: str | None, role: Role,
         now: datetime | None = None) -> Join:
    """A token for ``room_name`` only, valid for two minutes. ``display_name`` None shows the
    joiner as "Patient". 503 ``service-unavailable`` when video visits aren't configured."""
    domain, app_id, secret = (settings.video_domain, settings.video_app_id,
                              settings.video_app_secret)
    if not (domain and app_id and secret):
        raise ServiceUnavailable("Video visits aren't configured on this server")
    issued = (now or datetime.now(UTC)).replace(microsecond=0)
    expires = issued + TOKEN_LIFETIME
    claims = {
        "aud": "jitsi", "iss": app_id, "sub": settings.video_xmpp_domain, "room": room_name,
        "iat": int(issued.timestamp()), "nbf": int(issued.timestamp()),
        "exp": int(expires.timestamp()),
        "context": {"user": {"name": display_name or PATIENT_NAME,
                             "moderator": role == "moderator"}},
    }
    token = jwt.encode(claims, secret.get_secret_value(), algorithm="HS256")
    return Join(domain, room_name, token, expires, role)


# ------------------------------------------------------------------------------ join limit
JOINS_PER_MINUTE = 10  # per user or patient (contract: joinVideoVisit, joinMyVideoVisit)


class TooManyJoins(AppError):
    default_code = "rate-limited"


async def limit_joins(store: LimitStore, who: UUID) -> None:
    """At most ``JOINS_PER_MINUTE`` join answers a minute for one user or patient; the key is
    the opaque ID, never a name. ``429`` with ``Retry-After`` beyond it."""
    wait = await store.hit("video-join", str(who), JOINS_PER_MINUTE, 60)
    if wait is not None:
        raise TooManyJoins("Too many joins; try again shortly",
                           headers={"Retry-After": str(wait)})
