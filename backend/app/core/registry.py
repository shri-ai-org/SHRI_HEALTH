"""What create_app() puts together, in order: one line per feature, each its module's
register(app, settings).

The order is the app's behaviour, so it is the one thing to keep in mind when adding a line:
- **App state first** (databases, encryption, public forms, staff sessions): nothing reads it
  until a request arrives, so these may be in any order among themselves.
- **Middleware next, innermost first:** each add_middleware wraps what came before. Audit is
  innermost (it sees the final status); Idempotency sits outside it (it stores that status, audit
  500s included); NoStore; RequestId outermost (every answer carries X-Request-ID).
- **Error handlers**, then the idempotent-replay handler, in that order.
- **Routes last,** in the order they match: /health, the /hooks callbacks, sign-in, /me, the bot
  challenge, events, operations, break-glass, then every module's router.

test_registry.py checks the result against the sequence create_app() used before the registry:
the same middleware stack, routes, error handlers and app state.
"""

from collections.abc import Callable

from fastapi import FastAPI

from app.core import (
    access_log,
    admin_api,
    audit,
    auth_api,
    backchannel,
    break_glass_api,
    crypto,
    db,
    download_tokens,
    errors,
    events,
    health,
    idempotency,
    long_running,
    machine_tokens,
    me_api,
    password_help_api,
    portal_accounts_api,
    portal_auth_api,
    portal_sign_in,
    public_form,
    request_id,
    response_headers,
    role_features,
    routing,
    run_after,
    safe_logging,
    session,
    shared_limits,
)
from app.core.config import Settings
from app.integration import admin_api as integration_admin_api
from app.integration import inbound

Register = Callable[[FastAPI, Settings], None]

FEATURES: tuple[tuple[str, Register], ...] = (
    # App state
    ("database", db.register),
    ("field encryption", crypto.register),
    ("machine tokens", machine_tokens.register),
    ("shared limits", shared_limits.register),
    ("per-role feature switches", role_features.register),
    ("public forms", public_form.register),
    ("staff sessions", session.register),
    ("download tokens", download_tokens.register),
    ("patient sign-in", portal_sign_in.register),
    ("access log", access_log.register),
    ("server error log", safe_logging.register),
    ("back-channel logout", backchannel.register),
    ("work after the request", run_after.register),
    # Middleware, innermost first
    ("audit", audit.register),
    ("idempotency", idempotency.register),
    ("no-store", response_headers.register),
    ("request ID", request_id.register),
    # Error handlers
    ("errors", errors.register),
    ("idempotent replays", idempotency.register_replays),
    # Routes, in matching order
    ("health", health.register),
    ("back-channel logout route", backchannel.register_routes),
    ("partner callbacks", inbound.register),
    ("staff sign-in", auth_api.register),
    ("current user", me_api.register),
    ("bot challenge", public_form.register_routes),
    ("patient sign-in routes", portal_auth_api.register),
    ("password help", password_help_api.register),
    ("events", events.register),
    ("operations", long_running.register),
    ("break-glass", break_glass_api.register),
    ("portal accounts", portal_accounts_api.register),
    ("administration", admin_api.register),
    ("interoperability", integration_admin_api.register),
    ("modules", routing.register),
)


def register_all(app: FastAPI, settings: Settings) -> None:
    for _name, register in FEATURES:
        register(app, settings)
