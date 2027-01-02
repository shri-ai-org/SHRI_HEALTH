"""Keeps the sign-in clients' URLs in step with the deploy's public address (deploy.sh up).

Keycloak imports a realm file only when the realm doesn't exist yet, so the redirect and
post-logout URLs in realms/*.json are fixed at the first start. When the public address changes
(a host of its own, a path under a shared host, a new name), this sets them again through the
admin API on the host's loopback. Only those two settings of these two clients change; a realm
that doesn't exist yet (shri-patients, #148) is skipped.

It also sets each existing realm's SSO idle limit (ssoSessionIdleTimeout, SSO_IDLE_SECONDS: the
API's 30-minute idle plus the 5-minute backstop) and its login theme to ours (LOGIN_THEME, infra/keycloak/themes/shri:
the stock theme without the "Sign in to your account" heading), for the same reason: a realm
imported before the theme existed keeps the stock one. Its display name, shown on the sign-in
page, follows realms/<realm>.json the same way (the product name, Shri-AI Health, 29 Dec). Each
setting changes only when it differs, so running it again changes nothing.

In the patient realm it also turns on the mobile-number sign-in (D147 (2)): the user profile
becomes realms/shri-patients.json's (with `mobile_number`, which only an administrator, that is
core, can see or change), and the sign-in form step of SIGN_IN_FORMS becomes our form
(MOBILE_FORM, infra/keycloak/extensions/mobile-sign-in), in the old step's place. Again only when
it differs. MOBILE_SIGN_IN=off does the opposite for the form (the profile stays; an older
Keycloak ignores the attribute): run it before rolling back to a release without the form.

On a demo host only (SHRI_DEMO=true, from deploy.sh), it also points each existing realm's
outgoing mail (smtpServer) at the demo mail catcher, Mailpit (service `mailpit`, port 1025, inside
the compose network; no TLS, no authentication), from no-reply@SHRI_HOSTNAME, so no demo mail
leaves the host. Anywhere else smtpServer is left as it is. Again only when it differs.

    KC_URL=http://127.0.0.1:8081/kc KC_ADMIN=admin KC_ADMIN_PASSWORD=... PUBLIC_URL=https://... \
        [SHRI_DEMO=true SHRI_HOSTNAME=dep.example.org] python3 -I infra/keycloak/sync-client-urls.py

Standard library only. The admin password comes from the environment, never the command line,
and no token or password is printed.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

KC = os.environ["KC_URL"].rstrip("/")
if urllib.parse.urlsplit(KC).scheme not in ("http", "https"):
    sys.exit("KC_URL must be http(s)://")  # so urlopen never opens file: or another scheme
PUBLIC = os.environ["PUBLIC_URL"].rstrip("/")

# realm, client, redirect URI, post-logout URI (the deploy overlay's SHRI_*_URI, by public URL)
CLIENTS = (
    ("shri-staff", "shri-web", f"{PUBLIC}/api/v1/auth/callback", f"{PUBLIC}/"),
    ("shri-patients", "shri-portal-web", f"{PUBLIC}/api/v1/portal/auth/callback",
     f"{PUBLIC}/portal/"),
)


def _token() -> str:
    form = urllib.parse.urlencode({
        "grant_type": "password", "client_id": "admin-cli", "username": os.environ["KC_ADMIN"],
        "password": os.environ["KC_ADMIN_PASSWORD"]}).encode()
    with urllib.request.urlopen(f"{KC}/realms/master/protocol/openid-connect/token",  # noqa: S310
                                form, timeout=15) as reply:
        token: str = json.load(reply)["access_token"]
        return token


def _call(token: str, method: str, path: str, body: Any = None) -> Any:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f"{KC}/admin/realms/{path}", data=data, method=method,  # noqa: S310
                                     headers={"Authorization": f"Bearer {token}",
                                              "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=15) as reply:  # noqa: S310 (KC_URL checked above)
        raw = reply.read()
        return json.loads(raw) if raw else None


LOGIN_THEME = "shri"
DEMO = os.environ.get("SHRI_DEMO", "false") == "true"
#: The realm's SSO idle limit (D129, amended 10 Dec: sign-out after 30 minutes without activity):
#: the API's 30 minutes plus the 5-minute refresh backstop, as in realms/*.json, so Keycloak never
#: ends a session before the API does while the user is active.
SSO_IDLE_SECONDS = 30 * 60 + 5 * 60


def _demo_smtp() -> dict[str, str]:
    """Mailpit inside the compose network (infra/deploy/docker-compose.deploy.yml). Keycloak keeps
    smtpServer values as strings, so the comparison below sees them as it returns them."""
    hostname = os.environ.get("SHRI_HOSTNAME", "").lower()
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", hostname):
        sys.exit("SHRI_DEMO=true needs SHRI_HOSTNAME (a lower-case hostname) for the from address")
    return {"host": "mailpit", "port": "1025", "from": f"no-reply@{hostname}",
            "fromDisplayName": "Shri-AI Health (demo)", "ssl": "false", "starttls": "false",
            "auth": "false"}


def _display_name(realm: str) -> str | None:
    """The realm's display name as realms/<realm>.json gives it: the one place it is set."""
    path = Path(__file__).resolve().parent / "realms" / f"{realm}.json"
    if not path.is_file():
        return None
    value = json.loads(path.read_text()).get("displayName")
    return value if isinstance(value, str) else None


def _sync_realm(token: str, realm: str) -> None:
    """The realm's login theme to ours, its display name to its realm file's, its SSO idle limit
    to SSO_IDLE_SECONDS and, on a demo host only, its mail to Mailpit (idempotent); a realm that
    doesn't exist is skipped."""
    try:
        current = _call(token, "GET", realm)
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return
        raise
    change: dict[str, Any] = {}
    if current.get("loginTheme") == LOGIN_THEME:
        print(f"{realm}: login theme already {LOGIN_THEME}")
    else:
        change["loginTheme"] = LOGIN_THEME
    display_name = _display_name(realm)
    if display_name is not None and current.get("displayName") != display_name:
        change["displayName"] = display_name
    if current.get("ssoSessionIdleTimeout") == SSO_IDLE_SECONDS:
        print(f"{realm}: SSO idle already {SSO_IDLE_SECONDS} s")
    else:
        change["ssoSessionIdleTimeout"] = SSO_IDLE_SECONDS
    if DEMO:
        smtp = _demo_smtp()
        current_smtp = current.get("smtpServer") or {}
        if all(current_smtp.get(key) == value for key, value in smtp.items()):
            print(f"{realm}: mail already to the demo mail catcher")
        else:
            change["smtpServer"] = smtp
    if not change:
        return
    _call(token, "PUT", realm, {"realm": realm, **change})
    if "loginTheme" in change:
        print(f"{realm}: login theme now {LOGIN_THEME}")
    if "displayName" in change:
        print(f"{realm}: display name now {change['displayName']}")
    if "smtpServer" in change:
        print(f"{realm}: mail now to the demo mail catcher (mailpit:1025)")
    if "ssoSessionIdleTimeout" in change:
        print(f"{realm}: SSO idle now {SSO_IDLE_SECONDS} s")


#: D147 (2): the patient realm's sign-in forms flow, Keycloak's form and ours.
PATIENT_REALM = "shri-patients"
SIGN_IN_FORMS = "shri patient browser forms"
STOCK_FORM = "auth-username-password-form"
MOBILE_FORM = "shri-mobile-number-password-form"
USER_PROFILE = "org.keycloak.userprofile.UserProfileProvider"
#: MOBILE_SIGN_IN=off puts Keycloak's own form back, before rolling back to a release whose
#: Keycloak image has no mobile-number form (from the newer checkout: see infra/keycloak/README).
MOBILE_SIGN_IN = os.environ.get("MOBILE_SIGN_IN", "on") != "off"


def _patient_user_profile() -> Any:
    """The patient realm's user profile as realms/shri-patients.json gives it."""
    realm = json.loads((Path(__file__).resolve().parent / "realms"
                        / f"{PATIENT_REALM}.json").read_text())
    [component] = realm["components"][USER_PROFILE]
    return json.loads(component["config"]["kc.user.profile.config"][0])


def _attributes(profile: Any) -> dict[str, Any]:
    """A user profile's attributes by name, with Keycloak's default (single-valued) filled in,
    as Keycloak returns them."""
    return {a["name"]: {"multivalued": False, **a} for a in profile.get("attributes", [])}


def _sync_mobile_sign_in(token: str) -> None:
    """The mobile-number sign-in on an existing patient realm (idempotent); skipped if the realm
    doesn't exist yet (its import brings both)."""
    try:
        profile = _call(token, "GET", f"{PATIENT_REALM}/users/profile")
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return
        raise
    wanted = _patient_user_profile()
    if _attributes(profile) == _attributes(wanted):
        print(f"{PATIENT_REALM}: user profile already has mobile_number (admin only)")
    else:
        _call(token, "PUT", f"{PATIENT_REALM}/users/profile", wanted)
        print(f"{PATIENT_REALM}: user profile now has mobile_number (admin only)")
    if MOBILE_SIGN_IN:
        if _swap_form(token, STOCK_FORM, MOBILE_FORM):
            print(f"{PATIENT_REALM}: sign-in now takes a mobile number")
        else:
            print(f"{PATIENT_REALM}: sign-in already takes a mobile number")
    elif _swap_form(token, MOBILE_FORM, STOCK_FORM):
        print(f"{PATIENT_REALM}: sign-in back to Keycloak's own form (MOBILE_SIGN_IN=off)")
    else:
        print(f"{PATIENT_REALM}: sign-in already uses Keycloak's own form (MOBILE_SIGN_IN=off)")


def _swap_form(token: str, old: str, new: str) -> bool:
    """Puts form `new` where form `old` is in SIGN_IN_FORMS; False when `old` isn't there."""
    flow = f"{PATIENT_REALM}/authentication/flows/{urllib.parse.quote(SIGN_IN_FORMS)}/executions"
    found = [step for step in _call(token, "GET", flow) if step.get("providerId") == old]
    if not found:
        return False
    [current] = found
    _call(token, "POST", f"{flow}/execution", {"provider": new})
    [added] = [step for step in _call(token, "GET", flow) if step.get("providerId") == new]
    # Keycloak takes a PUT as the whole step: the new one gets the old one's requirement and
    # place, then the old one goes, so the sign-in never has both forms or neither for long.
    _call(token, "PUT", flow, {**added, "requirement": current["requirement"],
                                "priority": current["priority"]})
    _call(token, "DELETE", f"{PATIENT_REALM}/authentication/executions/{current['id']}")
    return True


def main() -> int:
    token = _token()
    for realm in dict.fromkeys(r for r, *_ in CLIENTS):
        _sync_realm(token, realm)
    _sync_mobile_sign_in(token)
    for realm, client_id, redirect, post_logout in CLIENTS:
        try:
            found = _call(token, "GET", f"{realm}/clients?clientId={client_id}")
        except urllib.error.HTTPError as err:
            if err.code == 404:
                print(f"{realm}: the realm doesn't exist yet; skipped")
                continue
            raise
        if not found:
            print(f"{realm}/{client_id}: no such client; skipped")
            continue
        client = found[0]
        attributes = client.setdefault("attributes", {})
        if (client.get("redirectUris") == [redirect]
                and attributes.get("post.logout.redirect.uris") == post_logout):
            print(f"{realm}/{client_id}: already {redirect}")
            continue
        client["redirectUris"] = [redirect]
        attributes["post.logout.redirect.uris"] = post_logout
        _call(token, "PUT", f"{realm}/clients/{client['id']}", client)
        print(f"{realm}/{client_id}: now {redirect}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
