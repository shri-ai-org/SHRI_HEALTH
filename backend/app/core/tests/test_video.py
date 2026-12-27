"""Join tokens for video visits (D134; #635 W1): one room, two minutes, no patient data, and
503 when video visits aren't configured. Synthetic values only."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

import jwt
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.errors import ServiceUnavailable
from app.core.permissions import PATIENT_PERMISSIONS, roles_allow
from app.core.video import PATIENT_NAME, configured, join, new_room

KEY = "synthetic-test-key-" + "x" * 24  # a test value, never a real key
NOW = datetime(2025, 12, 18, 17, 0, tzinfo=UTC)  # in the past: already expired


def _settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {"environment": "test", "video_domain": "meet.example.invalid",
                                 "video_app_id": "shri-health", "video_app_secret": SecretStr(KEY)}
    return Settings(**(values | overrides))


def _claims(token: str, key: str = KEY) -> dict[str, object]:
    found: dict[str, object] = jwt.decode(token, key, algorithms=["HS256"], audience="jitsi",
                                          options={"verify_exp": False, "verify_nbf": False})
    return found


def test_a_token_opens_one_room_for_two_minutes() -> None:
    room = new_room()
    answer = join(_settings(), room, display_name="Dr. Avery401 Lindqvist58", role="moderator",
                  now=NOW)
    claims = _claims(answer.token)
    assert (answer.domain, answer.room_name, answer.role) == ("meet.example.invalid", room,
                                                             "moderator")
    assert claims["iss"] == "shri-health" and claims["sub"] == "meet.jitsi"
    assert claims["room"] == room and claims["exp"] == int(NOW.timestamp()) + 120
    assert answer.expires_at == datetime(2025, 12, 18, 17, 2, tzinfo=UTC)
    assert claims["context"] == {"user": {"name": "Dr. Avery401 Lindqvist58", "moderator": True}}


def test_the_patient_is_shown_only_as_patient() -> None:
    answer = join(_settings(), new_room(), display_name=None, role="participant", now=NOW)
    assert _claims(answer.token)["context"] == {"user": {"name": PATIENT_NAME,
                                                         "moderator": False}}


def test_a_token_is_refused_with_another_key_or_after_it_expires() -> None:
    answer = join(_settings(), new_room(), display_name=None, role="participant", now=NOW)
    with pytest.raises(jwt.InvalidSignatureError):
        _claims(answer.token, key="another-synthetic-key-" + "y" * 24)
    with pytest.raises(jwt.ExpiredSignatureError):
        jwt.decode(answer.token, KEY, algorithms=["HS256"], audience="jitsi")


def test_rooms_are_random_and_carry_no_identifier() -> None:
    rooms = {new_room() for _ in range(50)}
    assert len(rooms) == 50
    uuid = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-", re.I)
    assert all(len(r) == 32 and not uuid.search(r) for r in rooms)


@pytest.mark.parametrize("missing", ["video_domain", "video_app_id", "video_app_secret"])
def test_without_configuration_joining_is_503(missing: str) -> None:
    settings = _settings(**{missing: None})
    assert not configured(settings)
    with pytest.raises(ServiceUnavailable):
        join(settings, new_room(), display_name=None, role="participant")
    assert configured(_settings())


def test_the_key_never_shows_in_the_settings_repr() -> None:
    assert KEY not in repr(_settings()) and KEY not in str(_settings().model_dump())


def test_who_starts_joins_and_the_patient_permission() -> None:
    for role in ("MD", "APP"):
        assert roles_allow([role], "video-visits:start")
        assert roles_allow([role], "video-visits:join")
    for role in ("RN", "MA"):
        assert roles_allow([role], "video-visits:join")
        assert not roles_allow([role], "video-visits:start")
    for role in ("FD", "BIL", "ADM", "DSP"):
        assert not roles_allow([role], "video-visits:join")
    assert "portal-video-visits:join" in PATIENT_PERMISSIONS
    assert not roles_allow(["MD"], "portal-video-visits:join")


def test_room_names_are_random_hex_the_table_accepts() -> None:
    rooms = {new_room() for _ in range(50)}
    assert len(rooms) == 50
    assert all(re.fullmatch(r"[0-9a-f]{32}", room) for room in rooms)  # 0048's check
