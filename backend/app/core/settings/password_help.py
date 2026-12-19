"""Demo-only password help, "Forgot password?" (D123; core/password_help.py).

Off unless PASSWORD_HELP=true, and then only with SHRI_DEMO=true outside production: the API
refuses to start otherwise (Settings._password_help_only_on_a_demo_server).

On approval core asks Keycloak to send its own UPDATE_PASSWORD email, through a narrow service
account per realm: in the staff realm `shri-password-help` (view-users and manage-users only),
in the patient realm the portal's existing `shri-portal-admin` (settings/portal.py). Their
secrets come from OpenBao KV (PASSWORD_HELP_ADMIN_CLIENT_SECRET at secret/shri-health/api, read
at startup by OpenBaoSource) or the environment, never from a file in the repository; SecretStr
keeps them out of every repr, log line and error.
"""

from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings


class PasswordHelpFields(BaseSettings):
    password_help: bool = False
    # Where requests are kept: "memory" (the stand-in, lost on restart) until Anand's
    # admin.password_reset_request lands, then "postgres" (password_help_sql.py).
    password_help_store: Literal["memory", "postgres"] = "memory"  # noqa: S105 (not a secret)
    # The staff realm's service account for password help (keycloak_realm, keycloak_internal_url).
    password_help_admin_client_id: str = "shri-password-help"  # noqa: S105 (a client ID)
    password_help_admin_client_secret: SecretStr | None = None
    # Keycloak's reset link lives this long (execute-actions-email `lifespan`): short.
    password_help_link_seconds: int = 900
    # Requests per client IP and per login (as its keyed hash) in one window, and status reads
    # per client IP in the same window, before the 429 (nginx has its own per-IP limit).
    password_help_ip_limit: int = 10
    password_help_login_limit: int = 3
    password_help_status_ip_limit: int = 60
    password_help_window_seconds: int = 3600
