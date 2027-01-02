#!/usr/bin/env bash
# The manual deploy for one Linux host with Docker (infra/deploy/README.md). Synthetic data only.
#
#   infra/deploy/deploy.sh init-env /etc/shri/deploy.env   # once: a new settings file, random secrets
#   infra/deploy/deploy.sh up       /etc/shri/deploy.env   # build, start, migrate, demo reset, check
#   infra/deploy/deploy.sh check    /etc/shri/deploy.env   # the health check only
#   infra/deploy/deploy.sh reset    /etc/shri/deploy.env   # demo only: erase the database, back to the demo data
#   infra/deploy/deploy.sh down     /etc/shri/deploy.env   # stop (volumes, and so the data, stay)
#   infra/deploy/deploy.sh host-nginx /etc/shri/deploy.env # behind a shared host's Nginx: its site file
#
# The settings file holds every secret: it must be mode 600 and outside the repository. Secrets
# never go on a command line (where `ps` shows them) and are never printed: they reach compose
# through --env-file, OpenBao and the seed through stdin or the container environment.
# `up` deploys the commit that is checked out; the images are built from it and tagged with it.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/../.." && pwd)"
DEPLOY="$REPO/infra/deploy"
# The compose project (SHRI_PROJECT, default shri-deploy): every container, network and volume
# deploy.sh touches carries it, so on a shared host nothing else is ever stopped or changed.
PROJECT=shri-deploy

die() { echo "deploy: $*" >&2; exit 1; }
say() { echo "== $*"; }

compose_cmd() {
    if docker compose version >/dev/null 2>&1; then echo "docker compose"
    elif command -v docker-compose >/dev/null 2>&1; then echo "docker-compose"
    else die "Docker Compose v2 or later is needed (README: host setup)"; fi
}

secret() { openssl rand -hex "${1:-32}"; }

# Mailpit's web UI credential (demo hosts): user demo-admin, a random password in
# DIR/mailpit/ui-password and its htpasswd line (apr1, read by Mailpit and by the host's Nginx) in
# DIR/mailpit/ui.htpasswd, both mode 600. Kept when they exist. The password never reaches a
# command line (openssl reads it on stdin) and is never printed.
mailpit_credential() {
    local dir="$1/mailpit" password
    [ -s "$dir/ui-password" ] && [ -s "$dir/ui.htpasswd" ] && return 0
    (
        umask 077
        mkdir -p "$dir"
        password="$(secret 24)"
        printf '%s\n' "$password" >"$dir/ui-password"
        printf 'demo-admin:%s\n' "$(printf '%s\n' "$password" | openssl passwd -apr1 -stdin)" >"$dir/ui.htpasswd"
    )
    chmod 700 "$dir"
    chmod 600 "$dir/ui-password" "$dir/ui.htpasswd"
    grep -q '^demo-admin:\$apr1\$' "$dir/ui.htpasswd" || die "could not write Mailpit's credential in $dir"
}

# The worker's email (integration/mail.py), demo hosts only: SHRI_EMAIL_TEAM_ALLOWLIST (the team's
# own addresses, comma-separated) go out through Brevo, from SHRI_EMAIL_FROM_ADDRESS; everyone else
# to Mailpit. Elsewhere all three are empty, so the worker sends no email. Brevo's key is never in
# the settings file: it is BREVO_API_KEY in OpenBao (README, set-secret.sh).
email_settings() {
    local address='[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+'
    SHRI_WORKER_EMAIL_TEAM_ALLOWLIST="" SHRI_WORKER_EMAIL_FROM_ADDRESS="" SHRI_WORKER_MAILPIT_SMTP_HOST=""
    if [ "${SHRI_DEMO:-false}" = true ]; then
        SHRI_WORKER_MAILPIT_SMTP_HOST=mailpit
        if [ -n "${SHRI_EMAIL_TEAM_ALLOWLIST:-}" ]; then
            [[ "$SHRI_EMAIL_TEAM_ALLOWLIST" =~ ^$address(,$address)*$ ]] \
                || die "SHRI_EMAIL_TEAM_ALLOWLIST is email addresses separated by commas (no spaces)"
            [[ "${SHRI_EMAIL_FROM_ADDRESS:-}" =~ ^$address$ ]] \
                || die "SHRI_EMAIL_TEAM_ALLOWLIST needs SHRI_EMAIL_FROM_ADDRESS (a sender Brevo has verified)"
            SHRI_WORKER_EMAIL_TEAM_ALLOWLIST="$SHRI_EMAIL_TEAM_ALLOWLIST"
            SHRI_WORKER_EMAIL_FROM_ADDRESS="$SHRI_EMAIL_FROM_ADDRESS"
        fi
    elif [ -n "${SHRI_EMAIL_TEAM_ALLOWLIST:-}" ]; then
        die "SHRI_EMAIL_TEAM_ALLOWLIST needs SHRI_DEMO=true (Brevo signs no BAA; never with real patients)"
    fi
    export SHRI_WORKER_EMAIL_TEAM_ALLOWLIST SHRI_WORKER_EMAIL_FROM_ADDRESS SHRI_WORKER_MAILPIT_SMTP_HOST
}

init_env() {
    local file="$1"
    [ -e "$file" ] && die "$file exists; edit it instead"
    case "$(cd "$(dirname "$file")" && pwd)/" in "$REPO"/*) die "keep the settings file outside the repository";; esac
    umask 077
    cat >"$file" <<EOF
# Shri Health test-server settings (infra/deploy/README.md). Mode 600; never commit or share it.
# The host as browsers reach it, and its public HTTPS port.
SHRI_HOSTNAME=shri.localhost
SHRI_HTTPS_PORT=443
# Behind a shared host's own Nginx (README "Two ways to serve it"), set the one public address
# instead, a host of its own or a path: https://dep.shri-ai.org or https://shri-ai.org/dep.
# Then SHRI_HOSTNAME comes from it, SHRI_HTTPS_PORT is our local port on 127.0.0.1 (e.g. 9443),
# and every port is bound to 127.0.0.1. Leave it empty on a host of our own.
SHRI_SITE_URL=
# A unique compose project name, and two free /24s for its networks (first three numbers).
SHRI_PROJECT=shri-deploy
SHRI_NET_A=172.31.250
SHRI_NET_B=172.31.251
# staging for the test server. production is refused with SHRI_DEMO=true.
SHRI_ENVIRONMENT=staging
# true: the simulated payer and pharmacy, the demo accounts and the demo data (D95).
SHRI_DEMO=false
# true: real patient sign-in (the patient realm) on this server. Only with SHRI_DEMO=true, so only
# fictional patients, until the pilot gates are done (Q33's bot check and the shared rate limiter).
SHRI_PATIENT_SIGN_IN=false
# true: demo sign-in is the username and password alone, no authenticator code (both realms, on
# this server only). Only with SHRI_DEMO=true; every other environment requires the code (D85).
SHRI_DEMO_SKIP_AUTH_CODE=false
# true: the screens are built with the AI features shown (Draft with AI, chart summary, assistant,
# morning brief, differentials; the VITE_FEATURE_AI_* flags, read at build time). Only with
# SHRI_DEMO=true. Each feature still needs its per-clinic switch and the Claude key (D116, D12).
SHRI_DEMO_AI_SCREENS=false
# true: the patient portal's demo sign-in, mobile number + date of birth with no code or password
# (D121; patients without a portal account). Only with SHRI_DEMO=true; the API refuses it otherwise.
SHRI_DEMO_SIGN_IN=false
# The worker's email (demo hosts only): these team addresses (comma-separated, no spaces) get real
# mail through Brevo, from SHRI_EMAIL_FROM_ADDRESS (a sender Brevo has verified); every other
# address goes to Mailpit. Empty: all mail goes to Mailpit. Brevo's key is BREVO_API_KEY in OpenBao
# (README), never here.
SHRI_EMAIL_TEAM_ALLOWLIST=
SHRI_EMAIL_FROM_ADDRESS=
# Leave empty: the demo patients are then booked on the day the seed runs, in the clinic's time
# zone (San Jose), so every rehearsal has a full day, and the reset on 20 Nov after 13:30 IST gives
# the demo day. A date (YYYY-MM-DD, seed/demo.py) only to rehearse a particular day; never left
# set, or later rehearsals get an empty list. Only with SHRI_DEMO=true; passed to the seed only
# when set.
SHRI_DEMO_DAY=
# Demo hosts only (D131): the host folder with the demo's medical images and their manifest.json,
# copied there by hand, never through git (the repository is public). Mounted read-only into the
# seed's runs only (never the running API) as /seed-images, with SEED_IMAGES_DIR pointing at it.
# An absolute path, e.g. /etc/shri/seed-images; empty: the seed's own default.
SHRI_SEED_IMAGES=
# Demo hosts only (D131, D133): the host folder with the imaging-AI demo cases (imaging-ai-cases/,
# with its manifest.json), copied there by hand, never through git. Mounted read-only into the
# seed's runs only (never the running API) as /seed-cases, with SEED_CASES_DIR pointing at it; the
# seed stores the studies in Orthanc through the API's own ORTHANC_URL. Empty: no cases.
SHRI_SEED_CASES=
# true: build and run shri-imaging-ai, the stroke CT models (D133, research use only): CPU only,
# no network, a few GB of image. Only with SHRI_DEMO=true (demo and research cases only).
SHRI_IMAGING_AI=false
# The time limit of one stroke CT job, in seconds (60 to 7200). 600 for the live demo; longer only
# while computing results ahead of time (D133 rule 5), then back to 600.
SHRI_IMAGING_AI_TIMEOUT_S=600
# true: video visits on our own Jitsi with coturn (D134; never the public meet.jit.si). Needs
# SHRI_VIDEO_PUBLIC_IP and the video ports open (infra/terraform test-server enable_video). Its
# four secrets are generated into OpenBao by deploy.sh, never written here.
SHRI_VIDEO=false
# The host's public IPv4 address, which media and TURN advertise (SHRI_VIDEO=true only).
SHRI_VIDEO_PUBLIC_IP=
# The public TLS port of Jitsi's web client on this hostname (SHRI_VIDEO=true only).
SHRI_VIDEO_PORT=8443
# The UDP media port of our video bridge (SHRI_VIDEO=true only): published on the host and opened
# in the firewall. Change it only when the host already uses 10000/udp.
SHRI_VIDEO_MEDIA_PORT=10000
# A hostname of its own for Jitsi's web client, served on 443 by the host's Nginx (for example
# meet.example.org; behind a host's Nginx only). Empty: this hostname on SHRI_VIDEO_PORT.
# deploy.sh host-nginx writes its site file; the certificate is the host's (HOST_VIDEO_TLS_CERT).
SHRI_VIDEO_HOSTNAME=
# true: our TURN server (coturn) runs and Jitsi offers it, for networks that block UDP; needs
# 3478 udp/tcp and 49160-49200/udp open. false: no coturn; media goes straight to the bridge.
SHRI_VIDEO_TURN=false
# self-signed (a local hostname) or provided (TLS_CERT_FILE and TLS_KEY_FILE, the real certificate).
TLS_MODE=self-signed
TLS_CERT_FILE=
TLS_KEY_FILE=
# Where deploy.sh keeps OpenBao's unseal key and root token and the self-signed certificate.
SHRI_STATE_DIR=$(cd "$(dirname "$file")" && pwd)/shri-state
# Keycloak's admin console, on this host's loopback only (reach it over an SSH tunnel).
SHRI_KC_ADMIN_PORT=8081
# Mailpit's web UI (demo hosts only: the mail Keycloak sends), on this host's loopback only.
# Its demo-admin password is in SHRI_STATE_DIR/mailpit/ui-password, never in this file.
SHRI_MAILPIT_UI_PORT=8025

POSTGRES_DB=shri_health
POSTGRES_USER=shri
POSTGRES_PASSWORD=$(secret)
SHRI_MIGRATOR_PASSWORD=$(secret)
SHRI_APP_PASSWORD=$(secret)
SHRI_FHIR_READER_PASSWORD=$(secret)
SHRI_INTEGRATION_PASSWORD=$(secret)
SHRI_REPORTING_PASSWORD=$(secret)
SHRI_MAINTENANCE_PASSWORD=$(secret)
SHRI_PORTAL_PASSWORD=$(secret)
SHRI_PUBLIC_PASSWORD=$(secret)
KEYCLOAK_DB_PASSWORD=$(secret)
# Not used by the deploy overlay (OpenBao runs as a real server); the base compose file asks for it.
OPENBAO_DEV_ROOT_TOKEN=$(secret)
OPENBAO_API_TOKEN=$(secret)
PUBLIC_FORM_SECRET=$(secret)
KEYCLOAK_ADMIN=admin
KEYCLOAK_ADMIN_PASSWORD=$(secret)
SHRI_WEB_CLIENT_SECRET=$(secret)
SESSION_SECRET=$(secret)
SHRI_PORTAL_CLIENT_SECRET=$(secret)
SHRI_PORTAL_ADMIN_CLIENT_SECRET=$(secret)
PORTAL_SESSION_SECRET=$(secret)
PORTAL_INVITATION_SECRET=$(secret)
FILE_STORE_SECRET_ACCESS_KEY=$(secret)
HOOK_SECRET_CLEARINGHOUSE=$(secret)
HOOK_SECRET_ERX=$(secret)
# The demo accounts' password (reset-demo-users.sh); at least 12 characters.
DEMO_PASSWORD=$(secret 12)
EOF
    chmod 600 "$file"
    # Into the default state dir; `up` writes one there too if SHRI_STATE_DIR is moved.
    local state
    state="$(cd "$(dirname "$file")" && pwd)/shri-state"
    (umask 077; mkdir -p "$state")
    mailpit_credential "$state"
    echo "Wrote $file (mode 600). Set SHRI_HOSTNAME, SHRI_HTTPS_PORT, SHRI_DEMO and TLS_* there."
    echo "Mailpit's demo-admin password (demo hosts): $state/mailpit/ui-password (mode 600)."
}

load_env() {
    ENV_FILE="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
    [ -f "$ENV_FILE" ] || die "no settings file at $1 (run: deploy.sh init-env $1)"
    case "$ENV_FILE" in "$REPO"/*) die "the settings file must be outside the repository";; esac
    [ "$(stat -c %a "$ENV_FILE")" = 600 ] || die "$ENV_FILE must be mode 600 (chmod 600 $ENV_FILE)"
    [ "$(stat -c %u "$ENV_FILE")" = "$(id -u)" ] || die "$ENV_FILE must belong to the user running deploy.sh"
    set -a
    # shellcheck disable=SC1090
    . "$ENV_FILE"
    set +a
    : "${SHRI_HOSTNAME:?}" "${SHRI_STATE_DIR:?}"
    case "$SHRI_HOSTNAME" in *[!A-Za-z0-9.-]*) die "SHRI_HOSTNAME is not a hostname";; esac
    case "${SHRI_ENVIRONMENT:-staging}" in staging|production) ;; *) die "SHRI_ENVIRONMENT is staging or production";; esac
    case "${SHRI_DEMO:-false}" in true|false) ;; *) die "SHRI_DEMO is true or false";; esac
    if [ "${SHRI_ENVIRONMENT:-staging}" = production ] && [ "${SHRI_DEMO:-false}" = true ]; then
        die "the demo (simulated partners, synthetic seed, the Mailpit mail catcher) is never deployed to production"
    fi
    # Patient sign-in: the API gets the patient realm's client secrets only when it is on;
    # without them its sign-in and enrolment routes answer 503. Keycloak always has them.
    case "${SHRI_PATIENT_SIGN_IN:-false}" in
        true) [ "${SHRI_DEMO:-false}" = true ] \
                  || die "SHRI_PATIENT_SIGN_IN=true needs SHRI_DEMO=true (fictional patients only, until the pilot gates)"
              : "${SHRI_PORTAL_CLIENT_SECRET:?}" "${SHRI_PORTAL_ADMIN_CLIENT_SECRET:?}"
              export SHRI_API_PORTAL_CLIENT_SECRET="$SHRI_PORTAL_CLIENT_SECRET"
              export SHRI_API_PORTAL_ADMIN_CLIENT_SECRET="$SHRI_PORTAL_ADMIN_CLIENT_SECRET" ;;
        false) export SHRI_API_PORTAL_CLIENT_SECRET="" SHRI_API_PORTAL_ADMIN_CLIENT_SECRET="" ;;
        *) die "SHRI_PATIENT_SIGN_IN is true or false" ;;
    esac
    case "${SHRI_DEMO_SKIP_AUTH_CODE:-false}" in
        true) [ "${SHRI_DEMO:-false}" = true ] \
                  || die "SHRI_DEMO_SKIP_AUTH_CODE=true needs SHRI_DEMO=true (fictional data only; D85 elsewhere)"
              DEMO_SKIP_AUTH_CODE=1 ;;
        false) DEMO_SKIP_AUTH_CODE= ;;
        *) die "SHRI_DEMO_SKIP_AUTH_CODE is true or false" ;;
    esac
    case "${SHRI_DEMO_AI_SCREENS:-false}" in
        true) [ "${SHRI_DEMO:-false}" = true ] \
                  || die "SHRI_DEMO_AI_SCREENS=true needs SHRI_DEMO=true (fictional data only until a BAA, D12)"
              export SHRI_WEB_AI=on ;;
        false) export SHRI_WEB_AI=off ;;
        *) die "SHRI_DEMO_AI_SCREENS is true or false" ;;
    esac
    # D121: the portal's demo sign-in (mobile number + date of birth), synthetic patients only.
    # The API refuses it too unless SHRI_DEMO=true outside production.
    case "${SHRI_DEMO_SIGN_IN:-false}" in
        true) [ "${SHRI_DEMO:-false}" = true ] \
                  || die "SHRI_DEMO_SIGN_IN=true needs SHRI_DEMO=true (D121: demo servers only, synthetic patients)"
              export SHRI_API_DEMO_SIGN_IN=true SHRI_WEB_DEMO_SIGN_IN=on ;;
        false) export SHRI_API_DEMO_SIGN_IN=false SHRI_WEB_DEMO_SIGN_IN=off ;;
        *) die "SHRI_DEMO_SIGN_IN is true or false" ;;
    esac
    # The portal's secure messages page (#475, #635 Stage 5): settable, off by default, and only
    # with SHRI_DEMO=true, as the new portal design it sits in (D130).
    case "${SHRI_PORTAL_MESSAGES:-false}" in
        true) [ "${SHRI_DEMO:-false}" = true ] \
                  || die "SHRI_PORTAL_MESSAGES=true needs SHRI_DEMO=true (the new portal design is demo-only, D130)"
              export SHRI_WEB_PORTAL_MESSAGES=on ;;
        false) export SHRI_WEB_PORTAL_MESSAGES=off ;;
        *) die "SHRI_PORTAL_MESSAGES is true or false" ;;
    esac
    # The patient portal redesign (#977 to #980; Vimal on #85, 1 Jan): settable, off by default,
    # and only with SHRI_DEMO=true, as the secure messages page above.
    case "${SHRI_PORTAL_REDESIGN:-false}" in
        true) [ "${SHRI_DEMO:-false}" = true ] \
                  || die "SHRI_PORTAL_REDESIGN=true needs SHRI_DEMO=true (the new portal design is demo-only, D130)"
              export SHRI_WEB_PORTAL_REDESIGN=on ;;
        false) export SHRI_WEB_PORTAL_REDESIGN=off ;;
        *) die "SHRI_PORTAL_REDESIGN is true or false" ;;
    esac
    # Mailpit, the demo mail catcher (its compose profile, switched on here only), and the screens'
    # password help that relies on it: demo hosts only, never production. The profile is
    # deploy.sh's alone, so a settings file or shell can't switch it on behind these checks.
    [ -z "${COMPOSE_PROFILES:-}" ] \
        || die "COMPOSE_PROFILES is set by deploy.sh (Mailpit only with SHRI_DEMO=true): remove it from $ENV_FILE and the shell"
    if [ "${SHRI_DEMO:-false}" = true ]; then
        [ "${SHRI_ENVIRONMENT:-staging}" != production ] \
            || die "Mailpit (the demo mail catcher) never runs in production: SHRI_ENVIRONMENT=production needs SHRI_DEMO=false"
        export COMPOSE_PROFILES=mailpit SHRI_WEB_PASSWORD_HELP=on
    else
        unset COMPOSE_PROFILES
        export SHRI_WEB_PASSWORD_HELP=off
    fi
    # shri-imaging-ai (D133): research use only, so demo hosts only, and only when asked for.
    case "${SHRI_IMAGING_AI:-false}" in
        true) [ "${SHRI_DEMO:-false}" = true ] \
                  || die "SHRI_IMAGING_AI=true needs SHRI_DEMO=true (D133: research use, demo cases only)"
              case "${SHRI_IMAGING_AI_TIMEOUT_S:-600}" in
                  ''|*[!0-9]*) die "SHRI_IMAGING_AI_TIMEOUT_S is a number of seconds" ;;
              esac
              [ "${SHRI_IMAGING_AI_TIMEOUT_S:-600}" -ge 60 ] && [ "${SHRI_IMAGING_AI_TIMEOUT_S:-600}" -le 7200 ] \
                  || die "SHRI_IMAGING_AI_TIMEOUT_S is 60 to 7200 seconds"
              export IMAGING_AI_TIMEOUT_S="${SHRI_IMAGING_AI_TIMEOUT_S:-600}"
              # CT perfusion (our own maps, research use only, D133): demo servers only, which this branch already is.
              export IMAGING_AI_RESEARCH_DEMO=true
              export SHRI_IMAGING_AI_JOBS_DIR=/var/lib/shri/imaging-ai-jobs
              export COMPOSE_PROFILES="${COMPOSE_PROFILES:+$COMPOSE_PROFILES,}imaging-ai" ;;
        false) export IMAGING_AI_RESEARCH_DEMO=false SHRI_IMAGING_AI_JOBS_DIR= ;;
        *) die "SHRI_IMAGING_AI is true or false" ;;
    esac
    # The D126 dictation fields (browser speech recognition, until Q37): demo hosts only, built
    # "on" with SHRI_DEMO=true and "off" everywhere else. Set here, never in the settings file.
    if [ "${SHRI_DEMO:-false}" = true ]; then
        export SHRI_WEB_DICTATION_FIELDS=on
    else
        export SHRI_WEB_DICTATION_FIELDS=off
    fi
    # The demo's screen flags (lab orders, the portal's refill requests, history search in the
    # search bar, the server's to-do notes, Administration > AI features, "Prepare today's note"
    # on the consultation, the visit workspace with the stroke flowsheet panel, #635 W17, and the
    # MA's stroke flowsheet at rooming, #682; the new portal design, #635 Stage 5, with its short
    # menu always off and SHRI_WEB_PORTAL_THEME kept off until the portal reads the new switches; the
    # image viewer's screens and the stroke result card, D132, D133): built
    # "on" only with SHRI_DEMO=true (D130), "off" everywhere else.
    # Set here, never in the settings file.
    if [ "${SHRI_DEMO:-false}" = true ]; then
        export SHRI_WEB_LAB_ORDERS=on SHRI_WEB_REFILL_REQUESTS=on SHRI_WEB_HISTORY_SEARCH=on \
               SHRI_WEB_TODO_NOTES=on SHRI_WEB_ADMIN_AI_SETTINGS=on SHRI_WEB_PREPARE_NOTE=on \
               SHRI_WEB_VISIT_WORKSPACE=on SHRI_WEB_STROKE_FLOWSHEET=on \
               SHRI_WEB_CONSULTATION_V2=on \
               SHRI_WEB_PREVIOUS_NOTES=on \
               SHRI_WEB_RESULTS_COMPARISON=on \
               SHRI_WEB_ORDER_SETS=on \
               SHRI_WEB_NURSE_COMMUNICATION=on \
               SHRI_WEB_PROCEDURE_NOTE=on \
               SHRI_WEB_INLINE_DRAFTS=on \
               SHRI_WEB_PRE_REGISTRATION=on \
               SHRI_WEB_PORTAL_THEME=off \
               SHRI_WEB_PORTAL_DESIGN=on SHRI_WEB_PORTAL_SHORT_MENU=off \
               SHRI_WEB_IMAGE_VIEWER=on SHRI_WEB_STROKE_ANALYSES=on
    else
        export SHRI_WEB_LAB_ORDERS=off SHRI_WEB_REFILL_REQUESTS=off SHRI_WEB_HISTORY_SEARCH=off \
               SHRI_WEB_TODO_NOTES=off SHRI_WEB_ADMIN_AI_SETTINGS=off SHRI_WEB_PREPARE_NOTE=off \
               SHRI_WEB_VISIT_WORKSPACE=off SHRI_WEB_STROKE_FLOWSHEET=off \
               SHRI_WEB_CONSULTATION_V2=off \
               SHRI_WEB_PREVIOUS_NOTES=off \
               SHRI_WEB_RESULTS_COMPARISON=off \
               SHRI_WEB_ORDER_SETS=off \
               SHRI_WEB_NURSE_COMMUNICATION=off \
               SHRI_WEB_PROCEDURE_NOTE=off \
               SHRI_WEB_INLINE_DRAFTS=off \
               SHRI_WEB_PRE_REGISTRATION=off \
               SHRI_WEB_PORTAL_THEME=off \
               SHRI_WEB_PORTAL_DESIGN=off SHRI_WEB_PORTAL_SHORT_MENU=off \
               SHRI_WEB_IMAGE_VIEWER=off SHRI_WEB_STROKE_ANALYSES=off
    fi
    # The patient's video visit page (#635 Stage 4): built "on" only with SHRI_VIDEO=true (the
    # Jitsi and TURN stack, W1, D134), "off" everywhere else.
    if [ "${SHRI_VIDEO:-false}" = true ]; then
        export SHRI_WEB_PATIENT_VIDEO=on
    else
        export SHRI_WEB_PATIENT_VIDEO=off
    fi
    SHRI_MAILPIT_UI_PORT="${SHRI_MAILPIT_UI_PORT:-8025}"
    [[ "$SHRI_MAILPIT_UI_PORT" =~ ^[1-9][0-9]{0,4}$ ]] || die "SHRI_MAILPIT_UI_PORT is a port number"
    SHRI_DEMO_DAY="${SHRI_DEMO_DAY:-}"
    if [ -n "$SHRI_DEMO_DAY" ]; then
        [ "${SHRI_DEMO:-false}" = true ] || die "SHRI_DEMO_DAY needs SHRI_DEMO=true (it moves the demo data)"
        [[ "$SHRI_DEMO_DAY" =~ ^20[0-9]{2}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$ ]] \
            || die "SHRI_DEMO_DAY is a date, YYYY-MM-DD, or empty for the day the seed runs"
        DEMO_DAY_ARGS=(-e "SHRI_DEMO_DAY=$SHRI_DEMO_DAY")
    else
        DEMO_DAY_ARGS=()   # unset: the seed's own default, the day it runs
    fi
    # The demo clinic's pre-registration link code (D96, amended 23 Dec): demo hosts only. Read
    # from this settings file, generated into it once if missing, and never printed. Only the
    # seed gets it (PREREG_ARGS: the name, so the value never shows in a process list), which
    # turns the link on with it, and only once SHRI_PREREG_ON=true: Vimal sets that when the
    # banner and the 7-day purge are in too. Until then the link stays off.
    if [ "${SHRI_DEMO:-false}" = true ]; then
        if [ -z "${SHRI_PREREG_CODE:-}" ]; then
            SHRI_PREREG_CODE="$(secret 16)"
            printf '\n# Pre-registration link code, demo only (D96); never share it in the repo or a log.\nSHRI_PREREG_CODE=%s\n' \
                "$SHRI_PREREG_CODE" >>"$ENV_FILE"
            say "Generated SHRI_PREREG_CODE in $ENV_FILE (not shown)"
        fi
        [[ "$SHRI_PREREG_CODE" =~ ^[A-Za-z0-9_-]{16,64}$ ]] \
            || die "SHRI_PREREG_CODE is 16 to 64 letters, digits, - or _"
        export SHRI_PREREG_CODE
        case "${SHRI_PREREG_ON:-false}" in
            true) PREREG_ARGS=(-e SHRI_PREREG_CODE) ;;
            false) PREREG_ARGS=() ;;
            *) die "SHRI_PREREG_ON is true or false" ;;
        esac
    else
        [ "${SHRI_PREREG_ON:-false}" = false ] || die "SHRI_PREREG_ON needs SHRI_DEMO=true"
        unset SHRI_PREREG_CODE
        PREREG_ARGS=()
    fi
    SHRI_SEED_IMAGES="${SHRI_SEED_IMAGES:-}"
    if [ -n "$SHRI_SEED_IMAGES" ]; then
        # D131: real, de-identified images, kept outside the repository; demo hosts only.
        [ "${SHRI_DEMO:-false}" = true ] || die "SHRI_SEED_IMAGES needs SHRI_DEMO=true (D131: demo images)"
        [[ "$SHRI_SEED_IMAGES" =~ ^/[A-Za-z0-9._/-]+$ ]] || die "SHRI_SEED_IMAGES is an absolute path"
        [ -f "$SHRI_SEED_IMAGES/manifest.json" ] || die "SHRI_SEED_IMAGES has no manifest.json: $SHRI_SEED_IMAGES"
        SEED_IMAGE_ARGS=(-v "$SHRI_SEED_IMAGES:/seed-images:ro" -e SEED_IMAGES_DIR=/seed-images)
    else
        SEED_IMAGE_ARGS=()  # unset: the seed's own default
    fi
    SHRI_SEED_CASES="${SHRI_SEED_CASES:-}"
    if [ -n "$SHRI_SEED_CASES" ]; then
        # D131, D133: de-identified research cases, kept outside the repository; demo hosts only.
        [ "${SHRI_DEMO:-false}" = true ] || die "SHRI_SEED_CASES needs SHRI_DEMO=true (D133: demo cases)"
        [[ "$SHRI_SEED_CASES" =~ ^/[A-Za-z0-9._/-]+$ ]] || die "SHRI_SEED_CASES is an absolute path"
        [ -f "$SHRI_SEED_CASES/manifest.json" ] || die "SHRI_SEED_CASES has no manifest.json: $SHRI_SEED_CASES"
        SEED_IMAGE_ARGS+=(-v "$SHRI_SEED_CASES:/seed-cases:ro" -e SEED_CASES_DIR=/seed-cases)
    fi
    PROJECT="${SHRI_PROJECT:-shri-deploy}"
    [[ "$PROJECT" =~ ^shri-[a-z0-9-]+$ ]] || die "SHRI_PROJECT must start with shri- (lower case, digits, -)"
    SHRI_NET_A="${SHRI_NET_A:-172.31.250}" SHRI_NET_B="${SHRI_NET_B:-172.31.251}"
    for net in "$SHRI_NET_A" "$SHRI_NET_B"; do
        [[ "$net" =~ ^[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}$ ]] || die "SHRI_NET_A and SHRI_NET_B are the first three numbers of a /24"
    done
    [ "$SHRI_NET_A" != "$SHRI_NET_B" ] || die "SHRI_NET_A and SHRI_NET_B must differ"
    SHRI_HTTPS_PORT="${SHRI_HTTPS_PORT:-443}"
    if [ -n "${SHRI_SITE_URL:-}" ]; then
        # Behind a shared host's Nginx: one public address decides the mode.
        [[ "$SHRI_SITE_URL" =~ ^https://([a-z0-9.-]+)(:([0-9]+))?(/[a-z0-9-]+)?$ ]] \
            || die "SHRI_SITE_URL is https://host or https://host/path (lower case, no trailing /)"
        SHRI_HOSTNAME="${BASH_REMATCH[1]}" SHRI_PUBLIC_PORT="${BASH_REMATCH[3]:-443}"
        SHRI_BASE_PATH="${BASH_REMATCH[4]}"
        SHRI_PUBLIC_URL="$SHRI_SITE_URL" SHRI_BIND=127.0.0.1
        [ "${TLS_MODE:-self-signed}" = self-signed ] \
            || die "behind a host's Nginx the real certificate is the host's: TLS_MODE=self-signed (our local hop)"
        [ "$SHRI_HTTPS_PORT" != "$SHRI_PUBLIC_PORT" ] || die "SHRI_HTTPS_PORT is our local port, not the public $SHRI_PUBLIC_PORT"
        # Not includeSubDomains: the host's other names (the company's) aren't ours to pin.
        SHRI_HSTS="max-age=31536000"
        # The client address comes from the host's Nginx (it reaches us through the Docker gateway).
        SHRI_REAL_IP="set_real_ip_from $SHRI_NET_A.1; real_ip_header X-Forwarded-For; real_ip_recursive off;"
    else
        SHRI_PUBLIC_PORT="$SHRI_HTTPS_PORT" SHRI_BASE_PATH="" SHRI_BIND=0.0.0.0
        SHRI_HSTS="max-age=31536000; includeSubDomains" SHRI_REAL_IP=""
        if [ "$SHRI_HTTPS_PORT" = 443 ]; then SHRI_PUBLIC_URL="https://$SHRI_HOSTNAME"
        else SHRI_PUBLIC_URL="https://$SHRI_HOSTNAME:$SHRI_HTTPS_PORT"; fi
    fi
    SHRI_COOKIE_PATH="${SHRI_BASE_PATH:-/}"
    # Our edge as this host reaches it (127.0.0.1), with the paths it serves (no base path).
    EDGE_URL="https://$SHRI_HOSTNAME:$SHRI_HTTPS_PORT"
    SHRI_RELEASE="$(git -C "$REPO" rev-parse --short=12 HEAD)"
    # The screens' build stamp (front office and doctors' portal): the image has no git, so the
    # commit and the day's version (that day's commits up to this one, India time, as the apps
    # count them) come from this checkout.
    export SHRI_BUILD_COMMIT="$SHRI_RELEASE"
    # The source of this release, served as /source.tar.gz (source_archive).
    export SHRI_SOURCE_DIR="$SHRI_STATE_DIR/source"
    SHRI_BUILD_DAY_VERSION="$(git -C "$REPO" rev-list --count \
        --since="$(TZ=Asia/Kolkata date +%Y-%m-%d)T00:00:00+05:30" HEAD 2>/dev/null || echo 0)"
    export SHRI_BUILD_DAY_VERSION
    SHRI_BUILD_VERSION="$(sed -n 's/^version *= *"\(.*\)"/\1/p' "$REPO/backend/pyproject.toml" | head -1)"
    mkdir -p "$SHRI_STATE_DIR" && chmod 700 "$SHRI_STATE_DIR"
    # Made here, not by Docker's bind mount (which would make it root's): reset recreates the edge.
    mkdir -p "$SHRI_SOURCE_DIR"
    # Mailpit's UI: under the public base path (so its links work behind a shared host's path) and
    # behind the demo-admin password, made here if this state dir has none yet (a demo host only).
    SHRI_MAILPIT_WEBROOT="$SHRI_BASE_PATH/mail/"
    SHRI_MAILPIT_AUTH_FILE="$SHRI_STATE_DIR/mailpit/ui.htpasswd"
    if [ "${SHRI_DEMO:-false}" = true ]; then mailpit_credential "$SHRI_STATE_DIR"; fi
    export SHRI_MAILPIT_UI_PORT SHRI_MAILPIT_WEBROOT SHRI_MAILPIT_AUTH_FILE
    # The partner worker's OpenBao token (read secret/shri-health/api only, for BREVO_API_KEY):
    # made once in the state dir (mode 600), never in the settings file or on a command line.
    # The lab callback's signing secret (/hooks/lab; the simulated lab signs with it too): made once
    # in the state dir (mode 600), like the worker's token, so a host set up before it needs nothing.
    if [ ! -s "$SHRI_STATE_DIR/hook-secret-lab" ]; then
        (umask 077; secret >"$SHRI_STATE_DIR/hook-secret-lab")
    fi
    chmod 600 "$SHRI_STATE_DIR/hook-secret-lab"
    SHRI_HOOK_SECRET_LAB="$(cat "$SHRI_STATE_DIR/hook-secret-lab")"
    export SHRI_HOOK_SECRET_LAB
    # Orthanc's one user, the API (D132): made once, never printed; Orthanc and the API only.
    if [ ! -s "$SHRI_STATE_DIR/orthanc-password" ]; then
        (umask 077; secret >"$SHRI_STATE_DIR/orthanc-password")
    fi
    chmod 600 "$SHRI_STATE_DIR/orthanc-password"
    ORTHANC_PASSWORD="$(cat "$SHRI_STATE_DIR/orthanc-password")"
    export ORTHANC_PASSWORD
    if [ ! -s "$SHRI_STATE_DIR/openbao-worker-token" ]; then
        (umask 077; secret >"$SHRI_STATE_DIR/openbao-worker-token")
    fi
    chmod 600 "$SHRI_STATE_DIR/openbao-worker-token"
    SHRI_OPENBAO_WORKER_TOKEN="$(cat "$SHRI_STATE_DIR/openbao-worker-token")"
    export SHRI_OPENBAO_WORKER_TOKEN
    email_settings
    case "${TLS_MODE:-self-signed}" in
        self-signed)
            sh "$DEPLOY/tls/make-self-signed.sh" "$SHRI_HOSTNAME" "$SHRI_STATE_DIR/tls" >/dev/null
            TLS_CERT_FILE="$SHRI_STATE_DIR/tls/server.crt"; TLS_KEY_FILE="$SHRI_STATE_DIR/tls/server.key"
            CURL_TLS=(--cacert "$TLS_CERT_FILE") ;;
        provided)
            [ -r "${TLS_CERT_FILE:-}" ] && [ -r "${TLS_KEY_FILE:-}" ] || die "TLS_MODE=provided needs readable TLS_CERT_FILE and TLS_KEY_FILE"
            CURL_TLS=() ;;
        *) die "TLS_MODE is self-signed or provided" ;;
    esac
    # Video visits (D134, W1): our own Jitsi and coturn (compose profile video), off by default.
    # Jitsi's web client gets its own TLS port on this hostname (SHRI_VIDEO_PORT): published by our
    # edge on a host of our own; behind a host's Nginx our edge listens on 127.0.0.1 only
    # (SHRI_VIDEO_LOCAL_PORT) and host-nginx writes the public server. Media (SHRI_VIDEO_MEDIA_PORT/udp), TURN
    # (3478 udp and tcp) and coturn's relay range (49160-49200/udp) are published on the host.
    # The four secrets come from OpenBao only (video_secrets), never from the settings file.
    for name in VIDEO_APP_SECRET JITSI_TURN_SECRET JITSI_JICOFO_PASSWORD JITSI_JVB_PASSWORD; do
        [ -z "${!name:-}" ] || die "$name lives in OpenBao (deploy.sh generates it): remove it from $ENV_FILE and the shell"
    done
    case "${SHRI_VIDEO:-false}" in
        true)
            [[ "${SHRI_VIDEO_PUBLIC_IP:-}" =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] \
                || die "SHRI_VIDEO=true needs SHRI_VIDEO_PUBLIC_IP, the host's public IPv4 address"
            SHRI_VIDEO_PORT="${SHRI_VIDEO_PORT:-8443}"
            [[ "$SHRI_VIDEO_PORT" =~ ^[1-9][0-9]{2,4}$ ]] || die "SHRI_VIDEO_PORT is a port number"
            [ "$SHRI_VIDEO_PORT" != "$SHRI_PUBLIC_PORT" ] || die "SHRI_VIDEO_PORT must differ from the site's port"
            SHRI_VIDEO_MEDIA_PORT="${SHRI_VIDEO_MEDIA_PORT:-10000}"
            [[ "$SHRI_VIDEO_MEDIA_PORT" =~ ^[1-9][0-9]{3,4}$ ]] && [ "$SHRI_VIDEO_MEDIA_PORT" -le 65535 ] \
                || die "SHRI_VIDEO_MEDIA_PORT is a UDP port number, 1000 to 65535"
            case "$SHRI_VIDEO_MEDIA_PORT" in
                3478|5349) die "SHRI_VIDEO_MEDIA_PORT must differ from TURN's 3478 and 5349" ;;
            esac
            if [ "$SHRI_VIDEO_MEDIA_PORT" -ge 49160 ] && [ "$SHRI_VIDEO_MEDIA_PORT" -le 49200 ]; then
                die "SHRI_VIDEO_MEDIA_PORT must be outside coturn's relay range, 49160-49200"
            fi
            [ -z "$SHRI_BASE_PATH" ] || die "video visits need a host of their own (SHRI_SITE_URL without a path)"
            if behind_host; then
                SHRI_VIDEO_LOCAL_PORT="${SHRI_VIDEO_LOCAL_PORT:-9444}"
                [[ "$SHRI_VIDEO_LOCAL_PORT" =~ ^[1-9][0-9]{2,4}$ ]] || die "SHRI_VIDEO_LOCAL_PORT is a port number"
                [ "$SHRI_VIDEO_LOCAL_PORT" != "$SHRI_HTTPS_PORT" ] || die "SHRI_VIDEO_LOCAL_PORT must differ from SHRI_HTTPS_PORT"
                SHRI_VIDEO_PUBLISH="127.0.0.1:$SHRI_VIDEO_LOCAL_PORT"
            else
                SHRI_VIDEO_PUBLISH="0.0.0.0:$SHRI_VIDEO_PORT"
            fi
            SHRI_VIDEO_HOSTNAME="${SHRI_VIDEO_HOSTNAME:-}"
            if [ -n "$SHRI_VIDEO_HOSTNAME" ]; then
                behind_host || die "SHRI_VIDEO_HOSTNAME needs a host's Nginx (SHRI_SITE_URL), which serves it on 443"
                [[ "$SHRI_VIDEO_HOSTNAME" =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]] \
                    || die "SHRI_VIDEO_HOSTNAME is a hostname, for example meet.example.org"
                [ "$SHRI_VIDEO_HOSTNAME" != "$SHRI_HOSTNAME" ] || die "SHRI_VIDEO_HOSTNAME must differ from SHRI_HOSTNAME"
                VIDEO_DOMAIN="$SHRI_VIDEO_HOSTNAME"
            else
                VIDEO_DOMAIN="$SHRI_HOSTNAME:$SHRI_VIDEO_PORT"
            fi
            VIDEO_APP_ID=shri-health SHRI_VIDEO_PUBLIC_URL="https://$VIDEO_DOMAIN"
            # The portal pages load Jitsi's script and frame from this origin only (the edge's CSP).
            SHRI_VIDEO_CSP=" $SHRI_VIDEO_PUBLIC_URL"
            export COMPOSE_PROFILES="${COMPOSE_PROFILES:+$COMPOSE_PROFILES,}video"
            case "${SHRI_VIDEO_TURN:-false}" in
                true) SHRI_VIDEO_TURN_HOST="$SHRI_HOSTNAME"
                      COMPOSE_PROFILES="$COMPOSE_PROFILES,video-turn" ;;
                false) SHRI_VIDEO_TURN_HOST="" ;;   # no coturn, and Jitsi offers no TURN server
                *) die "SHRI_VIDEO_TURN is true or false" ;;
            esac ;;
        false)
            # Off: no video route (503), and the edge's video port only on a random loopback port.
            SHRI_VIDEO_PUBLISH="127.0.0.1:" VIDEO_DOMAIN="" VIDEO_APP_ID=""
            SHRI_VIDEO_PORT="${SHRI_VIDEO_PORT:-8443}" SHRI_VIDEO_PUBLIC_IP=127.0.0.1 SHRI_VIDEO_MEDIA_PORT=10000
            SHRI_VIDEO_HOSTNAME="" SHRI_VIDEO_PUBLIC_URL="https://localhost:8443" SHRI_VIDEO_CSP=""
            SHRI_VIDEO_TURN_HOST="" ;;
        *) die "SHRI_VIDEO is true or false" ;;
    esac
    export SHRI_VIDEO_PUBLISH SHRI_VIDEO_PORT SHRI_VIDEO_PUBLIC_IP SHRI_VIDEO_MEDIA_PORT VIDEO_DOMAIN VIDEO_APP_ID \
        SHRI_VIDEO_HOSTNAME SHRI_VIDEO_PUBLIC_URL SHRI_VIDEO_CSP SHRI_VIDEO_TURN_HOST
    export SHRI_HTTPS_PORT SHRI_PUBLIC_URL SHRI_RELEASE SHRI_BUILD_VERSION TLS_CERT_FILE TLS_KEY_FILE \
        SHRI_HOSTNAME SHRI_PUBLIC_PORT SHRI_BASE_PATH SHRI_BIND SHRI_HSTS SHRI_REAL_IP \
        SHRI_COOKIE_PATH SHRI_NET_A SHRI_NET_B
    DC="$(compose_cmd) --env-file $ENV_FILE -p $PROJECT -f $REPO/infra/compose/docker-compose.yml -f $DEPLOY/docker-compose.deploy.yml"
}

unseal() {
    local state="$SHRI_STATE_DIR/openbao.env" out
    for _ in $(seq 1 30); do
        $DC exec -T openbao sh -c 'bao status -address=http://127.0.0.1:8200 >/dev/null 2>&1; [ $? -ne 1 ]' && break
        sleep 1
    done
    # The key and token reach the script on stdin, never on a command line.
    out="$( {
        printf 'export OPENBAO_API_TOKEN=%s\n' "$OPENBAO_API_TOKEN"
        printf 'export OPENBAO_WORKER_TOKEN=%s\n' "$SHRI_OPENBAO_WORKER_TOKEN"
        if [ -f "$state" ]; then sed -n 's/^\(BAO_[A-Z_]*\)=\([A-Za-z0-9.+\/=_-]*\)$/export \1=\2/p' "$state"; fi
        cat "$DEPLOY/openbao/init-unseal.sh"
    } | $DC exec -T openbao sh -s)"
    if printf '%s\n' "$out" | grep -q '^INIT '; then
        [ -f "$state" ] && die "OpenBao was initialised again, but $state exists: investigate before going on"
        (umask 077; printf '%s\n' "$out" | sed -n 's/^INIT \([^ ]*\) \([^ ]*\)$/BAO_UNSEAL_KEY=\1\nBAO_ROOT_TOKEN=\2/p' >"$state")
        chmod 600 "$state"
        say "OpenBao initialised; its unseal key and root token are in $state (mode 600)"
        unseal  # now unseal with them and set up Transit
    fi
}

# The video visits' four secrets (D134): the Jitsi token key (VIDEO_APP_SECRET, which the API
# also reads from OpenBao at startup), coturn's shared secret for its short-lived credentials
# (JITSI_TURN_SECRET) and Jitsi's two internal passwords. Generated once into OpenBao
# (secret/shri-health/api), then read from there for Jitsi and coturn on every start. The root
# token and the values travel through pipes only: never a command line, the settings file or a log.
video_secrets() {
    [ "${SHRI_VIDEO:-false}" = true ] || return 0
    local state="$SHRI_STATE_DIR/openbao.env" token name value
    token="$(sed -n 's/^BAO_ROOT_TOKEN=//p' "$state" 2>/dev/null)"
    [ -n "$token" ] || die "no OpenBao root token in $state: run deploy.sh up"
    # bao in the OpenBao container; the token arrives as the first line of stdin.
    local bao='read -r BAO_TOKEN; export BAO_TOKEN BAO_ADDR=http://127.0.0.1:8200; exec bao "$@"'
    for name in VIDEO_APP_SECRET JITSI_TURN_SECRET JITSI_JICOFO_PASSWORD JITSI_JVB_PASSWORD; do
        value="$(printf '%s\n' "$token" | $DC exec -T openbao sh -c "$bao" bao \
            kv get -mount=secret -field="$name" shri-health/api 2>/dev/null || true)"
        if [ -z "$value" ]; then
            say "Video: generating $name into OpenBao (not shown)"
            if printf '%s\n' "$token" | $DC exec -T openbao sh -c "$bao" bao \
                    kv metadata get -mount=secret shri-health/api >/dev/null 2>&1; then
                { printf '%s\n%s' "$token" "$(secret)"; } | $DC exec -T openbao sh -c "$bao" bao \
                    kv patch -mount=secret shri-health/api "$name=-" >/dev/null
            else
                { printf '%s\n%s' "$token" "$(secret)"; } | $DC exec -T openbao sh -c "$bao" bao \
                    kv put -mount=secret shri-health/api "$name=-" >/dev/null
            fi
            value="$(printf '%s\n' "$token" | $DC exec -T openbao sh -c "$bao" bao \
                kv get -mount=secret -field="$name" shri-health/api)"
        fi
        [ "${#value}" -ge 32 ] || die "$name in OpenBao is shorter than 32 characters: replace it (set-secret.sh)"
        printf -v "$name" '%s' "$value"
        export "${name?}"
    done
    value="" token=""
}

# The scheduled purges, as shri_maintenance (it may only EXECUTE the purge functions; D23): the files
# purge (unusable uploads, and expired My records exports once 0032 lands), then core's runtime
# purge (0005), and on a demo server (SHRI_DEMO=true) the demo pre-registration purge (0054). One
# one-shot container from the API's image (the api service's environment, SHRI_DEMO included); the
# role's login travels in the environment, never on a command line. An hourly host timer runs it
# (deploy.sh maintenance-timer).
maintain() {
    MAINTENANCE_DATABASE_URL="postgresql+asyncpg://shri_maintenance:${SHRI_MAINTENANCE_PASSWORD}@postgres:5432/${POSTGRES_DB}" \
        $DC run --rm --no-deps -T -e MAINTENANCE_DATABASE_URL --entrypoint sh api \
        -c 'python -m app.modules.files.purge && python -m app.core.maintenance'
}

# Writes the hourly timer for `maintain` as systemd user units in SHRI_STATE_DIR/systemd/, with this
# host's paths. Installing them needs no sudo (README: the scheduled purges).
maintenance_timer() {
    local dir="$SHRI_STATE_DIR/systemd" unit="$PROJECT-maintenance"
    mkdir -p "$dir"
    cat >"$dir/$unit.service" <<EOF
[Unit]
Description=Shri-AI Health scheduled purges ($PROJECT, as shri_maintenance)
After=docker.service

[Service]
Type=oneshot
ExecStart=/bin/bash $DEPLOY/deploy.sh maintain $ENV_FILE
EOF
    cat >"$dir/$unit.timer" <<EOF
[Unit]
Description=Shri-AI Health scheduled purges, hourly ($PROJECT)

[Timer]
OnCalendar=hourly
RandomizedDelaySec=300
Persistent=true

[Install]
WantedBy=timers.target
EOF
    say "Wrote $dir/$unit.service and $unit.timer (README: the scheduled purges)"
}

migrate() {
    # The extensions need the master user (as on RDS); then Alembic as shri_migrator only.
    $DC exec -T postgres sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -q -v ON_ERROR_STOP=1 -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
        <"$REPO/backend/app/db/sql/00_extensions.sql"
    MIGRATION_DATABASE_URL="postgresql+psycopg://shri_migrator:${SHRI_MIGRATOR_PASSWORD}@postgres:5432/${POSTGRES_DB}" \
        $DC run --rm --no-deps -T -e MIGRATION_DATABASE_URL --entrypoint alembic api \
        -c app/db/alembic.ini upgrade head
}

demo_reset() {
    say "Demo accounts (Keycloak, fixed IDs)"
    KC_URL="http://127.0.0.1:${SHRI_KC_ADMIN_PORT:-8081}/kc" KC_ADMIN="$KEYCLOAK_ADMIN" \
        KC_ADMIN_PASSWORD="$KEYCLOAK_ADMIN_PASSWORD" DEMO_PASSWORD="$DEMO_PASSWORD" \
        DEMO_SKIP_AUTH_CODE="$DEMO_SKIP_AUTH_CODE" sh "$REPO/infra/keycloak/reset-demo-users.sh"
    say "Demo data (python -m app.db.seed demo, as shri_migrator; demo day: ${SHRI_DEMO_DAY:-the day it runs})"
    # The seed refuses staging unless SEED_ALLOW_STAGING=1 (its guard against real data, #159).
    # This host holds synthetic data only, and the demo never runs in production (checked above).
    MIGRATION_DATABASE_URL="postgresql+psycopg://shri_migrator:${SHRI_MIGRATOR_PASSWORD}@postgres:5432/${POSTGRES_DB}" \
        $DC run --rm --no-deps -T -e MIGRATION_DATABASE_URL -e SEED_ALLOW_STAGING=1 \
        "${DEMO_DAY_ARGS[@]}" "${PREREG_ARGS[@]}" "${SEED_IMAGE_ARGS[@]}" --entrypoint python api -m app.db.seed demo
}

load_codes() {
    # Diagnosis and drug search need the code releases: Anand's loader fetches the pinned
    # ICD-10-CM and RxNorm releases (SHA-256-checked, public with no licence, D75) and loads them
    # as shri_migrator. The downloads are kept in a volume, so a host fetches each release once.
    # LOINC (licensed, never downloaded) loads too when its zip has been copied into the volume
    # once (Loinc_2.83.zip, checked by MD5 and SHA-256);
    # the API image runs as uid 10001, so the volume is handed to it first (the only root step).
    # It runs as the code-loader service: the API has no internet (egress/nginx.conf).
    say "Diagnosis and drug codes (python -m app.db.terminology all, as shri_migrator)"
    $DC run --rm --no-deps -T -u 0 -v "$PROJECT-terminology":/terminology --entrypoint chown code-loader 10001 /terminology
    MIGRATION_DATABASE_URL="postgresql+psycopg://shri_migrator:${SHRI_MIGRATOR_PASSWORD}@postgres:5432/${POSTGRES_DB}" \
        $DC run --rm --no-deps -T -e MIGRATION_DATABASE_URL -e SHRI_TERMINOLOGY_CACHE=/terminology \
        -v "$PROJECT-terminology":/terminology --entrypoint python code-loader -m app.db.terminology all
}

reset() {
    # The demo between rehearsal runs (plan §8): the application database is dropped and
    # created again, then filled with the demo data only. Keycloak's own database, OpenBao and
    # the files stay; only the demo accounts are put back. Never on a non-demo host.
    [ "${SHRI_DEMO:-false}" = true ] || die "reset erases the database: it runs only on a demo host (SHRI_DEMO=true)"
    : "${POSTGRES_DB:?}"
    # From the deployed commit only: the images are tagged by commit, so another checkout would
    # build and start a different API mid-reset.
    local running
    running="$(docker inspect --format '{{.Config.Image}}' "$($DC ps -q api)" 2>/dev/null || true)"
    [ "$running" = "shri-health/api:$SHRI_RELEASE" ] \
        || die "the host runs ${running:-no API}; reset from the checkout of the last 'up' (this is $SHRI_RELEASE)"
    say "Reset $SHRI_PUBLIC_URL: the database $POSTGRES_DB is erased and refilled with the demo data"
    # Typed, not a flag: a reset by mistake loses the rehearsal's state.
    if [ "${RESET_CONFIRM:-}" != "$SHRI_HOSTNAME" ]; then
        [ -t 0 ] || die "set RESET_CONFIRM=$SHRI_HOSTNAME to reset without a terminal"
        read -r -p "Type the hostname ($SHRI_HOSTNAME) to go on: " answer
        [ "$answer" = "$SHRI_HOSTNAME" ] || die "not reset"
    fi
    say "Stopping the API and the worker"
    $DC stop api integration-worker
    $DC up -d postgres
    for _ in $(seq 1 30); do $DC exec -T postgres pg_isready -q -h 127.0.0.1 && break; sleep 1; done
    say "Dropping and recreating $POSTGRES_DB (master user)"
    $DC exec -T -e DBNAME="$POSTGRES_DB" postgres sh -c \
        'PGPASSWORD="$POSTGRES_PASSWORD" psql -q -v ON_ERROR_STOP=1 -h 127.0.0.1 -U "$POSTGRES_USER" -d postgres -v target="$DBNAME"' \
        <"$DEPLOY/postgres/recreate-database.sql"
    $DC exec -T postgres sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -q -v ON_ERROR_STOP=1 -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
        <"$REPO/backend/app/db/sql/00_extensions.sql"
    say "Migrations and the demo data (python -m app.db.seed reset, as shri_migrator; demo day: ${SHRI_DEMO_DAY:-the day it runs})"
    # The reset refuses a database that has tables and, like the seed, staging without
    # SEED_ALLOW_STAGING=1 (#159); this host is a demo host (checked above).
    MIGRATION_DATABASE_URL="postgresql+psycopg://shri_migrator:${SHRI_MIGRATOR_PASSWORD}@postgres:5432/${POSTGRES_DB}" \
        $DC run --rm --no-deps -T -e MIGRATION_DATABASE_URL -e SEED_ALLOW_STAGING=1 \
        "${DEMO_DAY_ARGS[@]}" "${PREREG_ARGS[@]}" "${SEED_IMAGE_ARGS[@]}" --entrypoint python api -m app.db.seed reset
    load_codes
    say "Demo accounts (Keycloak, fixed IDs)"
    KC_URL="http://127.0.0.1:${SHRI_KC_ADMIN_PORT:-8081}/kc" KC_ADMIN="$KEYCLOAK_ADMIN" \
        KC_ADMIN_PASSWORD="$KEYCLOAK_ADMIN_PASSWORD" DEMO_PASSWORD="$DEMO_PASSWORD" \
        DEMO_SKIP_AUTH_CODE="$DEMO_SKIP_AUTH_CODE" sh "$REPO/infra/keycloak/reset-demo-users.sh"
    say "Starting the API and the worker"
    video_secrets
    $DC up -d api integration-worker
    # Nginx resolves the API's address only when it starts, and a restarted API can come back on
    # a new one (502 on every request): recreate it, as `up` does.
    $DC up -d --no-deps --force-recreate nginx
    check
}

wait_for() {  # url on our edge, what
    for _ in $(seq 1 90); do
        curl -fsS "${CURL_TLS[@]}" --resolve "$SHRI_HOSTNAME:$SHRI_HTTPS_PORT:127.0.0.1" -o /dev/null "$1" 2>/dev/null && return 0
        sleep 2
    done
    die "$2 did not answer at $1"
}

behind_host() { [ -n "${SHRI_SITE_URL:-}" ]; }

# Refuses to start if a port or a network we need belongs to something else on this host (a
# shared host runs other apps): never stops, moves or reuses what isn't this project's.
guard_ours() {
    local port net name subnets ports=("$SHRI_HTTPS_PORT" "${SHRI_KC_ADMIN_PORT:-8081}")
    [ "${SHRI_DEMO:-false}" = true ] && ports+=("$SHRI_MAILPIT_UI_PORT")
    for port in "${ports[@]}"; do
        if ss -Htln "sport = :$port" | grep -q .; then
            docker ps --filter "label=com.docker.compose.project=$PROJECT" --format '{{.Ports}}' \
                | grep -q ":$port->" || die "port $port is in use by something that isn't $PROJECT: choose another"
        fi
    done
    while read -r name subnets; do
        case "$name" in "${PROJECT}_"*) continue ;; esac
        for net in "$SHRI_NET_A" "$SHRI_NET_B"; do
            case " $subnets " in *" $net.0/24 "*)
                die "$net.0/24 is the Docker network $name's, not $PROJECT's: set SHRI_NET_A/B to free ones" ;; esac
        done
    done < <(docker network ls -q | xargs -r docker network inspect --format '{{.Name}} {{range .IPAM.Config}}{{.Subnet}} {{end}}')
}

sync_clients() {
    say "Keycloak sign-in addresses and login theme: $SHRI_PUBLIC_URL"
    wait_for "$EDGE_URL/kc/realms/shri-staff/.well-known/openid-configuration" "Keycloak"
    KC_URL="http://127.0.0.1:${SHRI_KC_ADMIN_PORT:-8081}/kc" KC_ADMIN="$KEYCLOAK_ADMIN" \
        KC_ADMIN_PASSWORD="$KEYCLOAK_ADMIN_PASSWORD" PUBLIC_URL="$SHRI_PUBLIC_URL" \
        SHRI_DEMO="${SHRI_DEMO:-false}" SHRI_HOSTNAME="$SHRI_HOSTNAME" \
        python3 -I "$REPO/infra/keycloak/sync-client-urls.py"
}

# A page's Content-Security-Policy may name a script-src only for video visits: exactly 'self' and
# the video origin (D134), never 'unsafe-inline' or anything else; without video, 'self' at most.
script_src_ok() {
    local script
    script="$(printf '%s' "$1" | tr -d '\r' | grep -i "^content-security-policy:" | grep -oi "script-src[^;]*" || true)"
    # 'self' alone adds nothing over default-src 'self' (the template's value with video off).
    case "$script" in ""|"script-src 'self'") return 0 ;; esac
    [ "${SHRI_VIDEO:-false}" = true ] && [ "$script" = "script-src 'self' $SHRI_VIDEO_PUBLIC_URL" ]
}

# Whether one of our published port mappings ("<address>:<port>-><port>/<proto>", as docker ps
# shows it) may be open beyond 127.0.0.1: our edge on a host of our own; with SHRI_VIDEO=true the
# bridge's media port (udp) and, on a host of our own, Jitsi's web port; with SHRI_VIDEO_TURN=true
# too, coturn's 3478 (udp and tcp) and its relay range. Everything else stays on 127.0.0.1.
public_mapping_ok() {
    local m="$1" a
    case "$m" in 127.0.0.1:*) return 0 ;; esac
    for a in 0.0.0.0 "[::]"; do
        if ! behind_host; then
            [ "$m" != "$a:$SHRI_HTTPS_PORT->443/tcp" ] || return 0
        fi
        if [ "${SHRI_VIDEO:-false}" = true ]; then
            [ "$m" != "$a:$SHRI_VIDEO_MEDIA_PORT->$SHRI_VIDEO_MEDIA_PORT/udp" ] || return 0
            if ! behind_host; then
                [ "$m" != "$a:$SHRI_VIDEO_PORT->8443/tcp" ] || return 0
            fi
            if [ "${SHRI_VIDEO_TURN:-false}" = true ]; then
                case "$m" in
                    "$a:3478->3478/udp"|"$a:3478->3478/tcp"|"$a:49160-49200->49160-49200/udp") return 0 ;;
                esac
            fi
        fi
    done
    return 1
}

check() {
    # Our edge, as this host reaches it (127.0.0.1, the paths without the base path), and what it
    # must say about the public address. Behind a host's Nginx, the public address is checked
    # too once that host's site is in place.
    local curl=(curl -fsS "${CURL_TLS[@]}" --resolve "$SHRI_HOSTNAME:$SHRI_HTTPS_PORT:127.0.0.1")
    local E="$EDGE_URL" P="$SHRI_PUBLIC_URL" B="$SHRI_BASE_PATH"
    say "Health check: our edge $E, public address $P"
    wait_for "$E/health" "the API"
    [ "$("${curl[@]}" "$E/health")" = '{"status":"ok"}' ] || die "/health is not ok"
    # The source offer (D76, D87): this release's archive, as written by up.
    cmp -s <("${curl[@]}" "$E/source.tar.gz") "$SHRI_SOURCE_DIR/source.tar.gz" \
        || die "/source.tar.gz is not this release's source: run deploy.sh up"
    $DC exec -T api python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/ready', timeout=5)" \
        || die "/ready failed (database, OpenBao or the operations map)"
    wait_for "$E/kc/realms/shri-staff/.well-known/openid-configuration" "Keycloak"
    for realm in shri-staff shri-patients; do
        "${curl[@]}" "$E/kc/realms/$realm/.well-known/openid-configuration" \
            | grep -q "\"issuer\":\"$P/kc/realms/$realm\"" || die "$realm's issuer is not $P"
    done
    # Sign-in: starts at Keycloak's public address, comes back to ours, and Keycloak shows its
    # sign-in page for it (so the client's redirect URI is the public one); the login cookie
    # carries this mode's name and path (core/cookies.py).
    local headers location cookie
    headers="$("${curl[@]}" -o /dev/null -D - "$E/api/v1/auth/login")"
    location="$(printf '%s' "$headers" | tr -d '\r' | sed -n 's/^[Ll]ocation: *//p')"
    case "$location" in "$P/kc/realms/shri-staff/protocol/openid-connect/auth?"*) ;;
        *) die "staff sign-in does not start at $P/kc" ;; esac
    case "$location" in *"redirect_uri=$(printf '%s' "$P/api/v1/auth/callback" | sed 's/:/%3A/g; s|/|%2F|g')"*) ;;
        *) die "staff sign-in does not come back to $P/api/v1/auth/callback" ;; esac
    if [ "$SHRI_COOKIE_PATH" = / ]; then cookie="__Host-shri_login="; else cookie="__Secure-shri_login="; fi
    printf '%s' "$headers" | tr -d '\r' | grep -i "^set-cookie: $cookie" | grep -qi "path=$SHRI_COOKIE_PATH\(;\|$\)" \
        || die "the login cookie is not ${cookie%=} with Path=$SHRI_COOKIE_PATH"
    "${curl[@]}" "$E${location#"$P"}" | grep -q 'id="kc-form-login"' \
        || die "Keycloak does not show its sign-in page for $P (the client's redirect URI?)"
    [ "$("${curl[@]}" -o /dev/null -w '%{http_code}' "$E/kc/admin/" 2>/dev/null || true)" = 404 ] \
        || die "the Keycloak admin console is reachable on the public host"
    # The development sign-in is never reachable from outside: the header is stripped and refused.
    [ "$("${curl[@]}" -o /dev/null -w '%{http_code}' -H 'X-Dev-User: md' "$E/api/v1/me" 2>/dev/null || true)" = 401 ] \
        || die "a request with X-Dev-User was not refused"
    # Patient sign-in: off (503) unless SHRI_PATIENT_SIGN_IN=true; when on, it starts at the
    # patient realm's public address, comes back to the portal callback, and Keycloak shows its
    # sign-in page for it.
    if [ "${SHRI_PATIENT_SIGN_IN:-false}" = true ]; then
        headers="$("${curl[@]}" -o /dev/null -D - "$E/api/v1/portal/auth/login")"
        location="$(printf '%s' "$headers" | tr -d '\r' | sed -n 's/^[Ll]ocation: *//p')"
        case "$location" in "$P/kc/realms/shri-patients/protocol/openid-connect/auth?"*) ;;
            *) die "patient sign-in does not start at $P/kc/realms/shri-patients" ;; esac
        case "$location" in *"redirect_uri=$(printf '%s' "$P/api/v1/portal/auth/callback" | sed 's/:/%3A/g; s|/|%2F|g')"*) ;;
            *) die "patient sign-in does not come back to $P/api/v1/portal/auth/callback" ;; esac
        printf '%s' "$headers" | tr -d '\r' | grep -i "^set-cookie: ${cookie%shri_login=}shri_portal_login=" \
            | grep -qi "path=$SHRI_COOKIE_PATH\(;\|$\)" \
            || die "the patient login cookie is not ${cookie%shri_login=}shri_portal_login with Path=$SHRI_COOKIE_PATH"
        "${curl[@]}" "$E${location#"$P"}" | grep -q 'id="kc-form-login"' \
            || die "Keycloak does not show the patient sign-in page for $P (the client's redirect URI?)"
    else
        [ "$("${curl[@]}" -o /dev/null -w '%{http_code}' "$E/api/v1/portal/auth/login" 2>/dev/null || true)" = 503 ] \
            || die "patient sign-in answers although SHRI_PATIENT_SIGN_IN is not true"
    fi
    # No query string, so no download token, ever reaches Nginx's log (D105).
    local probe
    probe="deploycheck$(openssl rand -hex 16)"
    "${curl[@]}" -o /dev/null "$E/api/v1/files/00000000-0000-4000-8000-000000000000/content?token=$probe" 2>/dev/null || true
    "${curl[@]}" -o /dev/null "$E/api/v1/portal/me/files/00000000-0000-4000-8000-000000000000/content?token=$probe" 2>/dev/null || true
    sleep 1
    if $DC logs --no-log-prefix --since 2m nginx 2>&1 | grep -q "$probe"; then
        die "a query string reached Nginx's access log"
    fi
    # The screens: each app's page with its assets under the base path, a screen route falls back
    # to it, and the security headers apply there too (an add_header in a location replaces the
    # server's).
    local page app path src
    # The patient portal's base is fixed at /portal/ (frontend/vite.portal.config.ts), so it is
    # served on a host of its own only; under a base path its assets would point outside.
    for app in "/ /patients $B/assets/" "/clinician/ /clinician/op-queue $B/clinician/assets/" \
               "/portal/ /portal/appointments /portal/assets/"; do
        set -- $app
        page="$("${curl[@]}" "$E$1")"
        case "$page" in *'<div id="root"'*) ;; *) die "$1 does not serve its screens" ;; esac
        case "$page" in *"\"$3"*) ;; *) die "$1's assets are not under $3" ;; esac
        [ "$("${curl[@]}" "$E$2")" = "$page" ] || die "the screen route $2 does not get $1's index.html"
        # Every script the page loads is served as JavaScript, not the page's fallback HTML (a file
        # left out of the image, such as public/theme-init.js, falls back to index.html).
        for src in $(printf '%s' "$page" | grep -o '<script[^>]* src="[^"]*"' | sed 's/.* src="\([^"]*\)"/\1/'); do
            case "$("${curl[@]}" -o /dev/null -w '%{content_type}' "$E${src#"$B"}")" in
                *javascript*) ;;
                *) die "$1 loads $src, which is not served as JavaScript" ;;
            esac
        done
        headers="$("${curl[@]}" -o /dev/null -D - "$E$1")"
        for h in "content-security-policy: default-src 'self'" "x-frame-options: DENY" \
                 "strict-transport-security: $SHRI_HSTS" "cache-control: no-store"; do
            printf '%s' "$headers" | tr -d '\r' | grep -qi "^$h" || die "$1 is missing the header: $h"
        done
        # Inline scripts are allowed on Keycloak's pages only, never on ours; a script-src only for
        # Jitsi's script from the video origin (script_src_ok).
        script_src_ok "$headers" \
            || die "$1's Content-Security-Policy has a script-src other than the video origin's: only Keycloak's pages may run inline scripts"
    done
    # Keycloak's sign-in page keeps the security headers, with its own policy (nginx /kc/).
    headers="$("${curl[@]}" -o /dev/null -D - "$E/kc/realms/shri-staff/account")" || true
    for h in "content-security-policy: default-src 'self'; script-src 'self' 'unsafe-inline'" \
             "x-frame-options: DENY" "strict-transport-security: $SHRI_HSTS"; do
        printf '%s' "$headers" | tr -d '\r' | grep -qi "^$h" || die "Keycloak's pages are missing the header: $h"
    done
    printf '%s' "$headers" | tr -d '\r' | grep -i "^content-security-policy:" | grep -q "frame-ancestors 'none'" \
        || die "Keycloak's pages may be framed (frame-ancestors)"
    # Without the authenticator code (SHRI_DEMO_SKIP_AUTH_CODE), every sign-in must leave a record:
    # both realms store their sign-in events.
    if [ "${SHRI_DEMO_SKIP_AUTH_CODE:-false}" = true ]; then
        KC_URL="http://127.0.0.1:${SHRI_KC_ADMIN_PORT:-8081}/kc" KC_ADMIN="$KEYCLOAK_ADMIN" \
            KC_ADMIN_PASSWORD="$KEYCLOAK_ADMIN_PASSWORD" DEMO_PASSWORD="$DEMO_PASSWORD" \
            DEMO_EVENTS_CHECK_ONLY=1 sh "$REPO/infra/keycloak/reset-demo-users.sh" \
            || die "the authenticator code is skipped, but sign-in events aren't stored in both realms"
    fi
    # The release, as signed-in users see it (Q31: GET /auth/session's build, never before sign-in):
    # the API's own stamp, read inside its container, names this release.
    local stamp
    stamp="$($DC exec -T api python -c 'from app.core.config import get_settings; print(get_settings().build_commit_short or "")' 2>/dev/null | tr -d '\r')"
    case "$SHRI_RELEASE" in "$stamp"*) [ -n "$stamp" ] ;; *) false ;; esac \
        || die "the API's build stamp (GET /auth/session) is '${stamp:-none}', not release $SHRI_RELEASE"
    # Q31: the commit is shown to signed-in users only. The screens' bundles load before sign-in, so
    # they shouldn't carry it; warn (not fail) until they read it from /auth/session (Minalini).
    for app in front-office clinician; do
        if $DC exec -T nginx sh -c "grep -q 'commit $SHRI_RELEASE' /srv/shri-web/$app/assets/*.js"; then
            say "Q31: the $app screens carry the release commit before sign-in; they should read it from GET /auth/session"
        fi
    done
    # Nothing of ours listens beyond 127.0.0.1, except our edge on a host of our own and, with
    # video visits, the ports video needs (public_mapping_ok).
    local mapping
    while read -r mapping; do
        [ -n "$mapping" ] || continue
        public_mapping_ok "$mapping" || die "a port of ours is open beyond 127.0.0.1: $mapping"
    done < <(docker ps --filter "label=com.docker.compose.project=$PROJECT" --format '{{.Ports}}' \
        | tr ',' '\n' | sed 's/^ *//' | grep -- '->' || true)
    # Mailpit: on a demo host, its one published port is the UI on 127.0.0.1 (never its SMTP
    # port, never another address), and the UI and its API refuse anyone without the demo-admin
    # password. Anywhere else it must not run at all.
    local mp_maps mp_code
    mp_maps="$(docker ps --filter "label=com.docker.compose.project=$PROJECT" \
        --filter "label=com.docker.compose.service=mailpit" --format '{{.Ports}}' \
        | tr ',' '\n' | sed 's/^ *//' | grep -- '->' || true)"
    if [ "${SHRI_DEMO:-false}" = true ]; then
        [ "$mp_maps" = "127.0.0.1:$SHRI_MAILPIT_UI_PORT->8025/tcp" ] \
            || die "Mailpit must publish only its UI, on 127.0.0.1:$SHRI_MAILPIT_UI_PORT (it has: ${mp_maps:-nothing})"
        local mp="http://127.0.0.1:$SHRI_MAILPIT_UI_PORT$SHRI_MAILPIT_WEBROOT"
        for _ in $(seq 1 30); do
            mp_code="$(curl -sS -o /dev/null -w '%{http_code}' "$mp" 2>/dev/null || true)"
            [ "$mp_code" = 000 ] || break
            sleep 1
        done
        [ "$mp_code" = 401 ] || die "Mailpit's UI answers $mp_code without the demo-admin password (401 expected)"
        # The password reaches curl on stdin (-K -), never its command line.
        curl -fsS -o /dev/null -K - "${mp}api/v1/info" <<<"user = \"demo-admin:$(cat "$SHRI_STATE_DIR/mailpit/ui-password")\"" \
            || die "Mailpit's UI refuses the demo-admin password in $SHRI_STATE_DIR/mailpit/ui-password"
    elif [ -n "$(docker ps -q --filter "label=com.docker.compose.project=$PROJECT" --filter "label=com.docker.compose.service=mailpit")" ]; then
        die "Mailpit runs on a host that isn't a demo host (SHRI_DEMO=false): run deploy.sh up to remove it"
    fi
    if behind_host; then
        # The public address, through the host's Nginx and its real certificate (the system's
        # trust store; CHECK_PUBLIC_CACERT for a test host's own).
        local pub=(curl -fsS ${CHECK_PUBLIC_CACERT:+--cacert "$CHECK_PUBLIC_CACERT"})
        if "${pub[@]}" -o /dev/null "$P/health" 2>/dev/null; then
            [ "$("${pub[@]}" "$P/health")" = '{"status":"ok"}' ] || die "$P/health is not ok"
            # The screens link to /source.tar.gz at the host's root, so it's checked there only
            # when this edge is the root (no base path).
            if [ -z "$B" ]; then
                cmp -s <("${pub[@]}" "$P/source.tar.gz") "$SHRI_SOURCE_DIR/source.tar.gz" \
                    || die "$P/source.tar.gz is not this release's source: rerun deploy.sh host-nginx"
            fi
            [ "$("${pub[@]}" -o /dev/null -w '%{http_code}' -H 'X-Dev-User: md' "$P/api/v1/me" 2>/dev/null || true)" = 401 ] \
                || die "a request with X-Dev-User was not refused at $P"
            "${pub[@]}" "$P/" | grep -q "\"$B/assets/" || die "$P/ does not serve the front office"
            location="$("${pub[@]}" -o /dev/null -w '%{redirect_url}' "$P/api/v1/auth/login")"
            "${pub[@]}" "$location" | grep -q 'id="kc-form-login"' || die "sign-in at $P does not reach Keycloak's page"
            headers="$("${pub[@]}" -o /dev/null -D - "$P/")"
            for h in "strict-transport-security: max-age=" "content-security-policy: default-src 'self'" "x-frame-options: DENY"; do
                printf '%s' "$headers" | tr -d '\r' | grep -qi "^$h" || die "$P/ is missing the header: $h"
            done
            script_src_ok "$headers" || die "$P/ allows inline scripts: only Keycloak's pages may"
            # Keycloak's page through the host: its own policy, still never framed (host-nginx /kc/).
            headers="$("${pub[@]}" -o /dev/null -D - "$location")"
            printf '%s' "$headers" | tr -d '\r' | grep -i "^content-security-policy:" \
                | grep "script-src 'self' 'unsafe-inline'" | grep -q "frame-ancestors 'none'" \
                || die "Keycloak's page at $P doesn't get its policy: rerun deploy.sh host-nginx and install the file (README)"
            printf '%s' "$headers" | tr -d '\r' | grep -qi "^x-frame-options: DENY" \
                || die "Keycloak's page at $P is missing X-Frame-Options"
            if [ "${SHRI_DEMO:-false}" = true ]; then
                # Mailpit's UI at $P/mail/ (host-nginx): the host's password prompt first. Mailpit
                # asks for the same password itself, so an older site file only leaves it unserved.
                headers="$(curl -sS ${CHECK_PUBLIC_CACERT:+--cacert "$CHECK_PUBLIC_CACERT"} -o /dev/null -D - "$P/mail/" 2>/dev/null || true)"
                if printf '%s' "$headers" | tr -d '\r' | grep -qi '^HTTP/[0-9.]* 401'; then
                    printf '%s' "$headers" | tr -d '\r' | grep -qi '^x-robots-tag: noindex' \
                        || die "$P/mail/ is missing X-Robots-Tag: noindex: rerun deploy.sh host-nginx and install the file"
                else
                    say "$P/mail/ doesn't ask for the demo-admin password: the host's Nginx site predates Mailpit (deploy.sh host-nginx, README)"
                fi
            fi
            say "Public address $P: TLS, health, sign-in, headers and the dev header refusal checked"
        else
            say "Public address $P not reachable yet: the host's Nginx site isn't in place (deploy.sh host-nginx, README)"
        fi
    fi
    clamd_check
    say "All checks passed: $P (release $SHRI_RELEASE, ${SHRI_ENVIRONMENT:-staging}, demo ${SHRI_DEMO:-false})"
}

# The upload scanner: clamd answers PING, and VERSION names a signature database (ClamAV x.y/N/date),
# asked from the API's container on the address it scans with (CLAMD_ADDRESS). clamd loads its
# signatures for a minute or two after a start, so this waits up to 3 minutes.
clamd_check() {
    local probe='import os, socket, sys
host, _, port = os.environ.get("CLAMD_ADDRESS", "").rpartition(":")
def ask(cmd):
    with socket.create_connection((host, int(port)), timeout=10) as s:
        s.sendall(b"z" + cmd + b"\0")
        out = b""
        while not out.endswith(b"\0"):
            chunk = s.recv(4096)
            if not chunk:
                break
            out += chunk
        return out.rstrip(b"\0").decode()
if ask(b"PING") != "PONG":
    sys.exit("no PONG")
version = ask(b"VERSION")
parts = version.split("/")
if len(parts) < 3 or not parts[1].isdigit():
    sys.exit("no signature database")
print(version)'
    local out=""
    for _ in $(seq 1 36); do
        out="$($DC exec -T api python -c "$probe" 2>/dev/null)" && break
        out=""; sleep 5
    done
    [ -n "$out" ] || die "the upload scanner (clamd at CLAMD_ADDRESS) did not answer PING with a signature database: no upload can become clean"
    say "Upload scanner: $out"
}

# Behind a shared host's Nginx: writes the site file for it into SHRI_STATE_DIR/host-nginx/, with
# our edge's certificate for the local hop. Someone with sudo installs them once (README).
host_nginx() {
    behind_host || die "host-nginx is for SHRI_SITE_URL (behind a shared host's Nginx)"
    local dir="$SHRI_STATE_DIR/host-nginx" cert key file listen=""
    mkdir -p "$dir"
    cp "$TLS_CERT_FILE" "$dir/upstream.crt"
    cert="${HOST_TLS_CERT:-/etc/letsencrypt/live/$SHRI_HOSTNAME/fullchain.pem}"
    key="${HOST_TLS_KEY:-/etc/letsencrypt/live/$SHRI_HOSTNAME/privkey.pem}"
    # This host's access log for our paths: the path only, never a query string (sign-in codes,
    # download tokens, Keycloak's action links; D13, D105), as our edge logs (shri.conf.template).
    # The format is defined once at http level (log-format.conf, installed in conf.d), since the
    # path mode's file is included inside the host's own server block, where none can be.
    local log="access_log /var/log/nginx/$PROJECT.access.log shri_no_query;"
    cat >"$dir/log-format.conf" <<'EOF'
# Shri Health: the host's access log without query strings (deploy.sh host-nginx). Install once
# at http level, /etc/nginx/conf.d/shri-log-format.conf; the same file for every Shri project.
# D132, D13: the DICOMweb proxy's study, series and instance UIDs never reach the log (the path
# ends at /dicomweb/...), nor does any page's query string through the Referer (the viewer's page
# URL names studies). The capture names are prefixed: map captures are global variables.
map $uri $shri_log_uri {
    # D96: the public pre-registration form's practice link code is a secret; never logged.
    "~^(?<shri_log_pre>.*/portal/practices)/[^/]+(?<shri_log_post>.*)$" "${shri_log_pre}/...${shri_log_post}";
    "~^(?<shri_log_keep>.*/dicomweb)/" "${shri_log_keep}/...";
    default $uri;
}
map $http_referer $shri_log_referer {
    "~^(?<shri_log_ref>[^?]*)" $shri_log_ref;
    default "";
}
log_format shri_no_query '$remote_addr - $remote_user [$time_local] "$request_method $shri_log_uri $server_protocol" '
                         '$status $body_bytes_sent "$shri_log_referer" "$http_user_agent"';
EOF
    local proxy
    proxy="$(cat <<EOF
        # Shri Health ($PROJECT, release $SHRI_RELEASE): written by deploy.sh host-nginx.
        $log
        proxy_pass https://127.0.0.1:$SHRI_HTTPS_PORT/;
        proxy_redirect off;               # ours are relative or already public
        proxy_http_version 1.1;
        proxy_ssl_server_name on;         # our edge's own certificate, checked on this local hop
        proxy_ssl_name $SHRI_HOSTNAME;
        proxy_ssl_verify on;
        proxy_ssl_trusted_certificate /etc/nginx/shri/$PROJECT-upstream.crt;
        proxy_set_header Host $SHRI_HOSTNAME;
        proxy_set_header X-Forwarded-For \$remote_addr;   # replaced, never appended: no spoofing
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header Connection "";
        proxy_set_header X-Dev-User "";               # never from outside (our edge strips them too)
        proxy_set_header X-Dev-Patient "";
        proxy_set_header X-Dev-Patient-Clinic "";
        proxy_buffering off;                          # live updates (Server-Sent Events)
        proxy_read_timeout 1h;
        client_max_body_size 25m;
        # The headers browsers get are this host's, the same as our edge's: HSTS without
        # includeSubDomains (the host's other names aren't ours), our CSP and the rest.
        proxy_hide_header Strict-Transport-Security;
        proxy_hide_header Content-Security-Policy;
        proxy_hide_header X-Frame-Options;
        proxy_hide_header X-Content-Type-Options;
        proxy_hide_header Referrer-Policy;
        add_header Strict-Transport-Security "max-age=31536000" always;
        add_header Content-Security-Policy "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'" always;
        add_header X-Frame-Options "DENY" always;
        add_header X-Content-Type-Options "nosniff" always;
        add_header Referrer-Policy "no-referrer" always;
EOF
)"
    # Keycloak's pages (/kc/) get Keycloak's policy, as our edge gives them (nginx/shri.conf.template:
    # its inline scripts carry per-request values, so 'unsafe-inline' for them only); the full
    # path goes through unchanged.
    local kc_proxy
    kc_proxy="$(printf '%s\n' "$proxy" \
        | sed "s|proxy_pass https://127.0.0.1:$SHRI_HTTPS_PORT/;|proxy_pass https://127.0.0.1:$SHRI_HTTPS_PORT/kc/;|; \
               s|add_header Content-Security-Policy \"default-src 'self'; img-src|add_header Content-Security-Policy \"default-src 'self'; script-src 'self' 'unsafe-inline'; img-src|; \
               s|frame-ancestors 'none'; base-uri 'self'; form-action 'self'\" always;|frame-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'\" always;|")"
    printf '%s' "$kc_proxy" | grep -q "proxy_pass https://127.0.0.1:$SHRI_HTTPS_PORT/kc/;" \
        && printf '%s' "$kc_proxy" | grep -q "script-src 'self' 'unsafe-inline'" \
        || die "host-nginx: could not build the /kc/ block"
    # The image viewer (D132) keeps our edge's own policy and framing (nginx/shri.conf.template:
    # 'unsafe-eval' and WebAssembly for this path only, framed by the doctors' portal only), not this
    # host's stricter one, which would stop it. Its path goes to our edge's /clinician/viewer/.
    local viewer_proxy
    viewer_proxy="$(printf '%s\n' "$proxy" \
        | sed "s|proxy_pass https://127.0.0.1:$SHRI_HTTPS_PORT/;|proxy_pass https://127.0.0.1:$SHRI_HTTPS_PORT/clinician/viewer/;|; \
               /proxy_hide_header Content-Security-Policy;/d; /add_header Content-Security-Policy /d; \
               /proxy_hide_header X-Frame-Options;/d; /add_header X-Frame-Options /d")"
    if ! grep -q "proxy_pass https://127.0.0.1:$SHRI_HTTPS_PORT/clinician/viewer/;" <<<"$viewer_proxy" \
            || grep -q "Content-Security-Policy\|X-Frame-Options" <<<"$viewer_proxy"; then
        die "host-nginx: could not build the image viewer's block"
    fi
    # With video visits (D134, a host of its own only), the screens that open them, /clinician/ and
    # /portal/, keep our edge's policy, which allows Jitsi's script and frame from the video origin
    # only. The path goes through unchanged (proxy_pass without a path).
    local video_pages=""
    if [ "${SHRI_VIDEO:-false}" = true ]; then
        local as_is edge_csp
        as_is="$(printf '%s\n' "$proxy" | sed "s|proxy_pass https://127.0.0.1:$SHRI_HTTPS_PORT/;|proxy_pass https://127.0.0.1:$SHRI_HTTPS_PORT;|")"
        edge_csp="$(printf '%s\n' "$as_is" | sed "/proxy_hide_header Content-Security-Policy;/d; /add_header Content-Security-Policy /d")"
        if ! grep -q "proxy_pass https://127.0.0.1:$SHRI_HTTPS_PORT;" <<<"$as_is" \
                || grep -q "Content-Security-Policy" <<<"$edge_csp"; then
            die "host-nginx: could not build the video screens' blocks"
        fi
        video_pages="$(cat <<EOF
    location ^~ /clinician/ {
$edge_csp
    }

    location ^~ /portal/ {
$edge_csp
    }
EOF
)"
    fi
    # Mailpit's UI at <base path>/mail/, on a demo host only: the host's Nginx asks for the
    # demo-admin password (the htpasswd hash only, copied here; the password stays in the state
    # dir), and Mailpit checks it again. Its webroot is this path, so the path goes through as is.
    local mail=""
    rm -f "$dir/mail.htpasswd"
    if [ "${SHRI_DEMO:-false}" = true ]; then
        (umask 077; cp "$SHRI_MAILPIT_AUTH_FILE" "$dir/mail.htpasswd")
        mail="$(cat <<EOF
location ^~ $SHRI_MAILPIT_WEBROOT {
    # Mailpit, the demo mail catcher ($PROJECT, demo host only): written by deploy.sh host-nginx.
    $log
    auth_basic "Shri-AI Health demo mail";
    auth_basic_user_file /etc/nginx/shri/$PROJECT-mail.htpasswd;
    proxy_pass http://127.0.0.1:$SHRI_MAILPIT_UI_PORT;   # no URI: Mailpit's webroot is $SHRI_MAILPIT_WEBROOT
    proxy_redirect off;
    proxy_http_version 1.1;
    proxy_set_header Host \$host;                     # its live updates (WebSocket) check the origin
    proxy_set_header Upgrade \$http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header X-Forwarded-For \$remote_addr;
    proxy_set_header X-Forwarded-Proto https;
    proxy_set_header X-Dev-User "";
    proxy_set_header X-Dev-Patient "";
    proxy_set_header X-Dev-Patient-Clinic "";
    proxy_buffering off;
    proxy_read_timeout 1h;
    client_max_body_size 1m;
    proxy_hide_header Cache-Control;
    proxy_hide_header X-Frame-Options;
    proxy_hide_header X-Robots-Tag;
    add_header Cache-Control "no-store" always;
    add_header X-Robots-Tag "noindex, nofollow" always;
    add_header Strict-Transport-Security "max-age=31536000" always;
    add_header X-Frame-Options "SAMEORIGIN" always;   # its message preview is a same-origin frame
    add_header X-Content-Type-Options "nosniff" always;
    add_header Referrer-Policy "no-referrer" always;
}

EOF
)"
    fi
    [ "$SHRI_PUBLIC_PORT" = 443 ] || listen="$SHRI_PUBLIC_PORT"
    if [ -z "$SHRI_BASE_PATH" ]; then
        file="$dir/$SHRI_HOSTNAME.conf"
        {
            echo "# $SHRI_HOSTNAME -> Shri Health on 127.0.0.1:$SHRI_HTTPS_PORT (a host of its own; README)."
            echo "# Install: /etc/nginx/sites-available/$SHRI_HOSTNAME, linked from sites-enabled."
            [ -n "$listen" ] || cat <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name $SHRI_HOSTNAME;
    $log
    location /.well-known/acme-challenge/ { root /var/www/html; }
    location / { return 301 https://\$host\$request_uri; }
}

EOF
        } >"$file"
        cat >>"$file" <<EOF
server {
    listen ${listen:-443} ssl http2;
    listen [::]:${listen:-443} ssl http2;
    server_name $SHRI_HOSTNAME;
    ssl_certificate     $cert;
    ssl_certificate_key $key;
    ssl_protocols TLSv1.2 TLSv1.3;
    server_tokens off;
    $log

$mail
    location ^~ /clinician/viewer/ {
$viewer_proxy
    }

$video_pages
    location ^~ /kc/ {
$kc_proxy
    }

    location / {
$proxy
    }
}
EOF
    else
        file="$dir/$SHRI_HOSTNAME$(printf '%s' "$SHRI_BASE_PATH" | tr / -).locations.conf"
        cat >"$file" <<EOF
# https://$SHRI_HOSTNAME$SHRI_BASE_PATH/ -> Shri Health on 127.0.0.1:$SHRI_HTTPS_PORT (a path under
# a shared host; README "Two ways to serve it": read its security notes). Install: include this
# file INSIDE the existing "listen 443 ssl" server block of $SHRI_HOSTNAME, never the port 80 one.
location = $SHRI_BASE_PATH {
    $log
    return 301 $SHRI_BASE_PATH/;
}

$mail
location ^~ $SHRI_BASE_PATH/clinician/viewer/ {
$viewer_proxy
}

location ^~ $SHRI_BASE_PATH/kc/ {
$kc_proxy
}

location ^~ $SHRI_BASE_PATH/ {
$proxy
}
EOF
    fi
    say "Wrote $file, $dir/upstream.crt and $dir/log-format.conf (README: the one-time sudo commands)"
    [ -z "$mail" ] || say "and $dir/mail.htpasswd for Mailpit's /mail/ (demo host; README: Mailpit)"
    # Video visits (D134): Jitsi's web client on its own public port of this hostname, forwarded
    # to our edge's loopback-only video port. Join links carry a short-lived room token in the
    # query, so this server logs nothing; websockets (XMPP, the bridge) pass through.
    rm -f "$dir/$SHRI_HOSTNAME.video.conf" "$dir/${SHRI_VIDEO_HOSTNAME:-none}.conf"
    if [ "${SHRI_VIDEO:-false}" = true ] && [ -n "$SHRI_VIDEO_HOSTNAME" ]; then
        local vcert="${HOST_VIDEO_TLS_CERT:-/etc/letsencrypt/live/$SHRI_VIDEO_HOSTNAME/fullchain.pem}"
        local vkey="${HOST_VIDEO_TLS_KEY:-/etc/letsencrypt/live/$SHRI_VIDEO_HOSTNAME/privkey.pem}"
        cat >"$dir/$SHRI_VIDEO_HOSTNAME.conf" <<EOF
# https://$SHRI_VIDEO_HOSTNAME/ -> Shri Health's video edge on 127.0.0.1:$SHRI_VIDEO_LOCAL_PORT (D134).
# Install: /etc/nginx/sites-available/$SHRI_VIDEO_HOSTNAME, linked from sites-enabled, in place of
# any other site with this server_name. Join links carry a short-lived room token: nothing is logged.
map \$http_upgrade \$shri_video_upgrade { default upgrade; '' close; }
server {
    listen 80;
    listen [::]:80;
    server_name $SHRI_VIDEO_HOSTNAME;
    access_log off;
    location /.well-known/acme-challenge/ { root /var/www/html; }
    location / { return 301 https://\$host\$request_uri; }
}

server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name $SHRI_VIDEO_HOSTNAME;
    ssl_certificate     $vcert;
    ssl_certificate_key $vkey;
    ssl_protocols TLSv1.2 TLSv1.3;
    server_tokens off;
    access_log off;
    location / {
        proxy_pass https://127.0.0.1:$SHRI_VIDEO_LOCAL_PORT;
        proxy_http_version 1.1;
        proxy_ssl_server_name on;
        proxy_ssl_name $SHRI_HOSTNAME;
        proxy_ssl_verify on;
        proxy_ssl_trusted_certificate /etc/nginx/shri/$PROJECT-upstream.crt;
        proxy_set_header Host $SHRI_VIDEO_HOSTNAME;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection \$shri_video_upgrade;
        proxy_set_header X-Forwarded-For \$remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_read_timeout 1h;
        proxy_buffering off;
        proxy_hide_header Strict-Transport-Security;
        add_header Strict-Transport-Security "max-age=31536000" always;
        add_header Referrer-Policy "no-referrer" always;
    }
}
EOF
        say "and $dir/$SHRI_VIDEO_HOSTNAME.conf for video visits on https://$SHRI_VIDEO_HOSTNAME (README: video visits)"
    elif [ "${SHRI_VIDEO:-false}" = true ]; then
        cat >"$dir/$SHRI_HOSTNAME.video.conf" <<EOF
# https://$SHRI_HOSTNAME:$SHRI_VIDEO_PORT/ -> Shri Health's video edge on 127.0.0.1:$SHRI_VIDEO_LOCAL_PORT
# (D134). Install next to $SHRI_HOSTNAME's site file, in sites-available and sites-enabled.
map \$http_upgrade \$shri_video_upgrade { default upgrade; '' close; }
server {
    listen $SHRI_VIDEO_PORT ssl http2;
    listen [::]:$SHRI_VIDEO_PORT ssl http2;
    server_name $SHRI_HOSTNAME;
    ssl_certificate     $cert;
    ssl_certificate_key $key;
    ssl_protocols TLSv1.2 TLSv1.3;
    server_tokens off;
    access_log off;
    location / {
        proxy_pass https://127.0.0.1:$SHRI_VIDEO_LOCAL_PORT;
        proxy_http_version 1.1;
        proxy_ssl_server_name on;
        proxy_ssl_name $SHRI_HOSTNAME;
        proxy_ssl_verify on;
        proxy_ssl_trusted_certificate /etc/nginx/shri/$PROJECT-upstream.crt;
        proxy_set_header Host $SHRI_HOSTNAME;
        proxy_set_header Upgrade \$http_upgrade;
        proxy_set_header Connection \$shri_video_upgrade;
        proxy_set_header X-Forwarded-For \$remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_read_timeout 1h;
        proxy_buffering off;
        proxy_hide_header Strict-Transport-Security;
        add_header Strict-Transport-Security "max-age=31536000" always;
        add_header Referrer-Policy "no-referrer" always;
    }
}
EOF
        say "and $dir/$SHRI_HOSTNAME.video.conf for video visits on port $SHRI_VIDEO_PORT (README: video visits)"
    fi
}

# The source every user is offered (AGPL-3.0 §13; D76, D87): the committed files of the commit
# being deployed, never the working tree's other files, as <dir>/source.tar.gz with the top folder
# shri-health/. Archived from the commit's tree, so the archive doesn't carry the commit's ID:
# the pages before sign-in link to it, and the exact build is shown to signed-in users only (Q31).
# Written beside and then moved, so the edge never serves half a file.
source_archive() {  # source_archive <repo> <dir>
    mkdir -p "$2"
    git -C "$1" archive --format=tar.gz --prefix=shri-health/ -o "$2/.source.tar.gz.new" 'HEAD^{tree}' \
        && chmod 644 "$2/.source.tar.gz.new" && mv -f "$2/.source.tar.gz.new" "$2/source.tar.gz"
}

up() {
    say "Release $SHRI_RELEASE to $SHRI_PUBLIC_URL"
    if [ -n "$(git -C "$REPO" status --porcelain --untracked-files=no)" ]; then
        die "the checkout has uncommitted changes: deploy a commit"
    fi
    guard_ours
    say "Source of this release for /source.tar.gz (D76, D87)"
    source_archive "$REPO" "$SHRI_SOURCE_DIR" || die "could not write the source archive"
    say "Images: third-party ones pinned by digest, ours built from this commit"
    $DC pull --quiet --ignore-buildable
    $DC build --quiet postgres keycloak api nginx
    say "Database and OpenBao"
    $DC up -d postgres openbao
    unseal
    video_secrets
    say "The rest of the stack"
    # The one-shot setups (buckets, Keycloak's database) are safe to repeat; SeaweedFS reports
    # healthy a little before its filer listens, so a first try can lose that race.
    for attempt in 1 2 3; do
        $DC up -d --remove-orphans && break
        [ "$attempt" = 3 ] && die "the stack did not start; see: $DC logs"
        echo "deploy: starting again in 10 seconds (attempt $attempt of 3)" >&2
        sleep 10
    done
    # Nginx renders its template only when it starts, and compose doesn't restart it for a
    # changed mounted file: recreate it so this commit's template (and certificate) is what runs.
    $DC up -d --no-deps --force-recreate nginx
    # A host that stopped being a demo host: compose leaves a service of an inactive profile
    # running, so Mailpit (and the mail it caught) is removed here.
    if [ "${SHRI_DEMO:-false}" != true ]; then
        $DC rm --stop --force mailpit >/dev/null 2>&1 || true
    fi
    say "Migrations (shri_migrator)"
    migrate
    sync_clients
    if [ "${SHRI_DEMO:-false}" = true ]; then
        demo_reset
    fi
    check
}

restore_check() {
    # A restore drill without touching the live database: the newest dump of $POSTGRES_DB (or
    # the one given) into a throwaway database, Anand's restore_db.sh, his server_check against
    # it, then the throwaway database is dropped, whatever happened. Read-only for the live data.
    local dump="${1:-}" dir="${SHRI_BACKUP_DIR:-$SHRI_STATE_DIR/backups}"
    local target="shri_restore_check_$(date +%s)" rc=0
    if [ -z "$dump" ]; then
        dump="$(ls -1t "$dir/$POSTGRES_DB"-*.dump 2>/dev/null | head -n 1 || true)"
    fi
    [ -n "$dump" ] && [ -s "$dump" ] \
        || die "no backup to check (looked in $dir); make one with backend/app/db/tools/backup_db.sh"
    say "Restore check: $(basename "$dump") into the throwaway database $target"
    PGPASSWORD="$POSTGRES_PASSWORD" RESTORE_CONFIRM="$target" \
        PSQL="$DC exec -T -e PGPASSWORD postgres psql" \
        PG_RESTORE="$DC exec -T -e PGPASSWORD postgres pg_restore" \
        bash "$REPO/backend/app/db/tools/restore_db.sh" -U "$POSTGRES_USER" "$dump" "$target" || rc=$?
    if [ "$rc" = 0 ]; then
        SERVER_CHECK_DATABASE_URL="postgresql+psycopg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@postgres:5432/${target}" \
            $DC run --rm --no-deps -T -e SERVER_CHECK_DATABASE_URL --entrypoint python api \
            -m app.db.tools.server_check ${SERVER_CHECK_PATIENTS:+--patients "$SERVER_CHECK_PATIENTS"} || rc=$?
    fi
    $DC exec -T postgres sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -q -h 127.0.0.1 -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS \"$1\" WITH (FORCE)"' _ "$target" \
        || die "could not drop the throwaway database $target: drop it by hand"
    [ "$rc" = 0 ] || die "restore check FAILED (exit $rc): the backup doesn't restore cleanly"
    say "Restore check passed: $(basename "$dump") restores and passes server_check ($target dropped)"
}

USAGE="usage: deploy.sh {init-env|up|check|reset|down|host-nginx|maintain|maintenance-timer} SETTINGS_FILE, or deploy.sh restore-check SETTINGS_FILE [DUMP]"
if [ "${1:-}" = restore-check ]; then
    [ $# -eq 2 ] || [ $# -eq 3 ] || die "$USAGE"
    load_env "$2"; restore_check "${3:-}"; exit 0
fi
[ $# -eq 2 ] || die "$USAGE"
case "$1" in
    init-env) init_env "$2" ;;
    up) load_env "$2"; up ;;
    check) load_env "$2"; check ;;
    reset) load_env "$2"; reset ;;
    down) load_env "$2"; $DC down ;;
    host-nginx) load_env "$2"; host_nginx ;;
    maintain) load_env "$2"; maintain ;;
    maintenance-timer) load_env "$2"; maintenance_timer ;;
    *) die "$USAGE" ;;
esac
