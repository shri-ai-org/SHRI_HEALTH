# The test server's edge with the screens (infra/deploy): the frontend built from the deployed
# commit, served by the same pinned Nginx as before. Build context: frontend/ (compose).
#
# The build runs as CI's does (.github/workflows/frontend.yml): Node 24 LTS, `npm ci` from the
# lockfile with no install scripts (frontend/.npmrc), then `npm run build`. Only tracked sources
# are copied, never a local node_modules.

FROM node:24.22.0-slim@sha256:91acba91b842bec0bf7ea6f5e09c644c7ccad72c4996ed9616d861d1c7cd60d4 AS build
# The two screen apps (#243): the front office at the base path's root, the doctors' portal under
# clinician/. SHRI_BASE_PATH is "" for a host of its own (dep.shri-ai.org) or "/dep" under a
# shared host's path (deploy.sh, README "Two ways to serve it"); each app reads its own base
# setting (front-office: BASE_PATH, doctors-portal: PORTAL_BASE), so no app file changes.
ARG SHRI_BASE_PATH=""
# The build stamp: the image has no git, so deploy.sh passes the commit and the day's version.
ARG SHRI_BUILD_COMMIT=""
ARG SHRI_BUILD_DAY_VERSION="0"
# The AI features the screens show (Vite reads VITE_* from the environment at build time; an
# ARG is in the environment of the RUN steps below). "on" shows a feature, anything else hides it;
# deploy.sh passes "on" only for SHRI_DEMO_AI_SCREENS=true on a demo host.
ARG VITE_FEATURE_AI_NOTE_DRAFT=off
ARG VITE_FEATURE_AI_CHART_SUMMARY=off
ARG VITE_FEATURE_AI_ASSISTANT=off
ARG VITE_FEATURE_AI_MORNING_BRIEF=off
ARG VITE_FEATURE_AI_DIFFERENTIAL=off
# Draft with AI on the visit page (#742), doctors' portal: "on" only with SHRI_DEMO_AI_SCREENS=true,
# which needs SHRI_DEMO=true (deploy.sh, as the other AI screens); "off" everywhere else.
ARG VITE_FEATURE_AMBIENT_DRAFT=off
# The scan page's AI findings on a head CT (#832), doctors' portal: "on" only with
# SHRI_DEMO_AI_SCREENS=true, which needs SHRI_DEMO=true (deploy.sh, as the other AI screens).
ARG VITE_FEATURE_SCAN_AI=off
# The patient portal's demo sign-in (D121): "on" only for SHRI_DEMO_SIGN_IN=true on a demo host.
ARG VITE_FEATURE_DEMO_SIGN_IN=off
# The screens' password help (reset by email): "on" only with SHRI_DEMO=true, where Keycloak's
# mail goes to Mailpit (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_PASSWORD_HELP=off
# The doctors' portal's D126 dictation fields (browser speech recognition, until Q37): "on" only
# with SHRI_DEMO=true (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_DICTATION_FIELDS=off
# Lab orders (doctors' portal) and refill requests (patient portal): "on" only with
# SHRI_DEMO=true (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_LAB_ORDERS=off
ARG VITE_FEATURE_REFILL_REQUESTS=off
# History search in the doctors' portal's search bar (#565), the server's to-do notes on My Day
# (#572) and the front office's Administration > AI features (#567): "on" only with
# SHRI_DEMO=true (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_HISTORY_SEARCH=off
ARG VITE_FEATURE_TODO_NOTES=off
ARG VITE_FEATURE_ADMIN_AI_SETTINGS=off
# "Prepare today's note" on the doctors' portal's consultation (#583, D130): "on" only with
# SHRI_DEMO=true (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_PREPARE_NOTE=off
# The visit workspace and its stroke flowsheet panel on the doctors' portal (#635 W17): "on" only
# with SHRI_DEMO=true (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_VISIT_WORKSPACE=off
# The MA's stroke flowsheet at rooming on the front office (#682): "on" only with SHRI_DEMO=true
# (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_STROKE_FLOWSHEET=off
# The one-page consultation layout of the visit workspace (#635 Stage 2): "on" only with
# SHRI_DEMO=true (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_CONSULTATION_V2=off
# Previous notes on the visit (#635 W4, #759), doctors' portal: "on" only with SHRI_DEMO=true (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_PREVIOUS_NOTES=off
# Results comparison (#635 W5, #760), doctors' portal: "on" only with SHRI_DEMO=true (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_RESULTS_COMPARISON=off
# Order sets on the visit's orders (#635 W2, #763), doctors' portal: "on" only with SHRI_DEMO=true (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_ORDER_SETS=off
# Nurse communications (#635 W3, #765), doctors' portal: "on" only with SHRI_DEMO=true (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_NURSE_COMMUNICATION=off
# Procedure notes (#635 W9, #769), doctors' portal: "on" only with SHRI_DEMO=true (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_PROCEDURE_NOTE=off
# Inline drafts on the visit (#635 Stage 2), doctors' portal: "on" only with SHRI_DEMO=true (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_INLINE_DRAFTS=off
# The pre-registration queue (D96), front office: "on" only with SHRI_DEMO=true (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_PRE_REGISTRATION=off
# The new portal theme (#635 Stage 5), patient portal: "off" everywhere for now (deploy.sh); "on" with SHRI_DEMO=true once #475 lands.
ARG VITE_FEATURE_PORTAL_THEME=off
# The portal's three switches (#635 Stage 5; Vimal on #85, 27 Dec), patient portal: the design, "on" only with
# SHRI_DEMO=true; the short menu, "off" everywhere; secure messages, SHRI_PORTAL_MESSAGES=true on a demo host only.
ARG VITE_FEATURE_PORTAL_DESIGN=off
ARG VITE_FEATURE_PORTAL_SHORT_MENU=off
ARG VITE_FEATURE_PORTAL_MESSAGES=off
# The portal redesign (#977 to #980), patient portal: SHRI_PORTAL_REDESIGN=true on a demo host only (deploy.sh).
ARG VITE_FEATURE_PORTAL_REDESIGN=off
# The patient's video visit page (#635 Stage 4), patient portal: "on" only with SHRI_VIDEO=true (deploy.sh); "off" everywhere else.
ARG VITE_FEATURE_PATIENT_VIDEO=off
# The image viewer's screens ("Open in viewer", the visit's Scans list; D132) and the stroke result
# card in that list (D133), doctors' portal: "on" only with SHRI_DEMO=true (deploy.sh), which also
# serves the viewer under clinician/viewer/ (shri.conf.template); "off" everywhere else.
ARG VITE_FEATURE_IMAGE_VIEWER=off
ARG VITE_FEATURE_STROKE_ANALYSES=off
WORKDIR /web
COPY package.json package-lock.json .npmrc tsconfig.json tsconfig.app.json tsconfig.node.json ./
# The apps import the shared session code (src/api) and the dev proxy's types (dev/).
COPY shared ./shared
COPY src ./src
COPY dev ./dev
COPY front-office ./front-office
COPY doctors-portal ./doctors-portal
# The patient portal is the root app's own build (vite.portal.config.ts: base /portal/). Its
# static files (public/: theme-init.js, the icons) are copied into dist-portal by Vite; without
# them portal.html keeps "/theme-init.js", which falls through to the front office's HTML.
COPY portal.html vite.portal.config.ts ./
COPY public ./public
RUN rm -rf front-office/node_modules doctors-portal/node_modules \
 && npm ci --ignore-scripts --no-audit --no-fund
RUN BASE_PATH="${SHRI_BASE_PATH}/" npm run build -w front-office \
 && PORTAL_BASE="${SHRI_BASE_PATH}/clinician/" npm run build -w doctors-portal \
 && npm run build:portal

## The image viewer (D132): OHIF from its pinned release (frontend/viewer/ohif.env: the source
## archive's SHA-256 and pnpm's binary package's SHA-512), OHIF's own lockfile frozen with no install
## scripts, every shipped package checked against D75 (frontend/viewer/licences.mjs), served under
## clinician/viewer/ (shri.conf.template). Only the built viewer leaves this stage (about 46 MB).
FROM node:24.22.0-slim@sha256:91acba91b842bec0bf7ea6f5e09c644c7ccad72c4996ed9616d861d1c7cd60d4 AS viewer
ARG SHRI_BASE_PATH=""
COPY viewer /viewer
RUN bash /viewer/build.sh "${SHRI_BASE_PATH}" /out

FROM nginx:1.27-alpine@sha256:65645c7bb6a0661892a8b03b89d0743208a18dd2f3f17a54ef4b76fb8e2f2a10
COPY --from=build /web/front-office/dist /srv/shri-web/front-office
COPY --from=build /web/doctors-portal/dist /srv/shri-web/clinician
COPY --from=viewer /out/viewer /srv/shri-web/clinician/viewer
COPY --from=build /web/dist-portal /srv/shri-web/portal
