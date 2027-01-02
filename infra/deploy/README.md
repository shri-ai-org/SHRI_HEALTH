# Test server and demo host (infra/deploy)

Owner: Thulasi. One kit for **one Linux host with Docker**: an AWS EC2 instance (the test server), any VM, or a laptop (the demo fallback). **Synthetic data only, on every host.** There is no deploy workflow in GitHub Actions (D106): deploys are run by hand, as below.

## What runs

The development stack (`infra/compose/docker-compose.yml`) with the overlay `docker-compose.deploy.yml`:

| Service | On the test host |
|---|---|
| Nginx and the screens | The only public port: HTTPS on `SHRI_HTTPS_PORT` (443), for `SHRI_HOSTNAME` only. Its image (`nginx/Dockerfile`) carries the screens, built from the checked-out commit and tagged with it, as CI builds them; `/` serves them, and any screen route gets `index.html`. Staff sign in through Keycloak from the screens (`/api/v1/auth/login`). Keycloak's admin console (`/kc/admin/`), `/ready` and `/hooks/keycloak/` are not served |
| API, outbox worker | Built from the checked-out commit and tagged with it; `ENVIRONMENT=staging`; staff sign-in through Keycloak. **Patient sign-in is off** unless `SHRI_PATIENT_SIGN_IN=true`, which `deploy.sh` accepts only with `SHRI_DEMO=true` (fictional patients only, until the pilot gates: Q33's bot check and the shared rate limiter); while off, its routes answer 503. The `X-Dev-*` development sign-in is refused outside development and test, and Nginx strips its headers |
| Keycloak | Production mode (`start`), its own `keycloak` database and role; the admin console only on `127.0.0.1:SHRI_KC_ADMIN_PORT` |
| OpenBao | A real server (integrated storage), sealed at every start; `deploy.sh` unseals it and sets up Transit |
| PostgreSQL, SeaweedFS, ClamAV | As in development; no port published |
| Orthanc (the imaging viewer's DICOM store, D132) | On the internal `backend` network only: no published port, no Nginx route, no DICOM port, no internet. It reads only `infra/compose/orthanc/orthanc.json`, which loads the DICOMweb plugin and nothing else. Only the API uses it, as `shri-api`, with a password that `deploy.sh` makes once in the state dir (`orthanc-password`, mode 600). Its studies live in the `orthanc` volume on the host's encrypted disk. See [The DICOM store](#the-dicom-store-orthanc) |
| Egress proxy | **The API and the worker have no route to the internet** (the internal `backend` network). Their one way out is this Nginx stream proxy (`egress/nginx.conf`), and only to `api.anthropic.com` over HTTPS: it passes the connection on by its TLS name without decrypting it, so the API checks Anthropic's real certificate; any other name is refused. Its log shows each connection (time, name, bytes), never content. A real partner is added to its list when chosen. The code load (`deploy.sh reset`) runs as the `code-loader` service, which has internet |
| Simulated payer and pharmacy | Only with `SHRI_DEMO=true`; refused when `SHRI_ENVIRONMENT=production` (by `deploy.sh` and by the API's settings) |
| Mailpit (the demo mail catcher) | Only with `SHRI_DEMO=true`; never in production. Catches Keycloak's mail (password reset) and shows it in a web UI; nothing is ever delivered. See [Mailpit](#mailpit-demo-hosts-only) |
| The doctors' portal's dictation fields (D126) | Browser speech recognition, until Q37: `VITE_FEATURE_DICTATION_FIELDS` is built `on` only with `SHRI_DEMO=true` (`deploy.sh`), `off` everywhere else |
| Lab orders and refill requests (screens) | `VITE_FEATURE_LAB_ORDERS` (doctors' portal) and `VITE_FEATURE_REFILL_REQUESTS` (patient portal) are built `on` only with `SHRI_DEMO=true` (`deploy.sh`), `off` everywhere else |
| The MA's stroke flowsheet at rooming (#682) | `VITE_FEATURE_STROKE_FLOWSHEET` (front office) is built `on` only with `SHRI_DEMO=true` (`deploy.sh`), `off` everywhere else |
| The visit workspace and its stroke flowsheet panel (#635 W17) | `VITE_FEATURE_VISIT_WORKSPACE` (doctors' portal) is built `on` only with `SHRI_DEMO=true` (`deploy.sh`), `off` everywhere else |
| The one-page consultation layout of the visit workspace (#635 Stage 2) | `VITE_FEATURE_CONSULTATION_V2` (doctors' portal) is built `on` only with `SHRI_DEMO=true` (`deploy.sh`), `off` everywhere else |
| Previous notes on the visit (#635 W4, #759) | `VITE_FEATURE_PREVIOUS_NOTES` (doctors' portal) is built `on` only with `SHRI_DEMO=true` (`deploy.sh`), `off` everywhere else |
| Results comparison (#635 W5, #760) | `VITE_FEATURE_RESULTS_COMPARISON` (doctors' portal) is built `on` only with `SHRI_DEMO=true` (`deploy.sh`), `off` everywhere else |
| Order sets on the visit's orders (#635 W2, #763) | `VITE_FEATURE_ORDER_SETS` (doctors' portal) is built `on` only with `SHRI_DEMO=true` (`deploy.sh`), `off` everywhere else |
| Nurse communications (#635 W3, #765) | `VITE_FEATURE_NURSE_COMMUNICATION` (doctors' portal) is built `on` only with `SHRI_DEMO=true` (`deploy.sh`), `off` everywhere else |
| Procedure notes (#635 W9, #769) | `VITE_FEATURE_PROCEDURE_NOTE` (doctors' portal) is built `on` only with `SHRI_DEMO=true` (`deploy.sh`), `off` everywhere else |
| Inline drafts on the visit (#635 Stage 2) | `VITE_FEATURE_INLINE_DRAFTS` (doctors' portal) is built `on` only with `SHRI_DEMO=true` (`deploy.sh`), `off` everywhere else |
| The pre-registration queue (D96) | `VITE_FEATURE_PRE_REGISTRATION` (front office) is built `on` only with `SHRI_DEMO=true` (`deploy.sh`), `off` everywhere else. Real patients wait for the newer ALTCHA format (Q33) |
| The new patient portal design (#635 Stage 5) | Three portal build switches: `VITE_FEATURE_PORTAL_DESIGN` is `on` only with `SHRI_DEMO=true`; `VITE_FEATURE_PORTAL_SHORT_MENU` is `off` everywhere; `VITE_FEATURE_PORTAL_MESSAGES` follows `SHRI_PORTAL_MESSAGES` (`true` or `false`, default `false`, `true` only with `SHRI_DEMO=true`). The redesign (#977 to #980), `VITE_FEATURE_PORTAL_REDESIGN`, follows `SHRI_PORTAL_REDESIGN` the same way (default `false`, `true` only with `SHRI_DEMO=true`). The older `VITE_FEATURE_PORTAL_THEME` stays `off` until the portal reads the new switches |
| The patient's video visit page (#635 Stage 4) | `VITE_FEATURE_PATIENT_VIDEO` (patient portal) is built `on` only with `SHRI_VIDEO=true` (`deploy.sh`, W1), `off` everywhere else |
| Draft with AI on the visit page (#742) | `VITE_FEATURE_AMBIENT_DRAFT` (doctors' portal) is built `on` only with `SHRI_DEMO_AI_SCREENS=true`, which needs `SHRI_DEMO=true` (`deploy.sh`, like the other AI screens), `off` everywhere else. Synthetic data only (D12, Q36); the clinic's AI switch still applies |
| The scan page's AI findings (#832) | `VITE_FEATURE_SCAN_AI` (doctors' portal) is built `on` only with `SHRI_DEMO_AI_SCREENS=true`, which needs `SHRI_DEMO=true` (`deploy.sh`, like the other AI screens), `off` everywhere else. Synthetic data only (D12) |

## Host setup (once)

On Ubuntu 24.04 LTS:

1. Docker Engine with the Compose plugin, from Docker's own apt repository (docs.docker.com, "Install Docker Engine on Ubuntu"). Add the deploying user to the `docker` group.
2. `git`, `curl` and `openssl` (in the base image already).
3. Swap off (`swapoff -a`, and remove it from `/etc/fstab`): OpenBao runs without memory locking.
4. Clone the repository and check out the commit to deploy.

## Settings (once)

```bash
infra/deploy/deploy.sh init-env /etc/shri/deploy.env
```

This writes a settings file with a fresh random value for every secret, mode 600. Keep it **outside the repository**: deploy.sh refuses a file inside it, a file another user owns, or any mode but 600. Then set:

| Setting | Test server | Laptop fallback |
|---|---|---|
| `SHRI_HOSTNAME` | the DNS name pointing at the instance | `shri.localhost` |
| `SHRI_HTTPS_PORT` | `443` | `9443` (any free port) |
| `TLS_MODE` | `provided`, with `TLS_CERT_FILE` (full chain) and `TLS_KEY_FILE` | `self-signed` |
| `SHRI_DEMO` | `true` for the demo, `false` otherwise | `true` |
| `SHRI_SEED_IMAGES` | Demo hosts only (D131): the host folder (absolute path, e.g. `/etc/shri/seed-images`) holding the demo's real, de-identified medical images and their `manifest.json`, copied there by hand and never committed. Mounted read-only into the seed's runs only (`up` and `reset`; never the running API) as `/seed-images`, with `SEED_IMAGES_DIR=/seed-images`. The files must be readable by the API image's user (uid 10001): mode 0644 files in a 0755 folder; a 0700 parent such as `/etc/shri` keeps them private on the host. Empty: the seed's own default | empty |
| `SHRI_SEED_CASES` | Demo hosts only (D131, D133): the host folder (absolute path, e.g. `/etc/shri/imaging-ai-cases`) holding the imaging-AI demo cases and their `manifest.json`, copied there by hand, never through git. Mounted read-only into the seed's `demo` and `reset` runs only (never the API) as `SEED_CASES_DIR`; the seed stores the studies in Orthanc. About 170 MB on disk for the first case (two copies). Empty: no cases. |
| `SHRI_DEMO_DAY` | **empty**: the demo patients are booked on the day the seed runs in the clinic's time zone, so the reset on 20 Nov after 13:30 IST gives the demo day. A date (`YYYY-MM-DD`) only to rehearse a particular day, then empty again; passed to the seed only when set | empty |
| `SHRI_PREREG_CODE` | The demo clinic's pre-registration link code (D96, amended 23 Dec), demo hosts only. `deploy.sh` generates it into this file once if missing and never prints it; only the seed gets it, and only with `SHRI_PREREG_ON=true`, which turns the link on. Never in the repository, the seed or a log: nginx and the API log `/portal/practices/…` in its place. Ignored without `SHRI_DEMO=true` | generated |
| `SHRI_PREREG_ON` | `true` turns the demo clinic's pre-registration link on at the next reset (the seed gets `SHRI_PREREG_CODE`). Vimal sets it once all of D96's demo conditions are in: the code, the form's banner, the rate limit and the 7-day purge. Needs `SHRI_DEMO=true` | `false` |
| `SHRI_STATE_DIR` | outside the repository, e.g. `/etc/shri/shri-state` | the default is fine |

`SHRI_STATE_DIR` gets OpenBao's unseal key and root token (`openbao.env`, mode 600) on the first deploy, and the self-signed certificate. **Losing `openbao.env` loses every encrypted field and file.** Keep a copy where the settings file's backup is.

### TLS

- **`provided`:** a real certificate for the real domain, once we have one (Q3). The security group opens 443 only, so get it with an ACME **DNS** challenge (certbot's DNS plugin for the DNS provider, or `--manual --preferred-challenges dns`), and point `TLS_CERT_FILE` and `TLS_KEY_FILE` at it. Renew before expiry and run `deploy.sh up` again.
- **`self-signed`:** deploy.sh makes one for `SHRI_HOSTNAME` in `SHRI_STATE_DIR/tls/` (`tls/make-self-signed.sh`). Browsers warn until `server.crt` is trusted on that machine. Never use it on a host on the internet.

## Two ways to serve it on a shared host (dep.shri-ai.org or shri-ai.org/dep)

On a host that already runs other sites behind its own Nginx (the EC2 server: five sites, Jitsi),
our stack runs **behind that Nginx** and never takes its ports. One setting chooses how:

| `SHRI_SITE_URL` | Mode | What changes |
|---|---|---|
| `https://dep.shri-ai.org` | **A host of its own (recommended)** | Nothing in the app; the host's Nginx gets a new server block and a certificate for the name |
| `https://shri-ai.org/dep` | A path under the company's host | The screens are built for `/dep`, the cookies are scoped to it, and the host's existing `shri-ai.org` server block includes our locations |
| empty | A host of our own (the laptop, a dedicated server) | As before: our edge on `SHRI_HTTPS_PORT`, `SHRI_HOSTNAME` |

With `SHRI_SITE_URL` set, deploy.sh:
- binds **every** port of ours to `127.0.0.1` (our edge on `SHRI_HTTPS_PORT`, e.g. `9443`; Keycloak's admin on `SHRI_KC_ADMIN_PORT`), and `check` fails if any isn't;
- keeps our TLS on that local hop with its own self-signed certificate, which the host's Nginx verifies (`proxy_ssl_verify on`); the real certificate is the host's;
- sends HSTS **without** `includeSubDomains` (the company's other names aren't ours) and trusts the client address only from the host's Nginx (via the Docker gateway), so rate limits see real clients;
- points Keycloak (`KC_HOSTNAME`), the sign-in redirects, the post-login pages and the cookies at the public address, and sets the clients' redirect URIs and both realms' login theme (`shri`, the stock one without the sign-in heading) on every `up` (`infra/keycloak/sync-client-urls.py`), so changing mode needs no manual Keycloak step.

Also on a shared host:
- `SHRI_PROJECT` is a unique compose project name (`shri-` prefix); every container, network and volume carries it, and deploy.sh never touches anything else.
- `SHRI_NET_A` and `SHRI_NET_B` pick two free /24s for our two networks.
- `up` refuses to start if one of our ports or subnets belongs to something else.
- Every service has a memory limit: about 9.2 GiB of caps in all for the running services (ClamAV 4 GiB, since its daily reload holds two copies of the signatures at once; Keycloak 1.5 GiB), plus 1 GiB for the code loader during a reset. Actual use is about 2 GiB.

### The one-time steps on the server (someone with sudo)

The server's owner runs these once; after that, `thulasi` deploys without sudo.

```bash
sudo usermod -aG docker thulasi          # deploy.sh needs Docker; this group is root-equivalent
```

Then, as `thulasi`, with `SHRI_SITE_URL` and `SHRI_HTTPS_PORT=9443` in the settings file:

```bash
infra/deploy/deploy.sh up /etc/shri/deploy.env
infra/deploy/deploy.sh host-nginx /etc/shri/deploy.env   # writes SHRI_STATE_DIR/host-nginx/
```

**A host of its own (`dep.shri-ai.org`):** first a DNS A record for `dep.shri-ai.org` pointing at the server. Then, with sudo:

```bash
sudo install -D -m 644 /etc/shri/shri-state/host-nginx/upstream.crt /etc/nginx/shri/shri-deploy-upstream.crt
sudo install -m 644 /etc/shri/shri-state/host-nginx/log-format.conf /etc/nginx/conf.d/shri-log-format.conf
sudo certbot certonly --webroot -w /var/www/html -d dep.shri-ai.org   # or --nginx; the certificate
sudo install -m 644 /etc/shri/shri-state/host-nginx/dep.shri-ai.org.conf /etc/nginx/sites-available/dep.shri-ai.org
sudo ln -s /etc/nginx/sites-available/dep.shri-ai.org /etc/nginx/sites-enabled/
sudo nginx -t && sudo systemctl reload nginx
```

If certbot needs the port-80 block first, install the site file, reload, run certbot, then reload again. **Nothing else on the server changes:** the other sites' files aren't touched.

**The host's access log for our paths** goes to `/var/log/nginx/shri-deploy.access.log` (the project's name), with the path only and never a query string, as our own edge logs: sign-in codes, download tokens (D105) and Keycloak's one-time links stay out of it. `log-format.conf` defines that format once at http level (`conf.d`), because the path mode's file sits inside the host's own server block, where a format can't be defined. Install it before the site file, or `nginx -t` fails with an unknown log format. On a host set up before this, run `host-nginx` again and repeat the install lines.

**A path (`shri-ai.org/dep`):**

```bash
sudo install -D -m 644 /etc/shri/shri-state/host-nginx/upstream.crt /etc/nginx/shri/shri-deploy-upstream.crt
sudo install -m 644 /etc/shri/shri-state/host-nginx/log-format.conf /etc/nginx/conf.d/shri-log-format.conf
sudo install -D -m 644 /etc/shri/shri-state/host-nginx/shri-ai.org-dep.locations.conf /etc/nginx/shri/shri-ai.org-dep.locations.conf
sudo nano /etc/nginx/sites-available/shri-ai.org
#   inside the server block with "listen 443 ssl" (never the port 80 one), add:
#       include /etc/nginx/shri/shri-ai.org-dep.locations.conf;
sudo nginx -t && sudo systemctl reload nginx
```

Then `deploy.sh check` also checks the public address: TLS with the real certificate, `/health`, sign-in through to Keycloak's page, the headers and the refusal of `X-Dev-User`.

### Why the subdomain is recommended: the limits of a path under the company's host

Under `shri-ai.org/dep` we share an **origin** with the company website and everything else on `shri-ai.org`:
- **Cookies:** a `__Host-` cookie must have `Path=/`, so it would be sent to every page of `shri-ai.org`. Under a path, core uses `__Secure-` cookies with `Path=/dep` instead (`core/cookies.py`). They are HttpOnly, Secure and SameSite, but a path is no security boundary: any script running on `shri-ai.org` (the company site, a widget, a compromised plugin) is the same origin as us, and can read our pages and call our API with the user's cookies.
- **CSP:** `'self'` means all of `shri-ai.org`, so our policy also allows scripts and requests anywhere on the company's site.
- **HSTS** is the host's, for all of `shri-ai.org`; we can't pin our part on its own.
- **The screens' API calls must use the base path.** The shared API client (`frontend/src/api/client.ts`, `API_BASE = '/api/v1'`) calls the site root, so under `/dep` it would reach the company site. That needs a change in Minalini's code first (the base path from the build); until then, path mode serves the screens but they can't reach the API.

`dep.shri-ai.org` is its own origin: `__Host-` cookies, our own CSP and HSTS, and no change in the screens. Use the path only if a subdomain is impossible.

### The screens' paths (both modes)

| Path (after the base path) | App |
|---|---|
| `/` | The front office (`frontend/front-office`, `BASE_PATH`) |
| `/clinician/` | The doctors' portal (`frontend/doctors-portal`, `PORTAL_BASE`) |
| `/portal/` | The patient portal (the root app's `npm run build:portal`, `vite.portal.config.ts`; base fixed at `/portal/`, so on a host of its own only) |
| `/api/v1/`, `/kc/`, `/health`, `/hooks/` | The API, Keycloak, health and partner callbacks, as before |
| `/source.tar.gz` | The running release's source (AGPL-3.0 §13; D76, D87), linked from every app's Source code entry |

**The source offer.** `up` writes `shri-state/source/source.tar.gz` from the commit it deploys, with only the committed files, under `shri-health/`. It's archived from the commit's tree, so the archive doesn't name the commit (Q31). The edge serves it read-only at `/source.tar.gz` with its usual security headers, rate-limited per address (6 a minute, burst 3). It adds about 14 MB to the state directory. The screens link to it at the host's root, so with a base path (`shri-ai.org/dep`) the link reaches the company's host, not ours. That is one more reason for the subdomain.

## Deploy

```bash
git fetch && git checkout <commit>      # what to deploy; the checkout must be clean
infra/deploy/deploy.sh up /etc/shri/deploy.env
```

In order:
1. Writes the commit's source for `/source.tar.gz`, pulls the third-party images (pinned by digest) and builds ours from the commit.
2. Starts PostgreSQL and OpenBao. On the first run it initialises OpenBao and stores its key; then it unseals it and sets up Transit with the API's narrow token.
3. Starts the rest.
4. Runs the migrations as `shri_migrator` (the extensions first, as the master user).
5. With `SHRI_DEMO=true`:
   - puts the demo accounts back with their fixed IDs (`infra/keycloak/reset-demo-users.sh`), keeping the authenticators presenters already set up;
   - loads the demo data (`python -m app.db.seed demo`, with `SEED_ALLOW_STAGING=1`: the seed refuses staging otherwise).
6. Runs the health check, below.

`deploy.sh check FILE` runs the health check alone; `deploy.sh down FILE` stops the stack and keeps its volumes. After a reboot, run `up` again: it unseals OpenBao.

**Rolling back past the mobile-number sign-in (D147 (2)).** Patient realm changes stay when a release is rolled back. An older Keycloak image has no mobile-number form, so a realm that names it would let no patient sign in. Before checking out the older commit, put Keycloak's own form back from the current checkout, then roll back as usual:

```bash
set -a; . /etc/shri/deploy.env; set +a   # the same values deploy.sh reads; nothing is printed
MOBILE_SIGN_IN=off KC_URL="http://127.0.0.1:${SHRI_KC_ADMIN_PORT:-8081}/kc" KC_ADMIN="$KEYCLOAK_ADMIN" \
  KC_ADMIN_PASSWORD="$KEYCLOAK_ADMIN_PASSWORD" PUBLIC_URL="$SHRI_PUBLIC_URL" \
  python3 -I infra/keycloak/sync-client-urls.py
```

The `mobile_number` attribute stays, and an older Keycloak ignores it. The next `up` of a release with the form turns it back on.

### The health check

Run by `up` and `check`. It passes only if all of these hold:
- `/health` answers `{"status":"ok"}`;
- `/source.tar.gz` is this release's archive, on our edge and, with no base path, at the public address;
- the API's internal `/ready` passes (database, OpenBao, the operations map);
- both realms publish their issuer at the public URL;
- staff sign-in starts at Keycloak;
- the admin console is **not** reachable on the public host;
- a request with `X-Dev-User` is refused (401);
- patient sign-in answers 503 when `SHRI_PATIENT_SIGN_IN` is not `true`; when it is, sign-in starts at the patient realm's public address, comes back to the portal callback with the patient login cookie on this mode's path, and Keycloak shows its sign-in page;
- a download URL's token never reaches Nginx's log (a probe request, then the last two minutes of the log).
- `/` serves the screens, a screen route gets the same page, and the page carries the security headers (CSP, frame denial, HSTS, `no-store`).
- nothing of ours listens beyond `127.0.0.1` except our edge on a host of our own; on a demo host Mailpit publishes only its UI on `127.0.0.1:SHRI_MAILPIT_UI_PORT`, which refuses requests without the `demo-admin` password (401) and accepts it; on any other host Mailpit isn't running.

## Demo reset (between rehearsals)

```bash
infra/deploy/deploy.sh reset /etc/shri/deploy.env
```

This puts the demo host back to the demo data, synthetic patients only (plan §8). It runs only with `SHRI_DEMO=true`, and asks you to type the hostname first. Without a terminal, set `RESET_CONFIRM` to the hostname.

In order:
1. Stops the API and the worker.
2. Drops the application database and creates it again empty, as the master user (`postgres/recreate-database.sql`): UTF-8 with the builtin C.UTF-8 locale (D33), owned by `shri_migrator`, `CONNECT` for the service roles only. The service roles belong to the server, so they and their passwords stay. It refuses `postgres`, the templates and `keycloak`.
3. Adds the extensions, as the master user.
4. Runs `python -m app.db.seed reset` as `shri_migrator` (Anand's half): the migrations to head, then the demo data, booked on `SHRI_DEMO_DAY` (empty: the day of the reset). It refuses a database that already has tables.
   Then loads the diagnosis and drug codes (`python -m app.db.terminology all`, as `shri_migrator`): the pinned ICD-10-CM and RxNorm releases, checked by SHA-256. LOINC 2.83 loads too when `Loinc_2.83.zip` is in the `$PROJECT-terminology` volume (`/terminology/Loinc_2.83.zip`; copied there once by hand, never downloaded; checked by MD5 and SHA-256). The downloads are kept in the `shri-terminology` volume, so a host fetches each release once.
5. Puts the demo accounts back (`infra/keycloak/reset-demo-users.sh`): enabled again, with the authenticators they already have.
6. Starts the API and the worker, and runs the health check.

Everyone is signed out, because sessions live in the database. Keycloak's database, OpenBao's keys and the stored files stay. Files from earlier runs remain in the object store, unreferenced; they're synthetic. Steps 2 to 4 take about 10 seconds, and the codes about 35 more (plus the first download on a new host).

## Secrets the API reads at startup (the Claude API key)

The API reads one OpenBao KV secret at startup, `secret/shri-health/api`, with its own narrow token (read that path only). The Claude API key goes there, never into the settings file, the repository, a chat or a message:

```bash
sh infra/deploy/openbao/set-secret.sh <settings file> CLAUDE_API_KEY
```

1. Run it yourself, on the server, in your own terminal (not through an assistant).
2. Paste the key when asked; nothing shows. The script stores it and prints only its length.
3. Run `deploy.sh up` again so the API reads it.

**Fictional data only** while the AI calls go to the Claude API: there is no BAA with Anthropic yet. Use a key made for this server, with a spending limit, and delete it in the Anthropic console if it may have leaked; then store the new one the same way. Anyone with OpenBao's root token (`openbao.env`) or root on the server can read it, so keep server access to the developers.

## Email from the worker (Brevo for the team, Mailpit for everyone else)

The partner worker sends the API's email (portal invitations, later others) through the outbox (D25; `backend/app/integration/mail.py`). **Demo hosts only:** with `SHRI_DEMO=false`, or in production, it sends none.

- **Who gets real mail:** only the addresses in `SHRI_EMAIL_TEAM_ALLOWLIST` (the team's own, comma-separated), through Brevo's transactional API, from `SHRI_EMAIL_FROM_ADDRESS` (a sender Brevo has verified). **Every other address**, including every fictional patient, goes to Mailpit (below) and never leaves the server. An empty allowlist sends everything to Mailpit. CI and development have no allowlist and no key.
- **Brevo's key** is `BREVO_API_KEY` in OpenBao, stored as for the Claude key, never in the settings file:

  ```bash
  sh infra/deploy/openbao/set-secret.sh <settings file> BREVO_API_KEY
  ```

  The worker reads it at startup with its own OpenBao token, which can only read `secret/shri-health/api` (no Transit, so it can't decrypt fields or files). `deploy.sh` makes that token in `SHRI_STATE_DIR/openbao-worker-token` (mode 600). An environment variable named `BREVO_API_KEY` is ignored, so the key can't come from anywhere but OpenBao.
- **Its one way out** is the egress proxy, which allows only `api.anthropic.com` and `api.brevo.com`, by name, never decrypted (`egress/nginx.conf`).
- **Never logged:** the key, the addresses, the subjects and the text. The worker logs only the message ID, where it went (`brevo` or `mailpit`) and a short error code.
- **Before real patients:** a provider that signs a BAA (Q15) replaces Brevo, as configuration only. Brevo's free plan signs none.
- **Keycloak's own emails don't use Brevo:** password resets, "Forgot password?" approvals and any other Keycloak action email go through Keycloak's own SMTP setting, which `deploy.sh` points at Mailpit on a demo host (below). They never reach a real inbox. This is deliberate: Keycloak can't send through Brevo's API (only SMTP); the worker's allowlist and outbox audit don't apply to its mail; and Brevo's SMTP key would have to sit in Keycloak's realm settings, outside OpenBao. Only the worker's outbox email can reach the team's real addresses.

## The scheduled purges (hourly, as shri_maintenance)

Expired sessions, idempotency records, live-event rows and finished operations (0005), and uploads that never became clean (0014; expired My records exports once 0032 lands) are removed by an hourly one-shot job, `deploy.sh maintain`. It runs `python -m app.modules.files.purge`, then `python -m app.core.maintenance`, in one container from the API's image, as `shri_maintenance`. That role may only run the purge functions and sees no table (D23). Its login comes from the settings file and travels in the environment, never on a command line. The job logs only table names, counts and file IDs.

Install the timer once, as the user that runs `deploy.sh` (no sudo):

```bash
infra/deploy/deploy.sh maintenance-timer /etc/shri/deploy.env   # writes SHRI_STATE_DIR/systemd/
mkdir -p ~/.config/systemd/user
cp /etc/shri/shri-state/systemd/shri-deploy-maintenance.* ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now shri-deploy-maintenance.timer
loginctl enable-linger "$USER"   # so the timer runs while nobody is signed in
```

Run it by hand with `deploy.sh maintain /etc/shri/deploy.env`; see when it last ran with `systemctl --user list-timers`.

## The upload scanner

`deploy.sh check` (and so every `up`) asks clamd, from the API's container and on the API's own `CLAMD_ADDRESS`, for `PING` and `VERSION`. It fails unless clamd answers `PONG` and names a signature database. Without a scanner no upload can become clean. clamd loads its signatures for a minute or two after a start, so the check waits up to 3 minutes.

## The DICOM store (Orthanc)

Orthanc (D132) holds the imaging studies that the viewer reads through the API's DICOMweb proxy. Browsers never reach it.
- **Credentials:** the API's one Orthanc user is `shri-api`. `deploy.sh` makes its password once in the state dir (`orthanc-password`, mode 600) and gives it to Orthanc and the API only, as for the database roles and the lab hook secret. It's never printed. To rotate it, delete the file and run `up`.
- **Configuration:** `infra/compose/orthanc/orthanc.json` is passed on the command line, so the image's `ORTHANC__*` variables and its default plugins are ignored. Only DICOMweb is loaded, under `/dicom-web/`. Authentication is on, the DICOM port, Lua and file-system writes are off, and patient names stay out of Orthanc's own log.
- **Data and backups:** the `orthanc` volume, on the host's encrypted disk. On a demo host every study is a de-identified open-archive image (D131) that the seed loader can load again, so none needs a separate backup. A backup of imported studies comes with Q25's recovery targets, before any real patient's images.

## Video visits (Jitsi and coturn; D134)

Off by default. With `SHRI_VIDEO=true`, `SHRI_VIDEO_PUBLIC_IP` (the host's public IPv4 address) and `SHRI_VIDEO_PORT` (default 8443), `deploy.sh up` starts our own Jitsi (web, prosody, jicofo, jvb) and coturn. It never uses the public meet.jit.si.

- **Secrets:** the Jitsi token key (`VIDEO_APP_SECRET`), coturn's shared secret (`JITSI_TURN_SECRET`) and Jitsi's two internal passwords are generated once into OpenBao (`secret/shri-health/api`) and read from there on every start. They are never in the settings file, which refuses them. coturn gives out short-lived credentials made from the shared secret, never a fixed password.
- **Rooms:** only with a 2-minute token from the API; room names are random and carry nothing about the patient. Join links hold the token in the query, so the video edge logs nothing.
- **Ports:** Jitsi's web client on `https://<hostname>:SHRI_VIDEO_PORT`; media on `SHRI_VIDEO_MEDIA_PORT`/udp (default 10000); TURN 3478 (only with `SHRI_VIDEO_TURN=true`; off by default, no coturn runs) udp and tcp; coturn's relay range 49160-49200/udp. Open them in the security group (`infra/terraform/test-server`: `enable_video` for the media port, `enable_turn` for TURN, and `jitsi_behind_nginx = false` for 8443 where Nginx doesn't serve Jitsi). Relaying to private and loopback addresses is refused.
- **A hostname of its own** (`SHRI_VIDEO_HOSTNAME`, for example `meet.shri-ai.org`; behind a host's Nginx only): Jitsi is served on 443 of that name instead of `SHRI_VIDEO_PORT`. `deploy.sh host-nginx` writes `<state>/host-nginx/<name>.conf`; install it in sites-available and sites-enabled in place of any other site with that `server_name`, with the name's own certificate (`HOST_VIDEO_TLS_CERT`/`HOST_VIDEO_TLS_KEY`, default Let's Encrypt's). The patient portal and the doctors' portal allow Jitsi's script and frame from that origin only (CSP).
- **Behind a host's Nginx** (`SHRI_SITE_URL`, a host of its own): our video edge listens on `127.0.0.1:SHRI_VIDEO_LOCAL_PORT` (default 9444), and `deploy.sh host-nginx` also writes `<hostname>.video.conf` for the public port. Install it like the site file. A path under a shared host isn't supported.
- **Disk and memory:** the five images are about 0.92 GB to download (about 2.5 GB on disk). The limits add up to 2.5 GB of memory (jvb 1 GB, jicofo 768 MB, the others 256 MB each).

## Mailpit (demo hosts only)

On a demo host, the mail Keycloak sends (password reset, for the screens' password help) must be seen by the presenter but must never reach a real mailbox. Mailpit (`axllent/mailpit`, MIT, pinned by digest in `.github/licences/allowed.json`) catches it and shows it in a web UI. **Production never runs it.**

- **Demo only:** it is the compose profile `mailpit`, which `deploy.sh` switches on (`COMPOSE_PROFILES`) only with `SHRI_DEMO=true`. `deploy.sh` refuses `SHRI_DEMO=true` with `SHRI_ENVIRONMENT=production`, and refuses a `COMPOSE_PROFILES` set by the settings file or the shell. On a host that stops being a demo host, `up` removes the container, and `check` fails if one still runs.
- **Mail in, never out:** SMTP on `mailpit:1025` inside the compose networks only (Keycloak and the worker); no SMTP port is published, and Mailpit relays nothing. On every `up`, `infra/keycloak/sync-client-urls.py` sets both realms' outgoing mail to it (no TLS, no authentication, from `no-reply@SHRI_HOSTNAME`), only on a demo host. Messages are kept in memory (`/tmp`), at most 500, and are gone at every restart.
- **The screens' password help** (`VITE_FEATURE_PASSWORD_HELP`) is built `on` only with `SHRI_DEMO=true`, `off` everywhere else.
- **Web UI:** on this host's loopback only, `127.0.0.1:SHRI_MAILPIT_UI_PORT` (8025), under `/mail/` (the base path first in path mode). `check` fails if Mailpit publishes anything else, or if its UI answers without the password.
- **The credential:** user `demo-admin`, a random password made by `deploy.sh init-env` (or by `up` on a demo host whose state dir has none) in `SHRI_STATE_DIR/mailpit/ui-password`, with its hash in `ui.htpasswd` next to it, both mode 600. It is never printed and never in the settings file, the repository, GitHub or a chat. Read it on the server: `cat /etc/shri/shri-state/mailpit/ui-password`. To change it, delete both files and run `up` (and `host-nginx`) again.

**Opening it:**
- **Behind a shared host's Nginx** (`SHRI_SITE_URL`): `deploy.sh host-nginx` adds a `/mail/` location for it to the site file on a demo host, and writes the hash as `host-nginx/mail.htpasswd`. The host's Nginx asks for the `demo-admin` password (and Mailpit checks it again), sends `Cache-Control: no-store` and `X-Robots-Tag: noindex`, and proxies to `127.0.0.1:8025`. Install the hash once, with the site file:

  ```bash
  sudo install -D -m 640 -o root -g www-data /etc/shri/shri-state/host-nginx/mail.htpasswd /etc/nginx/shri/shri-deploy-mail.htpasswd
  ```

  Then open `https://dep.shri-ai.org/mail/`. It is the host's Nginx rather than our edge because only the host's Nginx can reach Mailpit's port on `127.0.0.1`, and our edge serves every demo and non-demo host alike.
- **A host of our own** (the laptop): no public path. Open `http://127.0.0.1:8025/mail/` on the laptop, or over an SSH tunnel (`ssh -L 8025:127.0.0.1:8025 …`), as for Keycloak's admin console.

## Restore drill

```bash
infra/deploy/restore.sh --check /etc/shri/deploy.env            # the newest backup
infra/deploy/restore.sh --check /etc/shri/deploy.env FILE.dump  # or this one
```

Restores a backup of the application database into a throwaway database (`shri_restore_check_<time>`), runs `server_check` against it (the Alembic head, pgvector, forced row security on every clinic table, C.UTF-8, no role bypassing row security, the patient count: set `SERVER_CHECK_PATIENTS` to the count the backup should hold), then drops it, whatever happened. **The live database is never touched.** It uses Anand's `restore_db.sh` and `server_check` (`backend/app/db/tools`). Backups are `backup_db.sh` dumps in `SHRI_BACKUP_DIR` (default `SHRI_STATE_DIR/backups`); with none, it says so and stops. A backup from an older release fails on the Alembic head, by design: restore drills check what this release would run on.

## Admin access

- **SSH:** only from `admin_cidr` (OpenTofu, below), with the administrator's key.
- **Keycloak's admin console** (for example, disabling a user, D101): through an SSH tunnel.

  ```bash
  ssh -L 8081:127.0.0.1:8081 ubuntu@<host>
  ```

  Then open `http://127.0.0.1:8081/kc/admin/`. The admin password is `KEYCLOAK_ADMIN_PASSWORD` in the settings file.

## Laptop fallback (the demo, if the test server is unreachable)

The same commit, a settings file with `SHRI_HOSTNAME=shri.localhost`, `SHRI_HTTPS_PORT=9443`, `TLS_MODE=self-signed` and `SHRI_DEMO=true`, then `deploy.sh up`.
- Browsers resolve `*.localhost` to the laptop itself.
- Trust `SHRI_STATE_DIR/tls/server.crt` in the browser, or accept the warning once.
- Rehearse it on the laptop before 18 November.

## The EC2 instance (OpenTofu, plan only)

`infra/terraform/test-server/` describes one instance in `us-east-1`:
- Ubuntu 24.04;
- an encrypted gp3 disk;
- IMDSv2 only;
- a security group with 443 from anywhere and 22 from `admin_cidr` only;
- with `enable_video = true` (off by default; video visits, D134): 10000/udp for Jitsi's media, in and out. Jitsi's web client is served on 443 through the host's Nginx; 8443/tcp (`SHRI_VIDEO_PORT`) opens only with `jitsi_behind_nginx = false`. Our TURN server's ports (3478 udp and tcp, coturn's relay range 49160-49200/udp) open only with `enable_turn = true` as well, off by default. Never a public meet.jit.si.

It has its own state key. **Plan only; nobody applies it until the team decides to create the server.**

```bash
cd infra/terraform/test-server
tofu init -backend-config="bucket=<state bucket>" -backend-config="key=test-server/terraform.tfstate" -backend-config="region=us-east-1"
tofu plan -var admin_cidr=<your address>/32 -var ssh_public_key="$(cat ~/.ssh/id_ed25519.pub)"
```

CI checks it without an account: `tofu validate` and `tofu test` against a mock provider (`.github/workflows/terraform.yml`).

## Known limits (follow-ups)

- **No frontend yet:** `/` answers 404. After sign-in, the browser lands on that 404 until the screens are served.
- **File upload links** (`FILE_STORE_PUBLIC_URL`) point at SeaweedFS's S3 port, which isn't published here. Uploads that use them need an Nginx route first (Anand's file service).
- **OpenBao's root token is kept** in `openbao.env`, so a later deploy can create the API's Transit token again when it expires (32 days). Production gets a managed unseal (AWS KMS) and no root token at rest (Q25).
- **No backups:** synthetic data only. `docker compose down -v` (or a new instance) starts clean.
