# Keycloak image (D75, issue #55)

`Dockerfile` builds our own Keycloak image rather than using `quay.io/keycloak/keycloak`, which is built on Red Hat's UBI and comes under Red Hat's licence agreement.

| Part | Version | Licence | Pinned by |
|---|---|---|---|
| Base | `debian:trixie-20261005-slim` | Debian packages (separate programs, D75) | Digest |
| Java | Eclipse Temurin JRE 21.0.12.1+1, amd64 and arm64 | GPL-2.0 with the Classpath exception | SHA-256 |
| Keycloak | 26.8.1, server distribution | Apache-2.0 | SHA-256 |

**Checksums.** Each SHA-256 was taken only after the publisher's GPG signature checked out:
- Keycloak's `.tar.gz.asc` (release key `861A B50E 8CC6 611F B6BC 01A6 B8F1 2EA2 6FD6 EEBA`);
- Temurin's `.tar.gz.sig` (Adoptium key `3B04 D753 C905 0D9A 5D34 3F39 843C 48A5 65F8 F04B`).

The build checks both SHA-256 values again and fails on any difference.

**The image:**
- runs as UID 10002 in group 0, never root;
- that user can write only `/opt/keycloak`;
- `ENTRYPOINT` is `kc.sh`, so `docker run … start-dev` works as with the upstream image.

**Upgrading:**
1. Pick a release at least 7 days old.
2. Verify its signature as above.
3. Update the version and SHA-256 arguments in `Dockerfile` and the table above.
4. Open a reviewed PR. CI (`.github/workflows/keycloak.yml`) builds the image, checks it doesn't run as root, and waits for `/kc/health/ready`.

## Staff realm (`realms/shri-staff.json`)

The staff realm, imported at startup with `start-dev --import-realm` (compose, CI). It is the Keycloak half of the real login; core's half (sessions, CSRF, keep-alive, back-channel logout) is in `backend/app/core/session.py` and `backchannel.py`.

| Setting | Value | Why |
|---|---|---|
| Sign-up | Off | Staff accounts are created by ADM |
| Multi-factor | **On every sign-in.** The realm's sign-in flow `shri browser` has the password and the one-time code both REQUIRED (not Keycloak's conditional default), so a user whose code was removed is made to set one up before going on. `CONFIGURE_TOTP` is also a default action for new users | SECURITY_MODEL §9 ("MFA in Keycloak"); #72 |
| Passwords | At least 12 characters, not the username or email, last 5 not reused | |
| Password reset | **No self-service "Forgot password".** ADM resets a staff password in the admin console (*Credentials → Reset password*, **Temporary** on); the next sign-in still needs the password and the one-time code, then asks for a new password. Don't use *Send email → Update password* instead: CI cannot test that emailed path | Keycloak's reset flow asks for the code only if one is set, so a user without one could reset and be signed in (#72) |
| Brute force | 5 failures, then waits up to 15 minutes; **no** permanent lockout | Nobody can lock a colleague out |
| SSO idle / maximum | 35 minutes / 12 hours 5 minutes | Our 30-minute idle (D129, amended 10 Dec) and 12-hour limits plus 5 minutes, so ours always apply first (#35); existing realms get the idle on every `up` (sync-client-urls.py) |
| Access token | 5 minutes; refresh tokens rotate, no reuse | Keep-alive refreshes server-side (#35) |
| Remember me | Off | Shared clinic workstations |
| Events | Logins, failures, refreshes and credential changes kept 90 days; admin events without details | Audit; details can carry user data |
| Client `shri-web` | Confidential, code flow with PKCE `S256`, exact HTTPS redirect URI, no implicit, password or service-account grants, no full scope. Scopes `acr`, `basic`, `email` and `profile` only; **no `offline_access`** and no optional scopes | ADR-0006: tokens never reach the browser; offline tokens would outlive the 12-hour maximum |

**The client secret is never in the file.** The file has `${SHRI_WEB_CLIENT_SECRET}`, which Keycloak fills from the environment when it imports. Locally that comes from `infra/compose/.env`; in production, from OpenBao. The redirect URI and post-logout URI default to the local stack and are overridden by `SHRI_WEB_REDIRECT_URI` and `SHRI_WEB_POST_LOGOUT_URI`.

`tests/check_realm.py` (standard library only) fails if any setting above is weakened. CI runs it on the file, then again with `--live` against the Keycloak that imported it, so a setting Keycloak drops or renames on import is caught too. `--live` also:
- signs in a synthetic user who has a password but no code, and fails unless Keycloak sends them to set one up. The user is deleted afterwards;
- checks that the sign-in page links to no password reset and that the reset page itself refuses ("Reset Credential not allowed"), since Keycloak serves it to anyone with the URL;
- switches self-service reset on, expects both of those checks to fail, and switches it off again.

Every run also weakens a copy of the realm file four ways (reset on, code CONDITIONAL, Keycloak's default flow, `offline_access` offered) and fails if the check misses any of them, so a check that stops working can't pass silently.

**Two runtime settings this needs:**
- `KC_HTTP_HOST=0.0.0.0`: Keycloak 26.8 binds `start-dev` to localhost only, which Nginx couldn't reach.
- `data/` and `data/import/` are created in the image, so mounting the realm folder doesn't leave `data/` owned by root, where Keycloak couldn't write.

## Patient sign-in with a mobile number (D147 (2))

Patients sign in with their username, their email or **the mobile number on their chart**, each
with the password. The number goes through our own small extension, `extensions/mobile-sign-in`:
Keycloak's username and password form, which first looks the number up. There's no third-party
plugin. The Dockerfile compiles it against the jars of the Keycloak release it already fetches, in
a build stage with the JDK (the official Eclipse Temurin image, pinned by digest). The final image
gets only the jar, and no JDK.

| What | How |
|---|---|
| Where the number is kept | The account attribute `mobile_number`, as E.164 digits without the `+`. Core copies it from the chart and keeps it current. The user profile shows it to administrators only (`view` and `edit` are `admin`), so the patient can't see or change it in Keycloak |
| Which numbers match | The same rule as core's `normalize_mobile`: digits only, and a 10-digit number counts as a U.S. one. The image build runs core's cases against it and fails on any mismatch |
| A number on one account | Signs in to that account with its password. A wrong password counts towards that account's lockout |
| A number on no account, or on more than one | The same "Invalid username or password." page as a wrong password, after the same work (Keycloak hashes a dummy password). Neither the page nor the time tells whether a number is known |
| The number is patient data | It is never logged and never in an event. A sign-in event names the account's username, or `<mobile number>` when no single account matches. After a failed number, Keycloak forgets the attempted username, so no later page (such as "Forgot password") shows which account a number belongs to |
| A username or email that looks like a number | Signs in as before |

On a running server, `sync-client-urls.py`, which every `deploy.sh up` runs, adds `mobile_number`
to the patient realm's user profile. It also puts our form where Keycloak's was in
`shri patient browser forms`. With `MOBILE_SIGN_IN=off` it puts Keycloak's own form back. Run that
from the current checkout **before rolling back** to a release whose image has no form (`infra/deploy/README.md`,
Deploy); otherwise no patient could sign in. `reset-demo-users.sh` gives the demo patients the numbers on their
charts. `app/core/tests/test_keycloak_demo_numbers.py` keeps those numbers equal to the seed's.

`tests/check_patient_realm.py` requires the form and the admin-only attribute in the realm file.
CI then runs `tests/check_mobile_sign_in.py` against the Keycloak that imported it, with fictional
accounts. It checks that a number on one account signs in and that the username and email still
do. It checks that a wrong password, an unknown number and a shared number get the same page in
about the same time. It also checks that no number is in an event or in Keycloak's log.

**`patients.shri-ai.org` is a sign-in name only** (the patients' account emails, D146). It never
gets a mail server, and no address on it goes on the email allowlist (`EMAIL_TEAM_ALLOWLIST`), on
any server.

## Demo accounts (D95)

`reset-demo-users.sh` puts the demo's synthetic users back, with fixed Keycloak user IDs that the
database seed refers to (#85): `demo.frontdesk`, `demo.ma`, `demo.doctor` and `demo.admin` in
`shri-staff`, and `patient1` to `patient4` (Linda Thompson, James Wilson, Maria Gonzalez, Hannah Price) in `shri-patients`
(`realms/shri-patients.json`), each of whom can also sign in with the chart's email or mobile number
(D147). Safe to run again, and every demo `deploy.sh up` and `reset` runs it:
- a **missing** user is created with the password `DEMO_PASSWORD` and sets up the one-time code at its
  first sign-in;
- an **existing** user keeps its password and authenticator, so presenters enrol once, not before every
  rehearsal; it is enabled again (the demo disables one in the console, D101).

`DEMO_USERS_RECREATE=1` puts every user back exactly as defined instead: the password reset and the
authenticator removed, for a lost phone or password. Multi-factor stays required in every case.

```bash
read -rs -p "Keycloak admin password: " KC_ADMIN_PASSWORD; echo
export KC_ADMIN_PASSWORD
DEMO_PASSWORD="$(openssl rand -base64 18)" KC_URL=https://localhost:8443/kc KC_INSECURE=1 \
  KC_ADMIN=admin sh infra/keycloak/reset-demo-users.sh
```

`read -rs` keeps the admin password out of your shell history. The passwords come from the
environment only; never write one into a file in the repository. The script puts no secret on a
command line, so `ps` never shows one.
