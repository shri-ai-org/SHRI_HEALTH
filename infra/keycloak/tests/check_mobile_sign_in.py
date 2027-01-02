"""D147 (2) against a running Keycloak with the patient realm imported: the mobile-number sign-in.

It creates fictional accounts (random passwords, numbers in the fictional 555-01xx range) and
proves that:
- a number on exactly one account signs in to it with its password (the one-time code is next),
  and the account's username and email still do;
- a wrong password for a known number, an unknown number and a number shared by two accounts
  all get the same page (same status, same HTML apart from the number typed), after about the
  same time (a password or a dummy password is hashed every time);
- the number is in no sign-in event and in no Keycloak log line;
- the patient can't see or change the number (it is admin-only in the user profile).

    KC_URL=http://127.0.0.1:8080/kc KC_ADMIN=admin KC_ADMIN_PASSWORD=... \
        python3 infra/keycloak/tests/check_mobile_sign_in.py [--container kc]

With --container, the container's log is searched for the numbers as well. Standard library
only; no password or token is printed.
"""

import base64
import hashlib
import html
import http.cookiejar
import json
import os
import re
import secrets
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

KC = os.environ["KC_URL"].rstrip("/")
if urllib.parse.urlsplit(KC).scheme not in ("http", "https"):
    sys.exit("KC_URL must be http(s)://")
REALM = "shri-patients"
CLIENT = "shri-portal-web"
#: Three numbers on no account yet (_fresh_numbers), typed the ways a patient might type them.
KNOWN = SHARED = UNKNOWN = ""
TYPED: dict[str, str] = {}
ATTEMPTS = 3  # under the realm's lockout (failureFactor 5), so the known account never locks


def _admin_token() -> str:
    form = urllib.parse.urlencode({
        "grant_type": "password", "client_id": "admin-cli", "username": os.environ["KC_ADMIN"],
        "password": os.environ["KC_ADMIN_PASSWORD"]}).encode()
    with urllib.request.urlopen(f"{KC}/realms/master/protocol/openid-connect/token",  # noqa: S310
                                form, timeout=15) as reply:
        token: str = json.load(reply)["access_token"]
        return token


def _admin(token: str, method: str, path: str, body: Any = None) -> Any:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f"{KC}/admin/realms/{REALM}/{path}", data=data,  # noqa: S310
                                     method=method,
                                     headers={"Authorization": f"Bearer {token}",
                                              "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=15) as reply:  # noqa: S310
        raw = reply.read()
        return json.loads(raw) if raw else None


def _account(token: str, name: str, number: str, password: str) -> str:
    _admin(token, "POST", "users", {
        "username": name, "email": f"{name}@patients.shri-ai.org", "emailVerified": True,
        "enabled": True, "firstName": "Mobile", "lastName": "Check",
        "attributes": {"mobile_number": [number]},
        "credentials": [{"type": "password", "value": password, "temporary": False}]})
    [user] = _admin(token, "GET", f"users?username={name}&exact=true")
    return str(user["id"])


def _fresh_numbers(token: str) -> None:
    """Three fictional numbers (408-555-01xx) that no account has, so the check can run again."""
    global KNOWN, SHARED, UNKNOWN  # noqa: PLW0603 (set once, before anything reads them)
    picked: list[str] = []
    for last in secrets.SystemRandom().sample(range(100, 200), 100):
        number = f"1408555{last:04d}"
        if not _admin(token, "GET", f"users?q=mobile_number:{number}&max=1"):
            picked.append(number)
        if len(picked) == 3:
            break
    KNOWN, SHARED, UNKNOWN = picked
    TYPED.update({KNOWN: f"(408) 555-{KNOWN[-4:]}", SHARED: f"408-555-{SHARED[-4:]}",
                  UNKNOWN: f"+1 408 555 {UNKNOWN[-4:]}"})


class _Stay(urllib.request.HTTPRedirectHandler):
    """Don't follow a redirect: a sign-in that succeeds without the code goes to the client."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def _signed_in(status: int, page: str, location: str, redirect: str) -> bool:
    """Past the password: the one-time code is asked, its setup comes next (a new account), or,
    where the code is off (demo servers), the browser goes back to the client."""
    if status in (302, 303):  # the client, or the authenticator setup for a new account
        return location.startswith(redirect) or "/login-actions/required-action" in location
    return status == 200 and bool(re.search(r'name="(otp|totp)"|id="otp"|kc-totp', page))


def _sign_in(redirect: str, typed: str, password: str) -> tuple[int, str, str, float]:
    """One sign-in attempt in a fresh browser session: the status, the page, where it redirects
    and the time the form post took."""
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), _Stay())
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    query = urllib.parse.urlencode({
        "client_id": CLIENT, "redirect_uri": redirect, "response_type": "code", "scope": "openid",
        "state": secrets.token_urlsafe(16), "code_challenge": challenge.decode(),
        "code_challenge_method": "S256"})
    with opener.open(f"{KC}/realms/{REALM}/protocol/openid-connect/auth?{query}",
                     timeout=15) as reply:
        page = reply.read().decode()
    for cookie in jar:  # Keycloak marks its cookies Secure; a local check may run over http
        cookie.secure = False
    found = re.search(r'<form[^>]+action="([^"]+)"', page)
    if found is None:
        sys.exit("the sign-in page has no form")
    action = html.unescape(found[1])
    form = urllib.parse.urlencode({"username": typed, "password": password}).encode()
    started = time.perf_counter()
    try:
        with opener.open(action, form, timeout=15) as reply:
            status, body, location = reply.status, reply.read().decode(), ""
    except urllib.error.HTTPError as err:
        status, body, location = err.code, err.read().decode(), err.headers.get("Location", "")
    return status, body, location, time.perf_counter() - started


def _shape(page: str, typed: str) -> str:
    """The page without what changes on every request (the form's session URLs) or between the
    cases by design (the number typed, echoed back in the username field)."""
    page = page.replace(html.escape(typed, quote=True), "TYPED").replace(typed, "TYPED")
    page = re.sub(r'(action|href|src)="[^"]*"', r'\1=""', page)
    page = re.sub(r'"[^"]*(?:tab_id|session_code|execution)=[^"]*"', '"URL"', page)
    return re.sub(r"[A-Za-z0-9+/_-]{40,}={0,2}", "RANDOM", page)


def main() -> int:
    container = sys.argv[sys.argv.index("--container") + 1] if "--container" in sys.argv else None
    token = _admin_token()
    _fresh_numbers(token)
    [client] = _admin(token, "GET", f"clients?clientId={CLIENT}")
    redirect = client["redirectUris"][0]
    password = secrets.token_urlsafe(18) + "aA1!"
    suffix = secrets.token_hex(4)
    known_id = _account(token, f"mobile-known-{suffix}", KNOWN, password)
    _account(token, f"mobile-shared-a-{suffix}", SHARED, password)
    _account(token, f"mobile-shared-b-{suffix}", SHARED, password)
    problems: list[str] = []

    # The patient can't see the number: the user profile shows it to administrators only.
    profile = _admin(token, "GET", "users/profile")
    [mobile] = [a for a in profile["attributes"] if a["name"] == "mobile_number"]
    if mobile.get("permissions") != {"view": ["admin"], "edit": ["admin"]}:
        problems.append("mobile_number must be view and edit by admin only")

    # One account: the right password moves on to the one-time code.
    status, page, location, _ = _sign_in(redirect, TYPED[KNOWN], password)
    if not _signed_in(status, page, location, redirect):
        problems.append("a known number with its password didn't get past the password "
                        f"({status})")

    # The username and the email still sign in, as before the number (D147 (1)).
    for typed in (f"mobile-known-{suffix}", f"mobile-known-{suffix}@patients.shri-ai.org"):
        status, page, location, _ = _sign_in(redirect, typed, password)
        if not _signed_in(status, page, location, redirect):
            problems.append(f"the known account's username or email didn't sign in ({status})")

    # A wrong password, an unknown number and a shared number: one answer, about one time.
    wrong = secrets.token_urlsafe(18) + "aA1!"
    shapes: dict[str, set[tuple[int, str]]] = {}
    times: dict[str, list[float]] = {}
    for _ in range(ATTEMPTS):
        for number, attempt in ((KNOWN, wrong), (UNKNOWN, password), (SHARED, password)):
            status, page, _, took = _sign_in(redirect, TYPED[number], attempt)
            shapes.setdefault(number, set()).add((status, _shape(page, TYPED[number])))
            times.setdefault(number, []).append(took)
    distinct = {shape for seen in shapes.values() for shape in seen}
    if len(distinct) != 1:
        problems.append(f"known, unknown and shared numbers got {len(distinct)} different pages")
    elif next(iter(distinct))[0] != 200:
        problems.append("the refused sign-in page must answer 200, as for a wrong password")
    medians = {number: statistics.median(took) for number, took in times.items()}
    slowest, fastest = max(medians.values()), min(medians.values())
    if slowest > 2 * fastest + 0.05:
        problems.append("the refused sign-ins took noticeably different times "
                        f"({', '.join(f'{v * 1000:.0f} ms' for v in medians.values())})")
    _admin(token, "DELETE", f"attack-detection/brute-force/users/{known_id}")

    # The number is in no event: events carry the account's username or a fixed marker.
    events = _admin(token, "GET", "events?max=200") or []
    text = json.dumps(events)
    if any(number in text or TYPED[number] in text for number in TYPED):
        problems.append("a sign-in event contains a mobile number")
    if container:
        log = subprocess.run(["docker", "logs", container],  # noqa: S603, S607 (our CI container)
                             capture_output=True, text=True, check=False)
        if any(n in log.stdout + log.stderr for n in (*TYPED, *TYPED.values())):
            problems.append("Keycloak's log contains a mobile number")

    for problem in problems:
        print(f"FAIL: {problem}")
    if not problems:
        print("mobile sign-in: a known number signs in; known, unknown and shared numbers get "
              f"one page ({', '.join(f'{v * 1000:.0f} ms' for v in medians.values())}); "
              "no number in events or logs")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
