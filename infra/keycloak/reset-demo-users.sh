#!/bin/sh
# The demo accounts (D95, demo on 20 Nov): four staff users in shri-staff and four patients in
# shri-patients (the demo visit's patient, and three portal accounts for self-booking, D108), each with a FIXED Keycloak user ID, so Anand's seed (#85) can link them to
# app_user, user_role and portal_account rows that never change. Synthetic people only.
#
#   KC_URL=https://localhost:8443/kc KC_ADMIN=admin KC_ADMIN_PASSWORD=... DEMO_PASSWORD=... \
#       sh infra/keycloak/reset-demo-users.sh
#
# Safe to run again, and run by every demo `up` and `reset`: a missing user is created as below
# (fixed ID, the password DEMO_PASSWORD, the one-time code to set up at the first sign-in); an
# existing one keeps its password and its authenticator, so presenters don't enrol again between
# rehearsals, and is enabled again (the demo disables one in the console, D101) and given the
# names below (a skipped import would keep older ones, such as the digit names). Multi-factor
# stays required either way. DEMO_USERS_RECREATE=1 puts every user back exactly as below
# instead (the password reset, the authenticator removed): for a lost phone or password.
# The password comes from the environment, never from this file; it must meet the realms' policy
# (at least 12 characters, not the username or email).
# The patient realm is skipped, with a note, until it exists (#148).
#
# DEMO_SKIP_AUTH_CODE=1 (deploy.sh, SHRI_DEMO_SKIP_AUTH_CODE, demo servers only): sign-in is the
# username and password alone. The one-time code step of both realms' browser flows is set to
# DISABLED and the demo users are asked for no authenticator. Without it, the step is set back
# to REQUIRED, so taking the setting out restores multi-factor at the next up or reset. The realm
# files (and so every other environment) always require the code.
# While the code is skipped, every sign-in must leave a record: both realms store their sign-in
# events (LOGIN, LOGIN_ERROR; the realm files have them on, and this turns them back on if they
# were switched off in the console), and DEMO_EVENTS_CHECK_ONLY=1 (deploy.sh check) only verifies
# that, failing otherwise. Keycloak's events name the user, client and IP, never a token.
#
# Needs curl and sed only. No secret is ever printed or put on a command line (where `ps` would
# show it): the admin password and the admin token reach curl through stdin or a private
# temporary file (mode 600, removed on exit), and DEMO_PASSWORD through the request body.
set -eu

: "${KC_URL:?set KC_URL, e.g. https://localhost:8443/kc}"
: "${KC_ADMIN:?set KC_ADMIN}" "${KC_ADMIN_PASSWORD:?set KC_ADMIN_PASSWORD}"
: "${DEMO_PASSWORD:?set DEMO_PASSWORD (at least 12 characters)}"
if [ "${#DEMO_PASSWORD}" -lt 12 ]; then
    echo "DEMO_PASSWORD must be at least 12 characters (the realms' password policy)" >&2
    exit 1
fi
case "$DEMO_PASSWORD" in *'"'*|*'\'*)
    echo "DEMO_PASSWORD may not contain a double quote or a backslash" >&2; exit 1 ;;
esac

# Fixed IDs: never change them, the seed and the demo script refer to them (#85).
# Names (D112 as amended): realistic invented names, the same as the seed's (backend/app/db/seed/
# demo.py DEMO_USERS), so a person has one name on every screen, in sign-in and in Keycloak's
# emails (Vimal, #85 7582799516). The doctor matches the seed's practitioner.
FD_ID=bfb3e893-5380-4260-b1b9-420ee3a9e6e4
MA_ID=8474b553-c2bb-4a7b-a098-cc4bfdf5f4ac
MD_ID=490ef6d1-2e36-40ed-88eb-132538695ad9
ADM_ID=9a805285-df36-4ce9-abcc-3844ab784dfa
# The per-role AI switches' demo logins (D125, D128; Vimal on #85, 7312486435).
RN_ID=d8a2e2bc-cd5f-4f30-9869-91c0089c4918
APP_ID=06d3f1e1-3f3e-4c07-93a3-79c73a1579bf
PATIENT_ID=8e477695-3ea5-4082-8765-2b8edee9123c
# The portal accounts for self-booking (D108 as amended, D112 as amended: realistic invented
# names). The IDs are the seed's (backend/app/db/seed/demo.py PORTAL_USERS, #293), which links
# them to portal_account rows. D147 (1): each signs in with a short name (patient1 to patient4,
# Vimal's choice on #85, 31 Dec; the seed lists the same),
# or with the email, which is the one on the chart: the seed's own domain, starter.EMAIL_DOMAIN.
LINDA_ID=0c68d15e-31b0-5304-a9cd-45249750cd9f
JAMES_ID=feaa8ff7-9d2e-5daf-b8e3-f3cc17cf4884
MARIA_ID=34cc0a76-1f26-52fd-b018-999c7099a876
PATIENT_EMAIL_DOMAIN=patients.shri-ai.org

CURL="curl -sS --fail-with-body"
[ "${KC_INSECURE:-}" = 1 ] && CURL="$CURL -k"  # the local self-signed certificate only

# A value inside a double-quoted curl config string: backslash and quote escaped.
quoted() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }

token=$(printf 'data-urlencode = "password=%s"\n' "$(quoted "$KC_ADMIN_PASSWORD")" \
    | $CURL -K - -d grant_type=password -d client_id=admin-cli --data-urlencode "username=$KC_ADMIN" \
        "$KC_URL/realms/master/protocol/openid-connect/token" \
    | sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p')
[ -n "$token" ] || { echo "Could not sign in to Keycloak's admin API" >&2; exit 1; }

# The token for the calls below, in a file only this user can read, removed however we exit.
auth=$(mktemp)
renaming=''  # a realm whose username edits sign_in_names turned on; always turned off again
done_() {
    [ -z "$renaming" ] || $CURL -o /dev/null -K "$auth" -X PUT -H "Content-Type: application/json" \
        -d '{"editUsernameAllowed":false}' "$KC_URL/admin/realms/$renaming" || true
    rm -f "$auth"
}
trap done_ EXIT INT TERM
chmod 600 "$auth"
printf 'header = "Authorization: Bearer %s"\n' "$token" > "$auth"
unset token

if [ "${DEMO_SKIP_AUTH_CODE:-}" = 1 ]; then ACTIONS='' CODE=DISABLED; else ACTIONS='"CONFIGURE_TOTP"' CODE=REQUIRED; fi

# realm flow-alias: the browser flow's one-time code step, REQUIRED or DISABLED as above.
code_step() {
    flow=$(printf '%s' "$2" | sed 's/ /%20/g')
    steps=$($CURL -K "$auth" "$KC_URL/admin/realms/$1/authentication/flows/$flow/executions" \
        | sed 's/},{/}\n{/g; s/^\[//; s/\]$//')
    step=$(printf '%s\n' "$steps" | grep '"providerId":"auth-otp-form"' | head -1)
    password=$(printf '%s\n' "$steps" \
        | grep '"providerId":"\(auth-username-password-form\|shri-mobile-number-password-form\)"' \
        | sed -n 's/.*"priority":\([0-9]*\).*/\1/p' | head -1)
    [ -n "$step" ] && [ -n "$password" ] \
        || { echo "$1: no password and one-time code steps in '$2'" >&2; exit 1; }
    # The whole step goes back with its requirement set and its place right after the password
    # form: Keycloak takes a PUT as the whole step, so a partial one would reset its priority to
    # 0 and ask for the code before the username, which breaks the sign-in page (400).
    step=$(printf '%s' "$step" | sed "s/\"requirement\":\"[A-Z]*\"/\"requirement\":\"$CODE\"/; \
        s/\"priority\":[0-9]*/\"priority\":$((password + 10))/")
    $CURL -o /dev/null -K "$auth" -X PUT -H "Content-Type: application/json" --data-binary @- \
        "$KC_URL/admin/realms/$1/authentication/flows/$flow/executions" <<EOF
$step
EOF
    echo "$1: the one-time code is $CODE"
}

# realm: sign-in events stored (eventsEnabled, with LOGIN among the event types or all of them).
events_ok() {
    $CURL -K "$auth" "$KC_URL/admin/realms/$1/events/config" | tr -d ' \n' \
        | grep '"eventsEnabled":true' | grep -q '"enabledEventTypes":\[\]\|"LOGIN"'
}

# realm: make sure sign-in events are stored, without touching the rest of its event settings.
login_events() {
    if ! events_ok "$1"; then
        config=$($CURL -K "$auth" "$KC_URL/admin/realms/$1/events/config" | tr -d '\n' \
            | sed 's/"eventsEnabled":false/"eventsEnabled":true/')
        printf '%s' "$config" | grep -q '"enabledEventTypes":\[\]\|"LOGIN"' \
            || config=$(printf '%s' "$config" \
                | sed 's/"enabledEventTypes":\[/"enabledEventTypes":["LOGIN","LOGIN_ERROR",/; s/,\]/]/')
        $CURL -o /dev/null -K "$auth" -X PUT -H "Content-Type: application/json" --data-binary @- \
            "$KC_URL/admin/realms/$1/events/config" <<EOF
$config
EOF
    fi
    events_ok "$1" || { echo "$1: sign-in events are not stored" >&2; exit 1; }
    echo "$1: sign-in events are stored (every sign-in without the code is recorded)"
}

if [ "${DEMO_EVENTS_CHECK_ONLY:-}" = 1 ]; then
    for realm in shri-staff shri-patients; do
        events_ok "$realm" || { echo "$realm: sign-in events are not stored" >&2; exit 1; }
    done
    exit 0
fi

# user ID username email first last
user() {
    printf '{"id":"%s","username":"%s","email":"%s","emailVerified":true,"enabled":true,' "$1" "$2" "$3"
    printf '"firstName":"%s","lastName":"%s","requiredActions":[%s],' "$4" "$5" "$ACTIONS"
    printf '"credentials":[{"type":"password","value":"%s","temporary":false}]}' "$DEMO_PASSWORD"
}

import() {  # realm users-json
    existing=SKIP
    [ "${DEMO_USERS_RECREATE:-}" = 1 ] && existing=OVERWRITE
    body=$(printf '{"ifResourceExists":"%s","users":[%s]}' "$existing" "$2")
    $CURL -o /dev/null -K "$auth" -H "Content-Type: application/json" \
        --data-binary @- "$KC_URL/admin/realms/$1/partialImport" <<EOF
$body
EOF
}

# D147 (1): the patient realm signs in with a username or the email, never only the email. On
# a running server the setting is turned off here as well as in the realm file; every account
# keeps its username, password and ID, and the email keeps signing in.
email_not_username() {
    $CURL -o /dev/null -K "$auth" -X PUT -H "Content-Type: application/json" \
        -d '{"registrationEmailAsUsername":false}' "$KC_URL/admin/realms/$1"
}

# realm (user-id username email)...: an existing user gets its short sign-in name and the chart's
# email (D147 (1)); its password, authenticator and ID stay. Keycloak refuses a username change
# while the realm forbids username edits (editUsernameAllowed, false in the realm file), so they
# are allowed only for these calls and turned off again right after, or on any exit (done_).
# A user that doesn't exist yet is left to the import, which creates it with the short name.
sign_in_names() {
    realm=$1; shift
    renaming=$realm
    $CURL -o /dev/null -K "$auth" -X PUT -H "Content-Type: application/json" \
        -d '{"editUsernameAllowed":true}' "$KC_URL/admin/realms/$realm"
    while [ "$#" -ge 3 ]; do
        if $CURL -o /dev/null -K "$auth" "$KC_URL/admin/realms/$realm/users/$1" 2>/dev/null; then
            $CURL -o /dev/null -K "$auth" -X PUT -H "Content-Type: application/json" \
                -d "{\"username\":\"$2\",\"email\":\"$3\",\"emailVerified\":true}" \
                "$KC_URL/admin/realms/$realm/users/$1"
        fi
        shift 3
    done
    $CURL -o /dev/null -K "$auth" -X PUT -H "Content-Type: application/json" \
        -d '{"editUsernameAllowed":false}' "$KC_URL/admin/realms/$realm"
    renaming=''
}

# realm (user-id username email first last mobile)...: D147 (2), each demo patient's account gets
# the mobile number on its chart (the seed's, as E.164 digits; app/core/tests keeps them equal), so
# the patient can sign in with it. Core keeps real patients' numbers; these are the demo's. The
# PUT is the whole account (Keycloak drops attributes a PUT with attributes leaves out), its
# password and authenticator untouched. The realm's user profile must have mobile_number
# (sync-client-urls.py, which deploy.sh runs first); a realm without it keeps no number.
mobile_numbers() {
    realm=$1; shift
    while [ "$#" -ge 6 ]; do
        $CURL -o /dev/null -K "$auth" -X PUT -H "Content-Type: application/json" \
            -d "{\"username\":\"$2\",\"email\":\"$3\",\"emailVerified\":true,\"firstName\":\"$4\",\"lastName\":\"$5\",\"attributes\":{\"mobile_number\":[\"$6\"]}}" \
            "$KC_URL/admin/realms/$realm/users/$1"
        shift 6
    done
}

enable() {  # realm (user-id first last)...: a skipped user may have been disabled in the
    # console (D101), and keeps the names it was created with; both are put back here. Keycloak's
    # PUT changes only the fields sent, so the password and the authenticator stay.
    realm=$1; shift
    # Skipping the code also clears a pending authenticator setup; otherwise a user's required
    # actions stay as they are (one who set up the authenticator isn't asked again).
    extra=''
    [ "${DEMO_SKIP_AUTH_CODE:-}" = 1 ] && extra=',"requiredActions":[]'
    while [ "$#" -ge 3 ]; do
        $CURL -o /dev/null -K "$auth" -X PUT -H "Content-Type: application/json" \
            -d "{\"enabled\":true,\"firstName\":\"$2\",\"lastName\":\"$3\"$extra}" \
            "$KC_URL/admin/realms/$realm/users/$1"
        shift 3
    done
}

import shri-staff "$(user "$FD_ID" demo.frontdesk demo.frontdesk@example.com Gloria Reyes),\
$(user "$MA_ID" demo.ma demo.ma@example.com Kevin Tran),\
$(user "$MD_ID" demo.doctor demo.doctor@example.com Rachel Bennett),\
$(user "$ADM_ID" demo.admin demo.admin@example.com Laura Mitchell),\
$(user "$RN_ID" demo.rn demo.rn@example.com Olivia Bradley),\
$(user "$APP_ID" demo.app demo.app@example.com Maya Sullivan)"
enable shri-staff "$FD_ID" Gloria Reyes "$MA_ID" Kevin Tran "$MD_ID" Rachel Bennett \
    "$ADM_ID" Laura Mitchell "$RN_ID" Olivia Bradley "$APP_ID" Maya Sullivan
code_step shri-staff "shri browser forms"
if [ "${DEMO_SKIP_AUTH_CODE:-}" = 1 ]; then login_events shri-staff; fi
echo "shri-staff: demo.frontdesk ($FD_ID), demo.ma ($MA_ID), demo.doctor ($MD_ID), demo.admin ($ADM_ID), demo.rn ($RN_ID), demo.app ($APP_ID)"

if $CURL -o /dev/null -K "$auth" "$KC_URL/admin/realms/shri-patients" 2>/dev/null; then
    # The patient signs in with the short name or the email (D147 (1)).
    email_not_username shri-patients
    D=$PATIENT_EMAIL_DOMAIN
    sign_in_names shri-patients "$PATIENT_ID" patient4 "hannah.price@$D" \
        "$LINDA_ID" patient1 "linda.thompson@$D" "$JAMES_ID" patient2 "james.wilson@$D" \
        "$MARIA_ID" patient3 "maria.gonzalez@$D"
    import shri-patients "$(user "$PATIENT_ID" patient4 "hannah.price@$D" Hannah Price),\
$(user "$LINDA_ID" patient1 "linda.thompson@$D" Linda Thompson),\
$(user "$JAMES_ID" patient2 "james.wilson@$D" James Wilson),\
$(user "$MARIA_ID" patient3 "maria.gonzalez@$D" Maria Gonzalez)"
    enable shri-patients "$PATIENT_ID" Hannah Price "$LINDA_ID" Linda Thompson \
        "$JAMES_ID" James Wilson "$MARIA_ID" Maria Gonzalez
    mobile_numbers shri-patients \
        "$PATIENT_ID" patient4 "hannah.price@$D" Hannah Price 14085550142 \
        "$LINDA_ID" patient1 "linda.thompson@$D" Linda Thompson 14085550103 \
        "$JAMES_ID" patient2 "james.wilson@$D" James Wilson 14085550104 \
        "$MARIA_ID" patient3 "maria.gonzalez@$D" Maria Gonzalez 14085550107
    code_step shri-patients "shri patient browser forms"
    if [ "${DEMO_SKIP_AUTH_CODE:-}" = 1 ]; then login_events shri-patients; fi
    echo "shri-patients: patient1 Linda Thompson ($LINDA_ID), patient2 James Wilson ($JAMES_ID),"
    echo "  patient3 Maria Gonzalez ($MARIA_ID), patient4 Hannah Price ($PATIENT_ID); each also with the email @$D"
    echo "  or the mobile number on the chart"
else
    echo "shri-patients: the realm doesn't exist yet (#148); skipped"
fi
