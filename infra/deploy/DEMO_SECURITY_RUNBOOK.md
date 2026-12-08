# Demo security runbook (the demo host)

Three security moments to show on the demo host, each with what the audience should see, and how to roll back if something goes wrong. Synthetic data only (D12, D112): every account and patient here is fictional. Take a backup immediately before every deploy (`backend/app/db/tools/backup_db.sh`, run as its header shows) and keep that dump's name: it is the only way back once the release's migrations have run. Run `deploy.sh check` after the deploy; every step below assumes it passed.

The demo accounts are Keycloak's (`infra/keycloak/reset-demo-users.sh`); their password comes from the settings file (`DEMO_PASSWORD`), never from this page.

## 1. Role limits: each role sees only its own work

**Show:** the same chart from three roles.

| Step | Account | Expected |
|---|---|---|
| Open a patient's visit notes | `demo.frontdesk` | Not offered on the front office. If called directly, the API answers `403 permission-denied` and writes an `access-denied` audit row (`security`). |
| Sign and send a prescription | `demo.ma` | The MA can record vitals, allergies and the medications a patient reports, but can't sign a prescription: `403 permission-denied` (D110, MD and APP only). |
| Search patients by history (once #549 is mounted) | `demo.frontdesk` | Refused: `patients:history-search` and the per-role switch are for MD, APP, RN and MA only (D125); `403 permission-denied`, audited. |
| The same search, the 31st time in an hour | `demo.doctor` | `429 rate-limited` with `Retry-After` (D125: 30 an hour per user). |

**Where to look:** every refusal is an `access-denied` row in the audit trail with the user, the time and the request ID, never the search terms (the admin area's audit view shows them to `demo.admin` once #477 is merged).

## 2. Break-glass with a reason (D37, D53)

**Show:** a restricted chart opened only with a stated reason, and the trail it leaves.

1. As `demo.doctor`, open the seed's restricted chart (patient 6). **Expected:** the chart doesn't open; the screen asks for a reason (`403 break-glass-required`). Nothing of the chart is shown, and search shows only the summary fields with `restricted`.
2. Choose a reason: `emergency-care`, `continuity-of-care`, `patient-request`, or `other` with a written reason (up to 500 characters). **Expected:** a grant for this user and this patient, valid for 4 hours; the chart opens.
3. In the audit trail (the admin area's audit view once #477 is merged): **expected** one `break-glass` row with the reason code (and text for `other`), then a row for every read of the chart while the grant lasts.

Without a grant or care-team membership, the after-visit summary of that chart is refused too (D109); check-in, check-out and declining a follow-up still work without it (D107).

## 3. Disable a user and end their sessions at once (D94, D101)

**Show:** an account switched off in Keycloak loses access immediately, not at its timeout.

1. Sign in as `demo.ma` in one browser and keep a chart open.
2. In Keycloak's admin console (SSH tunnel, README "Admin access"), realm `shri-staff`: **Users → demo.ma → Enabled: off**, then **Sessions → Sign out**.
3. **Expected:** Keycloak calls our back-channel logout (`/hooks/keycloak/backchannel-logout`); the user's sessions end with an audit row each. The next click in `demo.ma`'s browser goes to the sign-in page, and signing in again is refused.
4. **Put it back:** **Enabled: on** in the console (or run `deploy.sh reset`, which enables the demo accounts again with the authenticators they already have).

## Rollback

| Problem | Do |
|---|---|
| A step misbehaves mid-demo | Move on to the next moment; don't debug live. Every step is read-only or reversible (a break-glass grant expires on its own after 4 hours). |
| The demo data is in a bad state | `infra/deploy/deploy.sh reset /etc/shri/deploy.env` (type the hostname when asked): the demo data and accounts come back, everyone is signed out. |
| The new release is broken | The release's migrations have already changed the database, so the previous commit alone won't start (Alembic: "Can't locate revision"). Restore the backup taken before the deploy, then deploy the previous release: (1) stop what uses the database: `$DC stop api integration-worker` (`$DC` as in `backup_db.sh`'s header); (2) `RESTORE_CONFIRM="$POSTGRES_DB" backend/app/db/tools/restore_db.sh -U "$POSTGRES_USER" <that dump> "$POSTGRES_DB"`, with `PSQL` and `PG_RESTORE` set as its header says; (3) `git checkout <previous commit>`, then `infra/deploy/deploy.sh up /etc/shri/deploy.env`, then `infra/deploy/deploy.sh check /etc/shri/deploy.env` (it confirms the API's build stamp names that commit). `alembic downgrade` is not the rollback: some downgrades refuse while their rows exist. |
| A user stays disabled | Keycloak console: **Enabled: on**, or `deploy.sh reset`. |
| The demo host is unreachable | The laptop fallback in the README ("Laptop fallback"): the same commit with `SHRI_DEMO=true`. |

Nothing here changes production: the demo host runs with `SHRI_DEMO=true`, which `deploy.sh` refuses in production.
