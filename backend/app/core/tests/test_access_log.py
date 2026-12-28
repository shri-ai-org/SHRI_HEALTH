"""uvicorn's access log names paths only, never a query string (core/access_log.py, T53)."""

import logging
import secrets

from fastapi import FastAPI

from app.core.access_log import ACCESS_LOGGER, DropSecretQueries, loggable_path, register
from app.core.config import Settings

TOKEN = f"{secrets.token_urlsafe(24)}.{secrets.token_urlsafe(32)}"  # made at run time


def _record(path: str) -> logging.LogRecord:
    return logging.LogRecord(ACCESS_LOGGER, logging.INFO, __file__, 1,
                             '%s - "%s %s HTTP/%s" %d',
                             ("10.0.0.1:5000", "GET", path, "1.1", 200), None)


def test_the_content_routes_query_is_dropped() -> None:
    record = _record(f"/api/v1/files/0b1c/content?token={TOKEN}")
    assert DropSecretQueries().filter(record)
    message = record.getMessage()
    assert TOKEN not in message and "/api/v1/files/0b1c/content?…" in message


def test_the_portal_content_routes_query_is_dropped() -> None:
    """The patient portal's download link (#398, #330) carries its token the same way."""
    record = _record(f"/api/v1/portal/me/files/0b1c/content?token={TOKEN}")
    assert DropSecretQueries().filter(record)
    message = record.getMessage()
    assert TOKEN not in message and "/api/v1/portal/me/files/0b1c/content?…" in message


def test_the_sign_in_callbacks_code_and_state_are_dropped() -> None:
    code, state = secrets.token_urlsafe(32), secrets.token_urlsafe(16)
    for route in ("/api/v1/auth/callback", "/api/v1/portal/auth/callback"):
        record = _record(f"{route}?state={state}&session_state=x&code={code}")
        assert DropSecretQueries().filter(record)
        message = record.getMessage()
        assert code not in message and state not in message and f"{route}?…" in message


def test_every_query_is_dropped() -> None:
    record = _record("/api/v1/appointments?dateFrom=2026-11-01&patient=a?b")
    DropSecretQueries().filter(record)
    message = record.getMessage()
    assert "dateFrom" not in message and "/api/v1/appointments?…" in message


UID = "1.2.840.113619.2.55.3.20240924.1"  # a made-up UID with a date in it


def test_the_dicomweb_proxys_uids_are_dropped() -> None:
    """D132, D13: study, series and instance UIDs after /dicomweb/ never reach the log."""
    path = (f"/api/v1/imaging-studies/0b1c/dicomweb/studies/{UID}/series/{UID}.2"
            f"/instances/{UID}.3/frames/1")
    record = _record(path + "?accept=x")
    DropSecretQueries().filter(record)
    message = record.getMessage()
    assert UID not in message and "accept" not in message
    assert "/api/v1/imaging-studies/0b1c/dicomweb/…" in message


def test_core_logs_the_same_path() -> None:
    assert loggable_path(f"/api/v1/imaging-studies/0b1c/dicomweb/studies/{UID}") == \
        "/api/v1/imaging-studies/0b1c/dicomweb/…"
    assert loggable_path("/api/v1/files/0b1c/content?token=x") == "/api/v1/files/0b1c/content?…"
    assert loggable_path("/api/v1/imaging-studies/0b1c") == "/api/v1/imaging-studies/0b1c"
    # The pre-registration link code (D96) opens the public form: never in a log line.
    code = "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6"
    assert loggable_path(f"/api/v1/portal/practices/{code}/pre-registrations") == \
        "/api/v1/portal/practices/…/pre-registrations"
    assert loggable_path(f"/api/v1/portal/practices/{code}?x=1") == "/api/v1/portal/practices/…?…"


def test_paths_without_a_query_are_left_alone() -> None:
    for path in ("/api/v1/files/0b1c", "/health"):
        record = _record(path)
        DropSecretQueries().filter(record)
        assert path in record.getMessage() and "?" not in record.getMessage()


def test_the_filter_is_installed_once() -> None:
    settings = Settings(environment="test")
    register(FastAPI(), settings)
    register(FastAPI(), settings)
    filters = logging.getLogger(ACCESS_LOGGER).filters
    assert sum(isinstance(f, DropSecretQueries) for f in filters) == 1
