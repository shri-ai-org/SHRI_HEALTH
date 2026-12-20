"""Staff sign-in (ADR-0006, SECURITY_MODEL §2.1-2.2; the realm in infra/keycloak/realms/)."""

import re
from typing import Literal

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings

AuthMode = Literal["dev_header", "keycloak"]
# "/" or a path of lower-case segments, no trailing slash: "/dep", "/demo/shri".
_COOKIE_PATH = re.compile(r"/|(/[a-z0-9-]+)+")


class AuthFields(BaseSettings):
    # "dev_header" is the Day 1 stand-in login (a test user picked by a request header).
    # It is refused outside development and test (Settings._dev_auth_only_in_dev).
    auth_mode: AuthMode = "keycloak"

    # keycloak_public_url: what the browser and the token's issuer see ("https://localhost:8443/kc").
    # keycloak_internal_url: how the API reaches Keycloak server to server ("http://keycloak:8080/kc").
    # session_secret keys the CSRF token (an HMAC of the session token); at least 32 characters,
    # from OpenBao or the environment. allowed_origins: the only Origins for POST, PUT and PATCH.
    keycloak_public_url: str | None = None
    keycloak_internal_url: str | None = None
    keycloak_realm: str = "shri-staff"
    keycloak_client_id: str = "shri-web"
    keycloak_client_secret: SecretStr | None = None
    keycloak_redirect_uri: str | None = None  # https://<host>/api/v1/auth/callback
    session_secret: SecretStr | None = None
    allowed_origins: list[str] = []
    # D138 (1): a chart opens only for a patient at one of the user's facilities (or through
    # break-glass). Off until the front desk can book at any facility of the clinic (Vimal's
    # scheduling change); then on everywhere (CHART_ACCESS_BY_FACILITY=true).
    chart_access_by_facility: bool = False
    session_idle_minutes: int = 30  # D129, amended 10 Dec; Keycloak's SSO idle is 30 + 5
    session_absolute_hours: int = 12
    token_refresh_minutes: int = 5  # D94's backstop: a disabled user's refresh fails within this
    after_login_path: str = "/"
    # Where core's cookies apply: "/" at a site root (they keep __Host-), or the deploy kit's
    # base path on a shared host, e.g. "/dep" (they become __Secure-; core/cookies.py).
    cookie_path: str = "/"

    @field_validator("cookie_path")
    @classmethod
    def _cookie_path_is_a_plain_path(cls, value: str) -> str:
        if not _COOKIE_PATH.fullmatch(value):
            raise ValueError("COOKIE_PATH is / or a path such as /dep (lower case, no trailing /)")
        return value
