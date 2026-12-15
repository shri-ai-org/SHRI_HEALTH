"""The patient portal (ADR-0013): patient sign-in through the shri-patients realm, enrolment by
invitation code, and the portal's own database role."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings

from app.core.settings.auth import AuthMode


class PortalFields(BaseSettings):
    # The patient portal's sign-in. "dev_header" is the development stand-in (X-Dev-Patient and
    # X-Dev-Patient-Clinic headers), refused outside development and test like auth_mode's, so
    # screens and portal reads can be built before patient sign-in exists (ADR-0013, T45).
    patient_auth_mode: AuthMode = "keycloak"

    # The patient realm, on the same Keycloak as staff (keycloak_public_url, keycloak_internal_url)
    # but its own realm, client and cookie (ADR-0013 §1).
    portal_keycloak_realm: str = "shri-patients"
    portal_client_id: str = "shri-portal-web"
    portal_client_secret: SecretStr | None = None
    portal_redirect_uri: str | None = None  # https://<portal host>/api/v1/portal/auth/callback
    portal_after_login_path: str = "/portal/"
    # The patient portal's public address, for the invitation email's link (D124), as the
    # worker sees it: https://<host>[/<base path>]/portal (the link adds /invite#t=<token>).
    portal_invite_base_url: str = ""
    # The API's service account in the patient realm: manage-users and view-users only, for
    # enrolment, the factor reset and disabling an account (§1, §3).
    portal_admin_client_id: str = "shri-portal-admin"
    portal_admin_client_secret: SecretStr | None = None

    # Keys: the portal session's CSRF token, and the invitation code's HMAC (never the code
    # itself is stored). At least 32 characters each; from OpenBao outside development.
    portal_session_secret: SecretStr | None = None
    portal_invitation_secret: SecretStr | None = None

    # Portal requests read and write as shri_portal (D93), never shri_app.
    portal_database_url: SecretStr | None = None

    # Idle 30 minutes (D129, amended 10 Dec; ADR-0013 §5, Q20), absolute 4 hours.
    portal_idle_minutes: int = 30
    portal_absolute_hours: int = 4
    # Enrolment attempts per client IP per 10 minutes, before the 429 (and nginx's own limit).
    portal_enrollment_ip_limit: int = 10

    # The demo server's sign-in with a mobile number and a date of birth (D121): synthetic
    # patients only, refused at startup unless SHRI_DEMO=true outside production (Settings).
    shri_demo: bool = False
    portal_demo_sign_in: bool = False
    # Demo sign-in attempts per 10 minutes, per client IP and per mobile number.
    portal_demo_sign_in_ip_limit: int = 20
    portal_demo_sign_in_number_limit: int = 5
