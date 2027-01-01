# Endpoint inventory and traceability

Status: **PROPOSED** · Version 0.1 · 2026-10-22 · Author: Vimal (drafted with Claude Code)
**Needs sign-off from:** each module owner for their rows (VD-SIGN): Thulasi (platform, medications, orders), Anand (files, practice setup, billing, documents, C-CDA, inbox, exports), Minalini (communications, dashboard), Vimal (Vimal's modules and standards conformance of all rows). **Thulasi signed off rows #1–27 and #116–147 on issue #3 (2026-10-22) with the changes applied below; Minalini's rows #220–226 are pending her review (M16).**

This is the checklist for Stage 4: an endpoint is "done" when its contract exists with every field below. Source: CAT, changed only where a decision says so (last column). P1 endpoints and `/fhir` are excluded (VD-SCOPE).

## Column key

| Column | Meaning |
|---|---|
| Path | Under `/api/v1` unless marked `(root)`. Path parameters renamed to `{<resource>Id}` (API_STANDARDS §3) |
| Owner | `x-owner`: **V** Vimal, **T** Thulasi, **A** Anand, **M** Minalini |
| Store | DATA_OWNERSHIP §1 (one PostgreSQL, ADR-0011): Cl clinical (FHIR-shaped), Ad admin (normalized), Au audit, F files, C computed. Exact tables come from the locked schema (D72; changes by migration) |
| Permission | `x-permission` (SECURITY_MODEL §4) |
| Audit | `x-audit` category: pr = phi-read, pw = phi-write, sg = sign, ex = export, sec = security, ai, adm = admin, – = none |
| Idem | `Idempotency-Key`: **R** required, S supported, – not applicable |
| IfM | `If-Match` required (API_STANDARDS §11) |
| 202 | Returns `202` + operation (API_STANDARDS §13) |
| FRS | Requirement traced (FRS section or requirement ID) |
| B | Stage 4 batch (below) |
| Change | Difference from CAT, with the decision that caused it |

## Stage 4 batches (D6: contracts first; admin and front-desk before clinical; VG §2)

| Batch | Content | Why this order |
|---|---|---|
| B1 | Shared components, platform (auth, me, users, roles, operations, events), files, practice setup | Everything else references these |
| B2 | Patients and insurance | VG Day 1 item 2 (admin first); Minalini starts wiring |
| B3 | Scheduling, check-in, eligibility, payments, front-desk documents and fax, communications, inbox | Front desk before clinical (D6) |
| B4 | Encounters, notes, co-signature rules, history | Clinical (Vimal) |
| B5 | Medications, prescriptions, orders, results | Clinical (Thulasi) |
| B6 | Billing and claims, C-CDA, exports, audit and integration admin, dashboard | Back office |
| B7 | AI | After Step 5 endpoints (VD-G11) |
| B8 | Patient portal (P1): **B8a** sign-in, enrollment, profile, appointments and booking, visit summaries, problems, allergies, vitals; **B8b** messages, results, prescriptions, documents, forms, bills, exports | B8a reads only what B2–B4 already specify; B8b follows B3, B5 and B6 (D88, D89) |

---

## 1. Platform — Thulasi (signed off, issue #3)

| # | Method | Path | Owner | Store | Permission | Audit | Idem | IfM | 202 | FRS | B | Change |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | GET | `/auth/login` | T | – | `public` | sec | – | | | §6 Security | B1 | **Contract written in the batch 1 follow-up** (2026-10-24, D52): 302 to Keycloak; audited as `security` like the callback |
| 2 | GET | `/auth/callback` | T | Ad | `public` | sec | – | | | §6 | B1 | **Contract written in the batch 1 follow-up** (2026-10-24, D52) |
| 3 | POST | `/auth/refresh` | T | Ad | `authenticated` | sec | – | | | §6 | B1 | **Contract written in the batch 1 follow-up** (2026-10-24, D52): returns `Session` |
| 4 | POST | `/auth/logout` | T | Ad | `authenticated` | sec | – | | | §6 | B1 | Returns 204 (API_STANDARDS §4). **Contract written in the batch 1 follow-up** (2026-10-24, D52) |
| 5 | GET | `/auth/session` | T | Ad | `authenticated` | – | – | | | §6 | B1 | Returns `{ user, organization, csrfToken, idleExpiresAt, expiresAt }`: the CSRF token, the idle expiry the screen times its 13-minute warning from, and the absolute (12-hour, not extendable) expiry (SECURITY_MODEL §2.1, §2.2; Thulasi T8, issue #3). **Contract written in the batch 1 follow-up** (2026-10-24, D52) |
| 6 | GET | `/me` | T | Ad | `authenticated` | – | – | | | §3.10 | B1 | **Contract written in the batch 1 follow-up** (2026-10-24, D52): user, organization, effective permissions |
| 7 | GET | `/users` | T | Ad | `users:read` | adm | – | | | §3.10 | Demo | **Written** 2026-11-17 (`listUsers`; Thulasi on #85): read-only; `q` (start of a staff name or username, the one `q` the PHI-in-URL lint allows outside the catalogs), `role`; no contact details or Keycloak IDs |
| 8 | POST | `/users` | T | Ad | `users:create` | adm | S | | | §3.10 | B1 | |
| 9 | GET | `/users/{userId}` | T | Ad | `users:read` | adm | – | | | §3.10 | B1 | |
| 10 | PATCH | `/users/{userId}` | T | Ad | `users:update` | adm | – | ✓ | | §3.10 | B1 | |
| 11 | GET | `/roles` | T | Ad | `roles:read` | – | – | | | §3.10 | Demo | **Written** 2026-11-17 (`listRoles`; Thulasi on #85): every role with its permissions from core's catalog and `userCount`; read-only |
| 12 | GET | `/users/{userId}/roles` | T | Ad | `roles:read` | adm | – | | | §3.10 | B1 | |
| 13 | PUT | `/users/{userId}/roles` | T | Ad | `user-roles:update` | sec | – | ✓ | | §3.10 | B1 | |
| 14 | GET | `/events/stream` | T | – | `authenticated` | – | – | | | FR-ORD-02, FR-SCH-02 | B1 | **Contract written in the batch 1 follow-up** (2026-10-24, D52): `text/event-stream`, `Last-Event-ID` resume (EVENTS.md §3) |
| 15 | GET | `/operations/{operationId}` | T | Ad | `authenticated` | – | – | | | — | B1 | **New** (API_STANDARDS §13); owner Thulasi (T26). Visible only to the creating user in the MVP; polling does not reset the idle timer. **Written** 2026-10-27 (#80, Minalini's ask on #70): `Retry-After` while unfinished |
| 16 | POST | `/operations/{operationId}/cancel` | T | Ad | `authenticated` | – | – | | | — | B1 | **New**. **Written** 2026-10-27 (#80): the creator only, where the kind allows it (AI kinds); `409` once finished |
| 17 | GET | `/audit-events` | T | Au | `audit-events:read` | sec | – | | | §3.10, §6 Audit | Demo | **Written** 2026-11-17 (`listAuditEvents`; Thulasi on #85, 09:00 and 09:10 corrections): `dateFrom`/`dateTo` required (≤ 31 days), filters incl. `breakGlass`; no patient names |
| 18 | GET | `/reports/chart-access` | T | Au | `chart-access-reports:read` | sec | – | | | §6 Sensitive records | B6 | |
| 19 | POST | `/patients/{patientId}/break-glass` | T | Au | `patients:break-glass` | sec | S | | | FR-PAT-01 | B1 | **Contract written in the batch 1 follow-up** (2026-10-24, D53): four reason codes, `reasonText` required for `other`, grant with `expiresAt` (4 hours) |
| 20 | POST | `/hooks/clearinghouse` (root) | T | Ad+F | `partner-signed` | pw (partner as actor, T37) | – | | | FR-RCM-01/02 | B6 | Outside `/api/v1`, public through Nginx (T24) |
| 21 | POST | `/hooks/erx` (root) | T | Ad+F | `partner-signed` | pw (partner as actor, T37) | – | | | FR-MED-01 | B5 | Same |
| 22 | POST | `/hooks/fax` (root) | T | Ad+F | `partner-signed` | pw (partner as actor, T37) | – | | | §3.9 | B3 | Same |
| 23 | POST | `/hooks/sms` (root) | T | Ad+F | `partner-signed` | pw (partner as actor, T37) | – | | | FR-SCH-01 reminders | B3 | Same |
| 292 | POST | `/hooks/keycloak/backchannel-logout` (root) | T | Ad | `partner-signed` | sec (partner as actor) | – | | | §6 sessions | B1 | **New** (D94, 2026-10-27): Keycloak's signed `logout_token` (OpenID Connect Back-Channel Logout 1.0); ends matching staff sessions at once; `200`, or `400` for any failure; only from Keycloak |
| 293 | POST | `/portal/practices/{practiceLinkId}/pre-registrations` | V | Ad | `public` | pw (actor anonymous) | R | | | FR-PAT-01 | Demo | **New** (D96): the public form under the practice's own link (the clinic from the path, never the body); always the same `204`; `Origin`, rate limits (keyed hash of the email), ALTCHA; syntax-only validation; `Idempotency-Key` required; encrypted; deleted after 30 days unless accepted |
| 294 | GET | `/pre-registrations` | V | Ad | `pre-registrations:read` | pr | – | | | FR-PAT-01 | Demo | **New** (D96): the front desk's queue |
| 295 | GET | `/pre-registrations/{preRegistrationId}` | V | Ad | `pre-registrations:read` | pr | – | | | FR-PAT-01 | Demo | **New** (D96) |
| 296 | POST | `/pre-registrations/{preRegistrationId}/accept` | V | Cl+Ad | `pre-registrations:accept` | pw | S | | | FR-PAT-01 | Demo | **New** (D96): records the ID check, then creates (duplicate check, MRN) or links the patient, one transaction; insurance stays a note on the request |
| 297 | POST | `/pre-registrations/{preRegistrationId}/reject` | V | Ad | `pre-registrations:reject` | pw | – | | | FR-PAT-01 | Demo | **New** (D96): with a reason |
| 298 | PUT | `/encounters/{encounterId}/follow-up` | V | Cl | `encounters:update` | pw | – | ✓ | | FR-SCH-02 | Demo | **New** (D98): the clinician's follow-up request |
| 299 | POST | `/encounters/{encounterId}/follow-up/decline` | V | Ad | `follow-ups:decline` | pw | S | ✓ | | FR-SCH-02 | Demo | **New** (D98): the patient didn't book it; reason required; FD and ADM only |
| 300 | GET | `/portal/me/medications` | A | Cl | `portal-records:read` | pr (patient session) | – | | | §3.8 | Demo | **New** (plan §8.2 E; written for the demo ahead of B8b, together with the staff medications contract in #93, D88): the patient's medication list, with transmission status |
| 301 | POST | `/appointments/{appointmentId}/check-out` | V | Ad | `appointments:check-out` | pw | S | | | FR-SCH-02 | Demo | **New** (D98): check-out as an action, FD and ADM only; the `409` names what blocks it (open follow-up, wrong visit state); `checked-out` is no longer sent to #57 |
| 302 | POST | `/encounters/{encounterId}/follow-up/withdraw` | V | Cl | `encounters:update` | pw | – | ✓ | | FR-SCH-02 | Demo | **New** (D98, D67): the clinician who asked withdraws an open follow-up request |
| 354 | GET | `/encounters/{encounterId}/workspace` | V | Cl | `encounters:read` | pr | – | | | FR-ENC-01 | #635 | **New** (W17): the whole visit workspace in one call; parts the role may not read are listed in `unavailable` |
| 355 | POST | `/encounters/{encounterId}/start-consultation` | V | Cl | `appointments:status` (MD, APP only) | pw | R | | | FR-SCH-02, FR-ENC-01 | #635 | **New** (W17, D134): call-in, with-provider and the visit timer in one transaction; telehealth: virtual check-in (D16) and consent |
| 356 | POST | `/encounters/{encounterId}/wrap-up` | V | Cl | `encounters:update` | pw | – | | | FR-ENC-01 | #635 | **New** (W17): the checklist before Sign & finish (D73's guards) |
| 357 | POST | `/encounters/{encounterId}/sign-and-finish` | V | Cl | `notes:sign` | sign | R | ✓ | | FR-ENC-01, §3.8 | #635 | **New** (W17): sign the note, release the instructions, book the follow-up and close the encounter in one transaction |
| 358 | POST | `/encounters/{encounterId}/follow-up/book` | V | Cl | `follow-ups:book` (new; MD, APP) | pw | R | | | FR-SCH-02 | #635 | **New** (D136): the clinician books their own visit's follow-up |
| 359 | GET | `/order-sets` | T | Cl | `order-sets:read` (new) | – | – |  | | | #635 | **New** (W2 (D135): the practice's order sets (reference data)); x-owner Thulasi, written by Vimal's Claude from her drafts |
| 360 | GET | `/order-sets/{orderSetId}` | T | Cl | `order-sets:read` | – | – |  | | | #635 | **New** (W2: one order set with its items); x-owner Thulasi, written by Vimal's Claude from her drafts |
| 361 | POST | `/order-sets/{orderSetId}/apply` | T | Cl | `orders:create` | pw | R |  | | | #635 | **New** (W2: the chosen items as draft orders, all or none, as one batch); x-owner Thulasi, written by Vimal's Claude from her drafts |
| 362 | GET | `/order-batches/{orderBatchId}` | T | Cl | `orders:read` | pr | – |  | | | #635 | **New** (W2: a batch with its orders); x-owner Thulasi, written by Vimal's Claude from her drafts |
| 363 | POST | `/order-batches/{orderBatchId}/sign-and-send` | T | Cl | `orders:sign-and-send` | sign | R | ✓ | | | #635 | **New** (W2: sign once: every draft of the batch, all or none); x-owner Thulasi, written by Vimal's Claude from her drafts |
| 364 | GET | `/orderables` | T | Cl | `lab-compendium:read` | – | – |  | | | #635 | **New** (W2: one search across tests, referrals, nurse communications and order sets); x-owner Thulasi, written by Vimal's Claude from her drafts |
| 365 | POST | `/nurse-communications` | T | Cl | `nurse-communications:create` (new) | sign | R |  | | | #635 | **New** (W3 (D135): a nurse communication order, signed on create, with its inbox item); x-owner Thulasi, written by Vimal's Claude from her drafts |
| 366 | GET | `/nurse-communications/{nurseCommunicationId}` | T | Cl | `nurse-communications:read` (new) | pr | – |  | | | #635 | **New** (W3: one nurse communication); x-owner Thulasi, written by Vimal's Claude from her drafts |
| 367 | GET | `/patients/{patientId}/nurse-communications` | T | Cl | `nurse-communications:read` | pr | – |  | | | #635 | **New** (W3: a patient's nurse communications); x-owner Thulasi, written by Vimal's Claude from her drafts |
| 368 | POST | `/nurse-communications/{nurseCommunicationId}/complete` | T | Cl | `nurse-communications:complete` (new) | pw | O | ✓ | | | #635 | **New** (W3: done, with the time and the user; completes its inbox item (D77)); x-owner Thulasi, written by Vimal's Claude from her drafts |
| 369 | POST | `/nurse-communications/{nurseCommunicationId}/cancel` | T | Cl | `orders:cancel` | pw | O | ✓ | | | #635 | **New** (W3: the ordering clinician withdraws it); x-owner Thulasi, written by Vimal's Claude from her drafts |
| 370 | POST | `/nurse-communications/{nurseCommunicationId}/entered-in-error` | T | Cl | `orders:entered-in-error` | pw | R | ✓ | | | #635 | **New** (W3: written by mistake (D14)); x-owner Thulasi, written by Vimal's Claude from her drafts |
| 371 | GET | `/patients/{patientId}/results-comparison` | T | Cl | `results:read` | pr | – |  | | | #635 | **New** (W5: results over time as a grid by group and date); x-owner Thulasi, written by Vimal's Claude from her drafts |
| 372 | POST | `/appointments/{appointmentId}/video-visit` | T | Cl | `video-visits:start` (new; MD, APP) | pw | O | | | §3.8 | #635 | **New** (W1, D134): start the video visit; virtual check-in (D16) and telehealth consent; x-owner Thulasi |
| 373 | GET | `/appointments/{appointmentId}/video-visit` | T | Cl | `appointments:read` | pr | – | | | §3.8 | #635 | **New** (W1): the appointment's video visit; x-owner Thulasi |
| 374 | POST | `/video-visits/{videoVisitId}/join` | T | Cl | `video-visits:join` (new; MD, APP, RN, MA) | pr | – | | | §3.8 | #635 | **New** (W1): a 2-minute room token for staff, never in a URL; x-owner Thulasi |
| 375 | POST | `/video-visits/{videoVisitId}/end` | T | Cl | `video-visits:start` | pw | O | ✓ | | §3.8 | #635 | **New** (W1): end the call for everyone; x-owner Thulasi |
| 376 | POST | `/portal/me/appointments/{appointmentId}/video-visit/join` | T | Cl | `portal-video-visits:join` (new; PAT) | pr (patient session) | – | | | §3.8 | #635 | **New** (W1, D84): the patient joins their own video visit; x-owner Thulasi |
| 377 | GET | `/patients/{patientId}/notes` | V | Cl | `notes:read` | pr | – | | | FR-ENC-01 | #635 | **New** (W4): all of a patient's notes with filters by kind, author and visit; outside records labelled with their source |
| 378 | GET | `/patients/{patientId}/flowsheet-entries` | V | Cl | `vitals:read` | pr | – | | | FR-ENC-01 | #635 | **New** (W8): NIHSS or GCS scores over time |
| 379 | POST | `/encounters/{encounterId}/flowsheet-entries` | V | Cl | `vitals:create` | pw | R | | | FR-ENC-01 | #635 | **New** (W8): one NIHSS or GCS assessment |
| 380 | POST | `/flowsheet-entries/{entryId}/entered-in-error` | V | Cl | `vitals:entered-in-error` | pw | R | | | FR-ENC-01 | #635 | **New** (W8): a wrong entry (D14) |
| 381 | POST | `/ai/imaging-analyses` | V | Cl | `imaging-analyses:create` (new; MD, APP) | ai | O | | ✓ | — | #635 | **New** (W7, D133): stroke CT analysis (bleed or perfusion), research use only, queued in the `shri-imaging-ai` container |
| 382 | GET | `/ai/imaging-analyses` | V | Cl | `imaging-analyses:read` (new; MD, APP, RN) | pr | – | | | — | #635 | **New** (W7): a study's analyses |
| 383 | GET | `/ai/imaging-analyses/{imagingAnalysisId}` | V | Cl | `imaging-analyses:read` | pr | – | | | — | #635 | **New** (W7): one analysis with provenance, findings, overlay and the research-use notice |
| 384 | POST | `/ai/imaging-analyses/{imagingAnalysisId}/acknowledge` | V | Cl | `imaging-analyses:create` | ai | O | | | — | #635 | **New** (W7): the clinician acknowledges the research-use notice |
| 385 | POST | `/flowsheet-entries/{entryId}/correct` | V | Cl | `vitals:create` | pw | R | | | FR-ENC-01 | #635 | **New** (W8): the right entry in place of a wrong one, which stays with its reason |
| 386 | GET | `/encounters/{encounterId}/neuro-checks` | V | Cl | `vitals:read` | pr | – | | | FR-ENC-01 | #635 | **New** (W8): the neuro-check interval, the next check and whether it's late |
| 387 | POST | `/encounters/{encounterId}/neuro-checks` | V | Cl | `orders:sign-and-send` (MD, APP) | pw | R | | | FR-ENC-01 | #635 | **New** (W8): order neuro checks or change the interval (15, 20, 30 or 60 minutes) |
| 388 | POST | `/encounters/{encounterId}/neuro-checks/stop` | V | Cl | `orders:sign-and-send` (MD, APP) | pw | R | | | FR-ENC-01 | #635 | **New** (W8): stop the neuro checks |
| 393 | GET | `/neuro-checks` | V | Cl | `vitals:read` | pr | – | | | FR-ENC-01 | #635 | **New** (W8, D140; Vimal, 22 Dec, section B item 3): the neuro checks worklist, open visits at the user's facilities with checks ordered or an entry in the last 12 hours, overdue first; patients the user may not open are left out (D138 (4)) |
| 389 | POST | `/flowsheet-entries/{entryId}/verify` | V | Cl | `flowsheets:verify` (new; RN, MD, APP) | pw | R | | | FR-ENC-01 | #635 | **New** (W8): an RN, MD or APP verifies an MA's pending entry |
| 390 | POST | `/flowsheet-warnings/{warningId}/acknowledge` | V | Cl | `flowsheet-warnings:acknowledge` (new; MD, APP) | pw | R | | | FR-ENC-01 | #635 | **New** (W8): the doctor has seen a deterioration warning |
| 391 | POST | `/ai/flowsheet-summaries` | V | Ad | `chart-summaries:create` | ai | S | | ✓ | §3.4 | #635 | **New** (W8): an AI summary of the NIHSS and GCS trend, verified entries only |
| 392 | GET | `/ai/flowsheet-summaries/{flowsheetSummaryId}` | V | Ad | `chart-summaries:read` | pr | – | | | §3.4 | #635 | **New** (W8): the summary with the readings each sentence cites |
| 303 | GET | `/encounters/{encounterId}/after-visit-summary/download-url` | V | Cl | `after-visit-summaries:read` | pr | – | | | FR-ENC-06 | Demo | **New** (D98): the front desk prints the latest signed after-visit summary at check-out |
| 304 | GET | `/portal/bot-challenge` | T | C | `public` | – | – | | | FR-PAT-02 | Demo | **New** (D96, amended 2026-10-28): the ALTCHA challenge for the public pre-registration form; no session and no practice code; each solved challenge is accepted once |
| 305 | GET | `/files/{fileId}/content` | A | F | `authenticated` | ex | – | | | §3.9 | Demo | **New** (D105): where every download link points; a one-time token bound to the user and the file, about one minute; decrypts as it streams; every download audited |
| 306 | POST | `/ai/chart-questions` | V | Ad | `chart-questions:create` | ai | S | | ✓ | §3.4 | Demo | **New** 2026-11-10 (`createChartQuestion`): the AI bubble's question with its page; operation `ai.chart-answer`; read through each module's service as the caller; the front desk gets scheduling answers only; every statement cites a record; `chart-summary` switch |
| 307 | GET | `/ai/chart-answers/{chartAnswerId}` | V | Ad | `chart-questions:create` | pr | – | | | §3.4 | Demo | **New** 2026-11-10 (`getChartAnswer`): the answer, its sources and `insufficientEvidence`; requester only |
| 308 | GET | `/ai/suggested-questions` | V | – | `chart-questions:create` | none | – | | | §3.4 | Demo | **New** 2026-11-10 (`listSuggestedQuestions`): a fixed rule table per page type; no model call |
| 309 | POST | `/ai/morning-briefs` | V | Ad | `chart-summaries:create` | ai | S | | ✓ | §3.4 | Demo | **New** 2026-11-11 (`createMorningBrief`, D116): the signed-in clinician's appointments on a day, a few sourced statements per chart; operation `ai.morning-brief`; restricted charts the caller may not open are never read; audits every patient read; `chart-summary` switch |
| 310 | GET | `/ai/morning-briefs/{morningBriefId}` | V | Ad | `chart-summaries:read` | pr | – | | | §3.4 | Demo | **New** 2026-11-11 (`getMorningBrief`, D116): the brief by appointment; requester only; each chart checked again on read |
| 311 | POST | `/ai/differentials` | V | Ad | `chart-summaries:create` | ai | S | | ✓ | §3.4 AI-03 | Demo | **New** 2026-11-11 (`createDifferential`, D116): possible diagnoses for a visit, each citing records; `low` or `medium` only; suggests, never adds to the chart; needs `diagnoses:create` too (MD, APP); `chart-summary` switch |
| 312 | GET | `/ai/differentials/{differentialId}` | V | Ad | `chart-summaries:read` | pr | – | | | §3.4 AI-03 | Demo | **New** 2026-11-11 (`getDifferential`, D116): the candidates and `insufficientEvidence`; requester only |
| 313 | GET | `/patients/{patientId}/fhir-record` | T | Cl | `patients:read` | ex | – | | | §3.10 (FHIR view) | Demo | **New** 2026-11-17 (`getPatientFhirRecord`; Thulasi on #85): the record as a FHIR R4 `collection` Bundle (≤ 500 entries, `truncated`), serialized as `/fhir/r4` does under `/api/v1` rules (D37 break-glass); audited as an export |
| 24 | GET | `/integration-messages` | T | Ad | `integration-messages:read` | adm | – | | | TA §7.1 | Demo | **Written** 2026-11-17 (`listIntegrationMessages`; Thulasi on #85): path without `/admin` (agreed on #12; OWASP API5 rule stays on); the flow only, never payload, patient or free-text error |
| 25 | POST | `/admin/integration-messages/{messageId}/replay` | T | Ad | `integration-messages:replay` | adm | S | | | TA §7.1 | B6 | |
| 26 | GET | `/health` (root) | T | – | `public` | – | – | | | §6 Availability | B1 | Outside `/api/v1`, public through Nginx (T24) |
| 27 | GET | ~~`/ready`~~ | T | – | — | – | – | | | §6 | — | **Not in the contract:** internal only (load balancer and Compose), T24 |
| 314 | POST | `/ai/visit-summaries` | V | Ad | `chart-summaries:create` | ai | S | | ✓ | §3.4 | Demo | **New** 2026-11-17 (`createVisitSummary`, D119): a short AI summary of one visit for the top of the consultation note; operation `ai.visit-summary`; every statement cites a record; an unreviewed AI note section is never a source; restricted charts by D37; never written to the note or the chart; `chart-summary` switch |
| 315 | GET | `/ai/visit-summaries/{visitSummaryId}` | V | Ad | `chart-summaries:read` | pr | – | | | §3.4 | Demo | **New** 2026-11-17 (`getVisitSummary`, D119): the statements and `insufficientEvidence`; labelled AI; requester only |
| 316 | POST | `/ai/coding-suggestions` | V | Ad | `chart-summaries:create` | ai | S | | ✓ | §3.4 AI-04 | Demo | **New** 2026-11-17 (`createCodingSuggestion`, D119): ICD-10-CM codes for a visit, each citing records; only active, billable codes of the loaded ICD-10-CM table, named as the table names them; `low` or `medium` only; nothing applied automatically; needs `diagnoses:create` too (MD, APP); `chart-summary` switch |
| 317 | GET | `/ai/coding-suggestions/{codingSuggestionId}` | V | Ad | `chart-summaries:read` | pr | – | | | §3.4 AI-04 | Demo | **New** 2026-11-17 (`getCodingSuggestion`, D119): the codes with their decisions and `insufficientEvidence`; requester only |
| 318 | POST | `/ai/coding-suggestions/{codingSuggestionId}/codes/{suggestedCodeId}/decision` | V | Cl+Ad | `ai-suggestions:decision` | ai | S | | | §3.4 AI-04 | Demo | **New** 2026-11-17 (`decideSuggestedCode`, D70, D119): the clinician's one accept or reject per code; `accepted` adds the code as a visit diagnosis through the encounters' diagnosis rules in the same transaction (`diagnosisId`); `rejected` needs a reason; requester only, `diagnoses:create` too |
| 337 | POST | `/ai/visit-summaries/{visitSummaryId}/decision` | V | Cl+Ad | `ai-suggestions:decision` | ai | S | | | §3.4 | Demo | **New** 2026-11-17 (`decideVisitSummary`, D70, D119; Vimal on #85): the requester's one accept, edit or reject of their visit summary; `accepted` (the statements) or `edited` (the clinician's `text`) goes at the top of the first section of the named draft note (`noteId`, its author only) in the same transaction, as a new note version, so the summary is never signed unless accepted; `rejected` needs a reason and changes nothing; a signed note is `409 record-locked`; `getVisitSummary` shows the decision |
| 319 | POST | `/hooks/lab` (root) | T | Ad+Cl | `partner-signed` | pw (partner as actor, T37) | – | | | FR-ORD-01, FR-ORD-02 | B5 | **New**, written 2026-11-17 (Thulasi's spec on #85) (`receiveLabMessage`): the LabOrderStatus or LabResult shapes in `contracts/partners/lab`, signed like `/hooks/erx`; files the report against the order; `409` for an unknown or cancelled order, nothing filed |
| 339 | POST | `/auth/password-help` (root) | T | Ad | `public` | sec (anonymous) | R | | | §3.10 | After demo | **New** 2026-11-19, **demo servers only (D123)** (`requestPasswordHelp`): staff "Forgot password?"; `login` (username or email) as an identifier only; `200` with a one-time `statusToken` for any valid input, so accounts can't be probed; `Origin`-checked, rate-limited per IP and per login; `404` when off |
| 340 | POST | `/auth/password-help/status` (root) | T | Ad | `public` | – | – | | | §3.10 | After demo | **New** 2026-11-19, D123 (`getPasswordHelpStatus`): the status page, token in the body (never a URL): `waiting`, `approved`, `declined`, `expired`, `unavailable` |
| 341 | GET | `/password-reset-requests` | T | Ad | `password-resets:read` | sec | – | | | §3.10 | After demo | **New** 2026-11-19, D123 (`listPasswordResetRequests`): ADM's approval list, pending first; a mobile number shows only its last 4 digits; IP prefix only |
| 342 | POST | `/password-reset-requests/{resetRequestId}/approve` | T | Ad | `password-resets:approve` | sec | R | | | §3.10 | After demo | **New** 2026-11-19, D123 (`approvePasswordResetRequest`): Keycloak sends its own reset email (Mailpit on demo); `409` unless pending |
| 343 | POST | `/password-reset-requests/{resetRequestId}/decline` | T | Ad | `password-resets:approve` | sec | R | | | §3.10 | After demo | **New** 2026-11-19, D123 (`declinePasswordResetRequest`): `reasonCode` from a fixed list; the requester sees only `declined` |

## 2. Patients and insurance — Vimal

| # | Method | Path | Owner | Store | Permission | Audit | Idem | IfM | 202 | FRS | B | Change |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 28 | POST | `/patients/search` | V | Cl | `patients:search` | pr | – | | | FR-PAT-01 | B2 | **Was `GET /patients?search=`** (VD-G2) |
| 29 | POST | `/patients` | V | Cl | `patients:create` | pw | S | | | FR-PAT-01 | B2 | Duplicate check → `409 possible-duplicate`; optional `generalPractitionerId`, the primary provider from `GET /booking/providers` (D49; #85) |
| 30 | GET | `/patients/{patientId}` | V | Cl | `patients:read` | pr | – | | | FR-PAT-01 | B2 | Returns optional `generalPractitionerId`, the primary provider from `GET /booking/providers` (D49; #85) |
| 31 | PATCH | `/patients/{patientId}` | V | Cl | `patients:update` | pw | – | ✓ | | FR-PAT-01 | B2 | Sets or clears (`null`) optional `generalPractitionerId`, the primary provider from `GET /booking/providers` (D49; #85) |
| 32 | GET | `/patients/{patientId}/identifiers` | V | Cl | `patients:read` | pr | – | | | FR-PAT-01 | B2 | |
| 33 | POST | `/patients/{patientId}/identifiers` | V | Cl | `patients:update` | pw | S | | | FR-PAT-01 (license scan) | B2 | License image is a document (category `identity`), referenced by `documentId` (D56) |
| 34 | GET | `/patients/{patientId}/related-persons` | V | Cl | `patients:read` | pr | – | | | FR-PAT-01 (emergency contacts) | B2 | **New** (Stage 1 gap) |
| 35 | POST | `/patients/{patientId}/related-persons` | V | Cl | `patients:update` | pw | S | | | FR-PAT-01 | B2 | **New** |
| 36 | PATCH | `/patients/{patientId}/related-persons/{relatedPersonId}` | V | Cl | `patients:update` | pw | – | ✓ | | FR-PAT-01 | B2 | **New** |
| 257 | GET | `/patients/{patientId}/related-persons/{relatedPersonId}` | V | Cl | `patients:read` | pr | – | | | FR-PAT-01 | B2 | **New** (contracts follow-up 2, 2026-10-26; Minalini on #48): one related person with the strong `ETag` #36 needs |
| 37 | GET | `/patients/{patientId}/coverages` | V | Cl | `coverages:read` | pr | – | | | FR-PAT-01, FR-RCM-01 | B2 | |
| 38 | POST | `/patients/{patientId}/coverages` | V | Cl | `coverages:create` | pw | S | | | FR-RCM-01 | B2 | |
| 39 | PATCH | `/patients/{patientId}/coverages/{coverageId}` | V | Cl | `coverages:update` | pw | – | ✓ | | FR-RCM-01 | B2 | |
| 256 | GET | `/patients/{patientId}/coverages/{coverageId}` | V | Cl | `coverages:read` | pr | – | | | FR-RCM-01 | B2 | **New** (contracts follow-up 2, 2026-10-26; Minalini on #48): one coverage with the strong `ETag` #39 needs, so a coverage can be ended (D45) |
| 40 | POST | `/patients/{patientId}/coverages/{coverageId}/card-images` | V | Cl+F | `coverages:update` | pw | S | | | FR-PAT-01 | B2 | Body `{ fileId, side }` (API_STANDARDS §15) |
| 232 | POST | `/patients/{patientId}/coverages/{coverageId}/entered-in-error` | V | Cl | `coverages:entered-in-error` | pw | S | | | FR-PAT-01, FR-RCM-01 | B2 | **New** (D45, 2026-10-23): a coverage recorded by mistake; ending one is `PATCH` with `endDate`. `Idempotency-Key` accepted (2026-10-29, Minalini's #85 request) |
| 41 | GET | `/patients/{patientId}/consents` | V | Cl | `consents:read` | pr | – | | | FR-PAT-01 | B2 | |
| 42 | POST | `/patients/{patientId}/consents` | V | Cl | `consents:create` | pw | S | | | FR-PAT-01, AI-01 (recording consent) | B2 | |
| 43 | PUT | `/patients/{patientId}/preferred-pharmacy` | V | Ad | `patients:update` | pw | – | ✓ | | FR-PAT-01 | B2 | |
| 44 | POST | `/patients/{patientId}/restrict` | V | Cl | `patients:restrict` | sec | – | | | FR-PAT-01 | B2 | **New** (Stage 1 gap) |
| 45 | POST | `/patients/{patientId}/unrestrict` | V | Cl | `patients:restrict` | sec | – | | | FR-PAT-01 | B2 | **New** |
| 46 | GET | `/patients/{patientId}/timeline` | V | C | `timeline:read` | pr | – | | | FR-PAT-02 | B4 | Moved to B4 (reads clinical data) |
| 47 | GET | `/duplicates` | V | Ad | `duplicates:read` | pr | – | | | FR-PAT-01 | B2 | |
| 48 | POST | `/duplicates/{duplicateId}/merge` | V | Ad+Cl | `duplicates:merge` | pw | S | | | FR-PAT-01 | B2 |By link, nothing moves (D103) |
| 233 | POST | `/duplicates/{duplicateId}/dismiss` | V | Ad | `duplicates:dismiss` | sec | S | | | FR-PAT-01 | B2 | **New** (D46, 2026-10-23): dismiss a false match with a required reason; audited as `security` with both patient IDs |
| 49 | POST | `/patient-merges/{mergeId}/undo` | V | Ad+Cl | `patient-merges:undo` | pw | S | | | FR-PAT-01 | B2 |Deactivates the link (D103) |
| 240 | GET | `/patient-merges` | V | Ad | `patient-merges:read` | pr | – | | | FR-PAT-01 | B2 | **New** (D51, 2026-10-24): query `patientId`; merge ID, status, `undoAllowed` |
| 241 | POST | `/patients/summaries` | V | Cl | `patients:read` | pr | – | | | FR-PAT-01 | B2 | **New** (D54, 2026-10-24): up to 50 IDs in the body; each ID returned is audited |

## 3. Scheduling, check-in, eligibility — Vimal

| # | Method | Path | Owner | Store | Permission | Audit | Idem | IfM | 202 | FRS | B | Change |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 50 | GET | `/slots` | V | C | `slots:read` | – | – | | | FR-SCH-01 | B3 | Query `providerId`, `date`, `appointmentTypeId`, `facilityId` |
| 51 | POST | `/appointments` | V | Cl | `appointments:create` | pw | S | | | FR-SCH-01 | B3 | Also queues eligibility (VD-G3) |
| 52 | GET | `/appointments` | V | Cl | `appointments:read` | pr | – | | | FR-SCH-01 | B3 | Query `date` or `dateFrom`+`dateTo` (≤ 31 days, D62), `providerId`, `facilityId`, `patientId`, `status` |
| 53 | GET | `/appointments/{appointmentId}` | V | Cl | `appointments:read` | pr | – | | | FR-SCH-01 | B3 | **New** (single read missing from CAT) |
| 54 | PATCH | `/appointments/{appointmentId}` | V | Cl | `appointments:update` | pw | – | ✓ | | FR-SCH-01 | B3 | Room, reason for visit, notes, instructions; no slot or time fields (D61): rescheduling is only #243 |
| 243 | POST | `/appointments/{appointmentId}/reschedule` | V | Cl | `appointments:reschedule` | pw | S | | | FR-SCH-01 | B3 | **New** (D61, 2026-10-24): cancels the old slot, books the new one, sets `rescheduledFromId`; reason required |
| 242 | POST | `/appointments/{appointmentId}/undo-check-in` | V | Cl | `appointments:undo-check-in` | pw | S | | | FR-SCH-02 | B3 | **New** (D55, 2026-10-24): before rooming and any clinical data; encounter → entered-in-error. `Idempotency-Key` accepted (2026-10-29, Minalini's #85 request) |
| 55 | POST | `/appointments/{appointmentId}/cancel` | V | Cl | `appointments:cancel` | pw | – | | | FR-SCH-01 | B3 | |
| 56 | POST | `/appointments/{appointmentId}/check-in` | V | Cl | `appointments:check-in` | pw | R | | | FR-SCH-02 | B3 | Creates Encounter (VD-G4); eligibility (VD-G3) — reaches a partner, so key required |
| 57 | POST | `/appointments/{appointmentId}/status` | V | Cl+Ad | `appointments:status` | pw | S | | | FR-SCH-02 | B3 | Values: `arrived`, `roomed`, `with-provider`, `checked-out`, `noshow` (DATA_OWNERSHIP §5.1). `Idempotency-Key` accepted (2026-10-29, Minalini's #85 request) |
| 58 | GET | `/status-board` | V | C | `status-board:read` | pr | – | | | FR-SCH-02 | B3 | `facilityName` in both views; staff view adds `appointmentType`, `reasonForVisit`, `encounterId` (D60) |
| 236 | GET | `/booking/facilities` | V | Cl | `scheduling-reference:read` | – | – | | | FR-SCH-01 | B3 | **New** (D49, 2026-10-24): bookable fields only; reference data |
| 237 | GET | `/booking/locations` | V | Cl | `scheduling-reference:read` | – | – | | | FR-SCH-01 | B3 | **New** (D49) |
| 238 | GET | `/booking/providers` | V | Cl | `scheduling-reference:read` | – | – | | | FR-SCH-01 | B3 | **New** (D49): no NPI, licenses or contact details |
| 239 | GET | `/booking/appointment-types` | V | Ad | `scheduling-reference:read` | – | – | | | FR-SCH-01 | B3 | **New** (D49) |
| 59 | POST | `/eligibility-checks` | V | Ad | `eligibility-checks:create` | pw | R | | ✓ | FR-RCM-01 | B3 | |
| 60 | GET | `/eligibility-checks/{eligibilityCheckId}` | V | Ad | `eligibility-checks:read` | pr | – | | | FR-RCM-01 | B3 | |
| 61 | GET | `/appointments/{appointmentId}/eligibility-checks` | V | Ad | `eligibility-checks:read` | pr | – | | | FR-RCM-01 | B3 | **New** (Stage 1 gap) |

## 4. Encounters and notes — Vimal

| # | Method | Path | Owner | Store | Permission | Audit | Idem | IfM | 202 | FRS | B | Change |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 62 | POST | `/encounters` | V | Cl | `encounters:create` | pw | S | | | FR-ENC-01 | B4 | Unscheduled encounters only (VD-G4) |
| 63 | GET | `/encounters/{encounterId}` | V | Cl | `encounters:read` | pr | – | | | FR-ENC-01 | B4 | Workspace data |
| 64 | PATCH | `/encounters/{encounterId}` | V | Cl | `encounters:update` | pw | – | ✓ | | FR-ENC-01 | B4 | |
| 65 | GET | `/patients/{patientId}/encounters` | V | Cl | `encounters:read` | pr | – | | | FR-PAT-02 | B4 | **New** (Stage 1 gap) |
| 66 | POST | `/encounters/{encounterId}/close` | V | Cl | `encounters:close` | pw | – | | | FR-ENC-01 | B4 | Publishes `encounter.closed` |
| 67 | POST | `/encounters/{encounterId}/entered-in-error` | V | Cl | `encounters:entered-in-error` | pw | – | | | FR-ENC-01 | B4 | **New** (VD-G6 pattern) |
| 68 | POST | `/encounters/{encounterId}/vitals` | V | Cl | `vitals:create` | pw | S | | | FR-ENC-03, FR-SCH-02 | B4 | |
| 69 | GET | `/patients/{patientId}/vitals` | V | Cl | `vitals:read` | pr | – | | | FR-ENC-03 | B4 | |
| 70 | POST | `/patients/{patientId}/vitals/{vitalId}/entered-in-error` | V | Cl | `vitals:entered-in-error` | pw | – | | | FR-ENC-03 | B4 | **New** (VD-G6) |
| 71 | POST | `/encounters/{encounterId}/diagnoses` | V | Cl | `diagnoses:create` | pw | S | | | FR-ENC-02 | B4 | |
| 72 | POST | `/encounters/{encounterId}/diagnoses/{diagnosisId}/remove` | V | Cl | `diagnoses:remove` | pw | – | | | FR-ENC-02 | B4 | **Was `DELETE`** (VD-G1); only while unsigned |
| 73 | POST | `/encounters/{encounterId}/diagnoses/{diagnosisId}/entered-in-error` | V | Cl | `diagnoses:entered-in-error` | pw | – | | | FR-ENC-02 | B4 | **New** (VD-G1, VD-G6); after signing |
| 74 | GET | `/codes` | A | Ad | `codes:read` | – | – | | | FR-ENC-02 | B4 | Query `system`, `q` (reference data, not PHI). **Was `/codes/search`** (batch 2, 2026-10-24): the `/search` suffix is POST-only for PHI searches (`shri-search-post`), so code search is a GET on `/codes`, like `/pharmacies` |
| 75 | POST | `/encounters/{encounterId}/notes` | V | Cl | `notes:create` | pw | S | | | FR-ENC-01, FR-ENC-04 | B4 | |
| 76 | GET | `/encounters/{encounterId}/notes` | V | Cl | `notes:read` | pr | – | | | FR-ENC-01 | B4 | **New** (Stage 1 gap) |
| 77 | GET | `/notes/{noteId}` | V | Cl | `notes:read` | pr | – | | | FR-ENC-01 | B4 | **New** (Stage 1 gap) |
| 78 | PATCH | `/notes/{noteId}` | V | Cl | `notes:update` | pw | – | ✓ | | FR-ENC-01 | B4 | Autosave |
| 79 | POST | `/notes/{noteId}/sign` | V | Cl | `notes:sign` | sg | – | ✓ | | FR-ENC-01, AI §3.4 | B4 | Guard: every AI suggestion decided |
| 80 | POST | `/notes/{noteId}/addenda` | V | Cl | `note-addenda:create` | sg | S | ✓ | | FR-ENC-01 | B4 | |
| 81 | POST | `/notes/{noteId}/cosign` | V | Cl | `notes:cosign` | sg | – | ✓ | | FR-ENC-01 | B4 | |
| 82 | GET | `/notes/{noteId}/versions` | V | Cl | `notes:read` | pr | – | | | FR-ENC-01 | B4 | |
| 83 | POST | `/notes/{noteId}/entered-in-error` | V | Cl | `notes:entered-in-error` | pw | – | | | FR-ENC-01 | B4 | **New** (VD-G6) |
| 84 | GET | `/me/favorites` | V | Ad | `favorites:read` | – | – | | | FR-ENC-04 | B4 | **Was `/me/favourites`** (VD-G9) |
| 85 | PUT | `/me/favorites` | V | Ad | `favorites:update` | – | – | ✓ | | FR-ENC-04 | B4 | Same |
| 86 | POST | `/encounters/{encounterId}/after-visit-summary` | V | F+Cl | `after-visit-summaries:create` | ex | S | | ✓ | FR-ENC-06 | B4 | Async PDF |
| 87 | GET | `/cosign-rules` | V | Ad | `cosign-rules:read` | adm | – | | | FR-ENC-01 (co-signature by state and provider) | B4 | **New** (Stage 1 gap); owner Vimal, agreed by Anand (A28, D28) |
| 88 | POST | `/cosign-rules` | V | Ad | `cosign-rules:create` | adm | S | | | FR-ENC-01 | B4 | **New** |
| 89 | PATCH | `/cosign-rules/{cosignRuleId}` | V | Ad | `cosign-rules:update` | adm | – | ✓ | | FR-ENC-01 | B4 | **New** |
| 251 | GET | `/cosign-rules/{cosignRuleId}` | V | Ad | `cosign-rules:read` | adm | – | | | FR-ENC-01 | B4 | **New** (batch 2, 2026-10-24): the ETag for #89 (list items carry none, API_STANDARDS §11) |

## 5. Patient history — Vimal

| # | Method | Path | Owner | Store | Permission | Audit | Idem | IfM | 202 | FRS | B | Change |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 90 | GET | `/patients/{patientId}/problems` | V | Cl | `problems:read` | pr | – | | | FR-PAT-03 | B4 | |
| 91 | POST | `/patients/{patientId}/problems` | V | Cl | `problems:create` | pw | S | | | FR-PAT-03 | B4 | |
| 249 | GET | `/patients/{patientId}/problems/{problemId}` | V | Cl | `problems:read` | pr | – | | | FR-PAT-03 | B4 | **New** (batch 2, 2026-10-24): the ETag for #92 |
| 92 | PATCH | `/patients/{patientId}/problems/{problemId}` | V | Cl | `problems:update` | pw | – | ✓ | | FR-PAT-03 | B4 | |
| 93 | POST | `/patients/{patientId}/problems/{problemId}/entered-in-error` | V | Cl | `problems:entered-in-error` | pw | – | | | FR-PAT-03 | B4 | **Replaces generic `/records/{type}/{rid}/entered-in-error`** (VD-G6) |
| 94 | GET | `/patients/{patientId}/allergies` | V | Cl | `allergies:read` | pr | – | | | FR-PAT-03, FR-MED-01 | B4 | |
| 95 | POST | `/patients/{patientId}/allergies` | V | Cl | `allergies:create` | pw | S | | | FR-PAT-03 | B4 | |
| 250 | GET | `/patients/{patientId}/allergies/{allergyId}` | V | Cl | `allergies:read` | pr | – | | | FR-PAT-03 | B4 | **New** (batch 2, 2026-10-24): the ETag for #96 |
| 96 | PATCH | `/patients/{patientId}/allergies/{allergyId}` | V | Cl | `allergies:update` | pw | – | ✓ | | FR-PAT-03 | B4 | |
| 97 | POST | `/patients/{patientId}/allergies/{allergyId}/entered-in-error` | V | Cl | `allergies:entered-in-error` | pw | – | | | FR-PAT-03 | B4 | VD-G6 |
| 98 | GET | `/patients/{patientId}/family-history` | V | Cl | `family-history:read` | pr | – | | | FR-PAT-03 | B4 | |
| 99 | POST | `/patients/{patientId}/family-history` | V | Cl | `family-history:create` | pw | S | | | FR-PAT-03 | B4 | |
| 100 | POST | `/patients/{patientId}/family-history/{familyHistoryId}/entered-in-error` | V | Cl | `family-history:entered-in-error` | pw | – | | | FR-PAT-03 | B4 | VD-G6 |
| 101 | GET | `/patients/{patientId}/social-history` | V | Cl | `social-history:read` | pr | – | | | FR-PAT-03 | B4 | |
| 102 | POST | `/patients/{patientId}/social-history` | V | Cl | `social-history:create` | pw | S | | | FR-PAT-03 (smoking status) | B4 | |
| 103 | POST | `/patients/{patientId}/social-history/{socialHistoryId}/entered-in-error` | V | Cl | `social-history:entered-in-error` | pw | – | | | FR-PAT-03 | B4 | VD-G6 |
| 104 | GET | `/patients/{patientId}/surgical-history` | V | Cl | `surgical-history:read` | pr | – | | | FR-PAT-03 | B4 | |
| 105 | POST | `/patients/{patientId}/surgical-history` | V | Cl | `surgical-history:create` | pw | S | | | FR-PAT-03 | B4 | |
| 106 | POST | `/patients/{patientId}/surgical-history/{surgicalHistoryId}/entered-in-error` | V | Cl | `surgical-history:entered-in-error` | pw | – | | | FR-PAT-03 | B4 | VD-G6 |

## 6. AI — Vimal

| # | Method | Path | Owner | Store | Permission | Audit | Idem | IfM | 202 | FRS | B | Change |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 107 | POST | `/encounters/{encounterId}/audio` | V | F+Ad | `encounter-audio:create` | ai | S | | | AI-01 (incl. uploaded audio) | B7 | Body references `fileId`s; recording consent checked. **Written** 2026-11-02 (`createEncounterAudio`, D70): the chunks' file IDs in order; `409 consent-required` without an `ambient-recording` consent; `201`, no `Location` |
| 108 | POST | `/ai/transcriptions` | V | Ad | `transcriptions:create` | ai | S | | ✓ | AI-01 | B7 | **Written** 2026-11-02 (`createTranscription`): operation kind `ai.transcription`; `409 feature-disabled` while AI-01 is off |
| 109 | GET | `/ai/transcriptions/{transcriptionId}` | V | Ad | `transcriptions:read` | pr | – | | | AI-01 | B7 | **Written** 2026-11-02 (`getTranscription`, D70): timed, speaker-labeled segments, each with a confidence band |
| 110 | POST | `/ai/note-drafts` | V | Ad→Cl | `note-drafts:create` | ai | S | | ✓ | AI-01 | B7 | Result is a draft note (VD-G11). **Written** 2026-11-02 (`createNoteDraft`): operation kind `ai.note-draft`; each AI section carries `aiSuggestion` on `NoteSection` (confidence band, rationale, transcript links) |
| 111 | POST | `/ai/chart-summaries` | V | Ad | `chart-summaries:create` | ai | S | | ✓ | AI-02 | B7 | **Written** 2026-11-02 (`createChartSummary`): operation kind `ai.chart-summary`; the gateway reads the chart with a per-task delegated token (SECURITY_MODEL §2.4) |
| 112 | GET | `/ai/chart-summaries/{chartSummaryId}` | V | Ad | `chart-summaries:read` | pr | – | | | AI-02 | B7 | **New** (result of the operation). **Written** 2026-11-02 (`getChartSummary`, D70): statements by topic with `sourced`, `no-source` or `conflicting`, and what is `missing` |
| 113 | POST | `/ai/suggestions/{suggestionId}/decision` | V | Ad | `ai-suggestions:decision` | ai | S | | | §3.4 traceability | B7 | **Written** 2026-11-02 (`decideAiSuggestion`, D70): `accepted`, `edited` (note sections only) or `rejected` with a reason, recorded once; not gated by the AI switches |
| 114 | GET | `/ai-settings` | V | Ad | `ai-settings:read` | adm | – | | | §3.4 kill switch, §3.10 | B7 | **Written** 2026-11-02 (`getAiSettings`): the clinic switch and one switch per AI-01 and AI-02 feature (D68) |
| 115 | PUT | `/ai-settings` | V | Ad | `ai-settings:update` | adm | – | ✓ | | §3.4 | B7 | **Written** 2026-11-02 (`replaceAiSettings`): features left out keep their setting; a `reason` to turn one off |

## 6a. Imaging studies and the DICOM viewer — Vimal (D132)

Written 2026-12-11 (`imaging.yaml`, tag `imaging`). OHIF v3 under `/clinician/viewer/` reads only these routes; Orthanc is internal only. Every study maps to its chart through an `ImagingStudy` row (Anand), never a UID alone. Permissions are core's (Thulasi): `imaging-studies:read` (MD, APP, RN, MA), `imaging-studies:import` (FD, MA, RN, MD, APP), `imaging-studies:entered-in-error` (MD, APP).

| # | Method | Path | Owner | Store | Permission | Audit | Idem | IfM | 202 | FRS | B | Change |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 346 | GET | `/patients/{patientId}/imaging-studies` | V | Cl | `imaging-studies:read` | pr | – | | | FR-ORD-02 | D132 | **New** 2026-12-11 (`listPatientImagingStudies`): summaries, newest first; `reportId` filter for a report's "Open images"; entered-in-error left out unless asked for; only studies at the user's facilities |
| 347 | GET | `/imaging-studies/{imagingStudyId}` | V | Cl | `imaging-studies:read` | pr | – | | | FR-ORD-02 | D132 | **New** 2026-12-11 (`getImagingStudy`): **the audited open**; starts a 4-hour viewing for this user and study; returns `dicomwebRoot`, the Study Instance UID, counts, `reportId` and the D131 attribution |
| 348 | POST | `/imaging-studies/{imagingStudyId}/entered-in-error` | V | Cl | `imaging-studies:entered-in-error` | pw | – | | | D14 | D132 | **New** 2026-12-11 (`markImagingStudyEnteredInError`): reason required, Provenance; leaves the chart and the viewer at once; its original UID no longer counts as a duplicate, so it can be imported again to the right chart, under new UIDs |
| 349 | POST | `/patients/{patientId}/imaging-study-imports` | V | F+Cl | `imaging-studies:import` | pw | S | | ✓ | FR-ORD-02 | D132 | **New** 2026-12-11 (`createImagingStudyImport`): files uploaded with purpose `dicom-import` and scanned clean (D105); kept at `facilityId`, one of the user's (theirs if they have one); `409 patient-mismatch` (name, date of birth or MRN) unless `mismatchReason`, `409 duplicate-study` within the clinic; each import stored under its own new UIDs; then STOW-RS to the image store and the `ImagingStudy` row in the background (operation kind `imaging.import`) |
| 350 | GET | `/imaging-studies/{imagingStudyId}/dicomweb/studies` | V | F | `imaging-studies:read` | – (viewing) | – | | | FR-ORD-02 | D132 | **New** 2026-12-11 (`searchDicomwebStudies`, QIDO-RS): always this one study; query parameters ignored; answers only within a viewing #347 opened; path below `/dicomweb/` and query string never logged |
| 351 | GET | `/imaging-studies/{imagingStudyId}/dicomweb/studies/{studyInstanceUid}/series` | V | F | `imaging-studies:read` | – (viewing) | – | | | FR-ORD-02 | D132 | **New** 2026-12-11 (`searchDicomwebSeries`, QIDO-RS): the UID must be the row's (`404` otherwise) |
| 352 | GET | `/imaging-studies/{imagingStudyId}/dicomweb/studies/{studyInstanceUid}/series/{seriesInstanceUid}/metadata` | V | F | `imaging-studies:read` | – (viewing) | – | | | FR-ORD-02 | D132 | **New** 2026-12-11 (`retrieveDicomwebSeriesMetadata`, WADO-RS): frame `BulkDataURI`s rewritten to the proxy, other bulk-data references removed; no image-store address leaves the API |
| 353 | GET | `/imaging-studies/{imagingStudyId}/dicomweb/studies/{studyInstanceUid}/series/{seriesInstanceUid}/instances/{sopInstanceUid}/frames/{frameList}` | V | F | `imaging-studies:read` | – (viewing) | – | | | FR-ORD-02 | D132 | **New** 2026-12-11 (`retrieveDicomwebFrames`, WADO-RS): `multipart/related`, streamed; `Accept` passed on, `406` when the store can't produce it |

## 7. Medications and prescriptions — Thulasi (signed off, issue #3)

| # | Method | Path | Owner | Store | Permission | Audit | Idem | IfM | 202 | FRS | B | Change |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 116 | GET | `/patients/{patientId}/medications` | T | Cl | `medications:read` | pr | – | | | FR-MED-01 | B5 | **Written** for the demo (D97, 2026-10-27) |
| 117 | POST | `/patients/{patientId}/medications` | T | Cl | `medications:create` | pw | S | | | FR-MED-01 | B5 | **Written** for the demo (D97, 2026-10-27) |
| 118 | POST | `/medications/{medicationId}/discontinue` | T | Cl | `medications:discontinue` | pw | – | | | FR-MED-01 | B5 | |
| 119 | POST | `/patients/{patientId}/medication-reconciliation` | T | Cl | `medication-reconciliations:create` | pw | S | | | FR-MED-01, FR-SCH-02 rooming | B5 | |
| 120 | POST | `/prescriptions` | T | Cl | `prescriptions:create` | pw | S | | | FR-MED-01 | B5 | **Written** for the demo (D97, 2026-10-27) |
| 121 | GET | `/prescriptions/{prescriptionId}` | T | Cl | `prescriptions:read` | pr | – | | | FR-MED-01 | B5 | **New** (agreed, T31). **Written** for the demo (D97, 2026-10-27) |
| 122 | PATCH | `/prescriptions/{prescriptionId}` | T | Cl | `prescriptions:update` | pw | – | ✓ | | FR-MED-01 | B5 | **New** (agreed, T31): **drafts only**; a signed prescription → `409 record-locked`. **Written** for the demo (D97, 2026-10-27) |
| 227 | POST | `/prescriptions/{prescriptionId}/entered-in-error` | T | Cl | `prescriptions:entered-in-error` | pw | – | | | FR-MED-01 | B5 | **New** (T34): drafts only; anything already sent uses cancel. **Written** for the demo (D97, 2026-10-27) |
| 123 | POST | `/prescriptions/{prescriptionId}/safety-check` | T | Cl | `prescriptions:safety-check` | pw | – | | | FR-MED-01, §3.4 CDS layer 1 | B5 | **Written** for the demo (D97, 2026-10-27) |
| 124 | POST | `/alerts/{alertId}/override` | T | Cl | `alerts:override` | pw | – | | | §3.4 | B5 | **Written** for the demo (D97, 2026-10-27) |
| 125 | POST | `/prescriptions/{prescriptionId}/sign-and-send` | T | Cl | `prescriptions:sign-and-send` | sg | R | ✓ | | FR-MED-01 | B5 | **Written** for the demo (D97, 2026-10-27) |
| 126 | POST | `/prescriptions/{prescriptionId}/cancel` | T | Cl | `prescriptions:cancel` | pw | R | | | FR-MED-01 | B5 | Sets `transmissionStatus: cancel-requested` until the pharmacy confirms (T35) |
| 127 | POST | `/prescriptions/{prescriptionId}/change` | T | Cl | `prescriptions:change` | sg | R | ✓ | | FR-MED-01 | B5 | A CancelRx plus a NewRx linked by `replaces` (T35) |
| 128 | GET | `/refill-requests` | T | Cl | `refill-requests:read` | pr | – | | | FR-MED-01, FR-ENC-05 | B5 | Items carry `type`: `renewal` (a `change` from the pharmacy's RxChangeRequest via `/hooks/erx` may follow with the e-prescribing vendor; T35). **Written** 2026-11-17 (Thulasi's spec on #85) (`listRefillRequests`): a `MedicationRequest` with intent `proposal`, no new table; `status` default `requested`, open first, oldest first; a restricted chart the user may not open shows `restricted: true` without the patient, drug and note (D37); **optional `prescriberId`** added 2026-11-20 (Vimal, on #468): only requests whose prescription was signed by that user, for the doctor's own list |
| 129 | POST | `/refill-requests/{refillRequestId}/respond` | T | Cl | `refill-requests:respond` | pw | R | | | FR-MED-01 | B5 | Answers both renewal and change requests (T35). **Written** 2026-11-17 (Thulasi's spec on #85) (`respondToRefillRequest`): `approve` creates a draft prescription (`newPrescriptionId`) that the prescriber safety-checks, signs and sends as any other (D99, D25); `decline` needs a reason; MD and APP only (D110); audited `pw` (was `sg`: approving signs nothing) |
| 130 | GET | `/pharmacies` | T | Ad | `pharmacies:read` | – | – | | | FR-PAT-01, FR-MED-01 | B1 | Query `q`, `postalCode`, `mailOrder` (pharmacy data, not PHI). **Moved to batch 1** (D50, 2026-10-24); contract written |
| 131 | POST | `/patients/{patientId}/medication-history/fetch` | T | Cl | `medication-history:fetch` | pr | R | | ✓ | FR-MED-01 | B5 | |
| 394 | GET | `/patients/{patientId}/therapy-plans` | T | Cl | `therapy-plans:read` | pr | – |  | | #635 W10 | #635 | **Written** 2026-12-24 (Thulasi's spec on #635) (`listTherapyPlans`): newest first; entered-in-error left out; chart rules (D37, D138) |
| 395 | POST | `/patients/{patientId}/therapy-plans` | T | Cl | `therapy-plans:create` | pw | R |  | | #635 W10 | #635 | (`createTherapyPlan`): a draft; a medicine activity never orders or sends (D97, D99) |
| 396 | GET | `/therapy-plans/{therapyPlanId}` | T | Cl | `therapy-plans:read` | pr | – |  | | #635 W10 | #635 | (`getTherapyPlan`) |
| 397 | PATCH | `/therapy-plans/{therapyPlanId}` | T | Cl | `therapy-plans:update` | pw | – | ✓ | | #635 W10 | #635 | (`updateTherapyPlan`): drafts only |
| 398 | POST | `/therapy-plans/{therapyPlanId}/activate` | T | Cl | `therapy-plans:change-status` | pw | R | ✓ | | #635 W10 | #635 | (`activateTherapyPlan`): draft or on hold to active |
| 399 | POST | `/therapy-plans/{therapyPlanId}/hold` | T | Cl | `therapy-plans:change-status` | pw | R | ✓ | | #635 W10 | #635 | (`holdTherapyPlan`): reason required |
| 400 | POST | `/therapy-plans/{therapyPlanId}/complete` | T | Cl | `therapy-plans:change-status` | pw | R | ✓ | | #635 W10 | #635 | (`completeTherapyPlan`) |
| 401 | POST | `/therapy-plans/{therapyPlanId}/revoke` | T | Cl | `therapy-plans:change-status` | pw | R | ✓ | | #635 W10 | #635 | (`revokeTherapyPlan`): reason required |
| 402 | POST | `/therapy-plans/{therapyPlanId}/entered-in-error` | T | Cl | `therapy-plans:entered-in-error` | pw | R | ✓ | | #635 W10 | #635 | (`markTherapyPlanEnteredInError`): nothing deleted (D14) |

## 8. Orders and results — Thulasi (signed off, issue #3)

| # | Method | Path | Owner | Store | Permission | Audit | Idem | IfM | 202 | FRS | B | Change |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 132 | GET | `/lab-compendium` | T | Ad | `lab-compendium:read` | – | – | | | FR-ORD-01 | B5 | **Written** 2026-11-17 (Thulasi's spec on #85) (`listOrderableTests`): query `q` (start of a word in the name, or the code) and `category` (`laboratory` \| `imaging`); no `labId` |
| 133 | GET | `/lab-compendium/{testId}/questions` | T | Ad | `lab-compendium:read` | – | – | | | FR-ORD-01 (AOE) | B5 | |
| 134 | POST | `/orders` | T | Cl | `orders:create` | pw | R | | | FR-ORD-01 | B5 | **Written** 2026-11-17 (Thulasi's spec on #85) (`createOrder`): a draft; `409 duplicate-order` when the same test is active for the patient from the last 7 days, resend with `duplicateOverrideReason` |
| 135 | GET | `/orders` | T | Cl | `orders:read` | pr | – | | | FR-ORD-01 | B5 | Query `patientId` (required), `encounterId`, `status` (the tracking status). **Written** 2026-11-17 (Thulasi's spec on #85) (`listOrders`) |
| 136 | GET | `/orders/{orderId}` | T | Cl | `orders:read` | pr | – | | | FR-ORD-01 | B5 | **New** (agreed, T32). **Written** 2026-11-17 (Thulasi's spec on #85) (`getOrder`) |
| 137 | POST | `/orders/{orderId}/medical-necessity-check` | T | Ad | `orders:medical-necessity-check` | pw | – | | | FR-ORD-01 (ABN) | B5 | |
| 138 | POST | `/orders/{orderId}/sign-and-send` | T | Cl | `orders:sign-and-send` | sg | R | ✓ | | FR-ORD-01 | B5 | **Written** 2026-11-17 (Thulasi's spec on #85) (`signAndSendOrder`): signs, Provenance and `ORM^O01` through the outbox in one transaction (D25) |
| 139 | POST | `/orders/{orderId}/cancel` | T | Cl | `orders:cancel` | pw | R | ✓ | | FR-ORD-01 | B5 | Allowed while `ordered`, `sent` or `received`; once `resulted` or cancelled → `409 invalid-state-transition` (T34: collection isn't tracked, so the result is the cut-off; Thulasi on #400). **Written** 2026-11-17 (Thulasi's spec on #85) (`cancelOrder`): a sent order also queues a cancel (`ORM^O01`, `CA`) |
| 228 | POST | `/orders/{orderId}/entered-in-error` | T | Cl | `orders:entered-in-error` | pw | R | ✓ | | FR-ORD-01 | B5 | **New** (permission from T13). **Drafts only, confirmed by Thulasi** (issue #3): it mirrors prescriptions; a signed order uses cancel (#139), before specimen collection. **Written** 2026-11-17 (Thulasi's spec on #85) (`markOrderEnteredInError`) |
| 140 | GET | `/orders/{orderId}/requisition` | T | F | `orders:read` | ex | – | | | FR-ORD-01 | B5 | Returns a file download link, generated on demand through the file service; audited as `ex` (agreed, T33) |
| 141 | GET | `/orders/{orderId}/labels` | T | F | `orders:read` | ex | – | | | FR-ORD-01 | B5 | Same |
| 142 | GET | `/results` | T | Cl | `results:read` | pr | – | | | FR-ORD-02 | B5 | Query `unreviewed`, `patientId` |
| 143 | GET | `/results/{resultId}` | T | Cl | `results:read` | pr | – | | | FR-ORD-02 | B5 | |
| 144 | POST | `/results/{resultId}/acknowledge` | T | Ad | `results:acknowledge` | pw | – | | | FR-ORD-02 | B5 | |
| 145 | GET | `/unmatched-results` | T | Ad | `unmatched-results:read` | pr | – | | | FR-ORD-02 | B5 | |
| 146 | POST | `/unmatched-results/{unmatchedResultId}/match` | T | Ad+Cl | `unmatched-results:match` | pw | – | | | FR-ORD-02 | B5 | Body `{ patientId, orderId? }`: `orderId` optional for outside results with no order of ours (T35) |
| 229 | POST | `/unmatched-results/{unmatchedResultId}/reject` | T | Ad | `unmatched-results:reject` | pw | – | | | FR-ORD-02 | B5 | **New** (T34): `{ reason }`; rejected items are kept, never deleted |
| 147 | POST | `/encounters/{encounterId}/in-office-results` | T | Cl | `in-office-results:create` | pw | S | | | FR-ORD-02 | B5 | |
| 320 | GET | `/referrals` | T | Cl | `orders:read` | pr | – | | | §3.9 | B5 | **New**, written 2026-11-17 (Thulasi's spec on #85) (`listReferrals`): outbound referrals; with `patientId` that patient's, without it the ones the user sent; `x-release: P1` (FRS §3.9) |
| 321 | POST | `/referrals` | T | Cl | `orders:sign-and-send` | sg | R | | | §3.9 | B5 | **New**, written 2026-11-17 (Thulasi's spec on #85) (`createReferral`): created and signed in one step, status `sent`; the specialty is a NUCC taxonomy code from a fixed list of ten |
| 322 | POST | `/referrals/{referralId}/status` | T | Cl | `orders:sign-and-send` | pw | R | ✓ | | §3.9 | B5 | **New**, written 2026-11-17 (Thulasi's spec on #85) (`updateReferralStatus`): `sent` → `scheduled` → `completed`, `cancelled` from either (note required); `If-Match` takes the referral's `version` |

## 9. Files, practice setup, billing, documents, inbox, exports — Anand

| # | Method | Path | Owner | Store | Permission | Audit | Idem | IfM | 202 | FRS | B | Change |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 148 | POST | `/files/upload-url` | A | F | `files:create` | pw | S | | | §3.9 | B1 | **Contract written in the batch 1 follow-up** (2026-10-24, D52): returns `201` with the upload ticket |
| 149 | POST | `/files/{fileId}/complete` | A | F | `files:create` | pw | – | | ✓ | §3.9, TA §9 scan | B1 | Scan is async: operation kind `file.scan`. **Contract written in the batch 1 follow-up** (2026-10-24, D52) |
| 150 | GET | `/files/{fileId}/download-url` | A | F | `files:read` | ex | – | | | §3.9 | B1 | Plus purpose-based check. **Contract written in the batch 1 follow-up** (2026-10-24, D52) |
| 151–154 | GET, POST, GET `{facilityId}`, PATCH `{facilityId}` | `/facilities` | A | Cl | `practice-setup:read\|create\|update` | adm | S on POST | ✓ on PATCH | | §3.10 | B1 | Single GET added |
| 155–158 | same 4 | `/locations` | A | Cl | same | adm | S | ✓ | | §3.10 | B1 | Same |
| 159–162 | same 4 | `/providers` | A | Cl | same | adm | S | ✓ | | §3.10 (NPIs) | B1 | Same |
| 163–166 | same 4 | `/appointment-types` | A | Ad | same | adm | S | ✓ | | FR-SCH-01 | B1 | Same |
| 167–170 | same 4 | `/provider-schedules` | A | Ad | `practice-setup:read`; writes `provider-schedules:create\|update` (FD, ADM; D66) | adm | S | ✓ | | FR-SCH-01 | B1 | Same. Writes split from `practice-setup:*` (D66, 2026-10-24) |
| 171–174 | same 4 | `/fee-schedules` | A | Ad | same | adm | S | ✓ | | FR-RCM-02 | B1 | Same |
| 175–178 | same 4 | `/practice-payers` | A | Ad | same | adm | S | ✓ | | FR-RCM-01, §3.10 onboarding | B1 | **Was `/payers`** (Vimal, 2026-10-23): the practice's own payer setup, a payer chosen from the directory plus its enrollment status per transaction (`payer_enrollment`); practice-level table `practice_payer` (A39, in the locked schema) |
| 230 | GET | `/payers` | A | Ad | `payers:read` | – | – | | | FR-RCM-01 | B1 | **New** (Vimal, 2026-10-23): the platform payer directory, read-only; filters `payerName`, `externalPayerId`, `payerType`. Reference data, audit category `none` |
| 231 | GET | `/payers/{payerId}` | A | Ad | `payers:read` | – | – | | | FR-RCM-01 | B1 | **New**: one directory payer |
| 234 | GET | `/lab-providers` | A | Ad | `lab-providers:read` | – | – | | | FR-ORD-01, §3.10 onboarding | B1 | **New** (D48, 2026-10-23): read-only, like the payer directory |
| 235 | GET | `/lab-providers/{labProviderId}` | A | Ad | `lab-providers:read` | – | – | | | FR-ORD-01 | B1 | **New** (D48) |
| 179–182 | same 4 | `/lab-accounts` | A | Ad | same | adm | S | ✓ | | FR-ORD-01 | B1 | Same |
| 183–186 | same 4 | `/note-templates` | A | Ad | same | adm | S | ✓ | | FR-ENC-04 | B1 | Same; the two GETs take `note-templates:read` (D73, T42) so clinicians can start a templated note (2026-10-27) |
| 244–247 | same 4 | `/consent-requirements` | A | Ad | reads `consent-requirements:read` (FD, ADM); writes `practice-setup:create\|update` | adm | S | ✓ | | FR-PAT-01 | B1 | **New** (D59, 2026-10-24): consent kinds with the current `policyVersion` |
| 258–259 | GET, PATCH | `/practice-settings` | A | Ad | `practice-setup:read`; `practice-setup:update` (ADM) | adm | – | ✓ (PATCH) | | D39 | B1 | **New** (contracts follow-up 2, 2026-10-26, D39 amended): one setting today, whether registration shows the sexual-orientation and gender-identity fields; every signed-in user reads it through `GET /me` (`practiceSettings`). The response also carries the read-only `mrnPrefix` and `mrnSystem`, set at onboarding (D41; Anand's ask on #74, 2026-10-27) |
| 187 | POST | `/onboarding/import` | A | Ad+F | `onboarding:import` | adm | S | | ✓ | §3.10 onboarding | B1 | |
| 188 | GET | `/encounters/{encounterId}/superbill` | A | Cl | `superbills:read` | pr | – | | | FR-RCM-02 | B6 | |
| 189 | PATCH | `/encounters/{encounterId}/superbill` | A | Cl | `superbills:update` | pw | – | ✓ | | FR-RCM-02 | B6 | |
| 190 | POST | `/claims` | A | Ad | `claims:create` | pw | S | | | FR-RCM-02 | B6 | |
| 191 | GET | `/claims` | A | Ad | `claims:read` | pr | – | | | FR-RCM-02 | B6 | Query `status` |
| 192 | GET | `/claims/{claimId}` | A | Ad | `claims:read` | pr | – | | | FR-RCM-02 | B6 | |
| 193 | POST | `/claims/{claimId}/scrub` | A | Ad | `claims:scrub` | pw | – | | | FR-RCM-02 | B6 | |
| 194 | POST | `/claims/{claimId}/submit` | A | Ad | `claims:submit` | pw | R | | | FR-RCM-02 | B6 | |
| 195 | POST | `/claims/{claimId}/status-check` | A | Ad | `claims:status-check` | pr | R | | | FR-RCM-02 | B6 | |
| 196 | POST | `/claims/{claimId}/correct` | A | Ad | `claims:correct` | pw | R | | | FR-RCM-02 | B6 | |
| 197 | POST | `/claims/{claimId}/void` | A | Ad | `claims:void` | pw | R | | | FR-RCM-02 | B6 | |
| 198 | POST | `/patients/{patientId}/payments` | A | Ad | `payments:create` | pw | R | | | FR-RCM-03, FR-SCH-02 copay | B1 | Charges money. **Moved to batch 1** (D58, 2026-10-24): response carries `receiptFileId` |
| 199 | POST | `/payments/card-session` | A | Ad | `payments:card-session` | pw | R | | | FR-RCM-03 | B1 | **Moved to batch 1** (D58): hosted fields token, card numbers never reach our servers |
| 200 | GET | `/remittances` | A | Ad | `remittances:read` | pr | – | | | FR-RCM-03 | B6 | |
| 201 | POST | `/remittances/{remittanceId}/post` | A | Ad | `remittances:post` | pw | S | | | FR-RCM-03 (P0 stretch) | B6 | |
| 202 | GET | `/reports/ar-aging` | A | C | `billing-reports:read` | pr | – | | | FR-RCM-03 | B6 | |
| 203 | GET | `/reports/charges-payments` | A | C | `billing-reports:read` | pr | – | | | FR-RCM-03 | B6 | |
| 204 | GET | `/documents` | A | Cl+F | `documents:read` | pr | – | | | §3.9 | B3 | |
| 205 | GET | `/patients/{patientId}/documents` | A | Cl+F | `documents:read` | pr | – | | | §3.9, #635 W11 | #635 | **Written** 2026-12-26 (#635 W11, Anand) (`listPatientDocuments`): the Media tab; filters `category`, `encounterId`, `dateFrom`, `dateTo`; newest `documentDate` first; superseded and entered-in-error left out; chart rules (D37, D138) |
| 206 | POST | `/documents` | A | Cl+F | `documents:create` | pw | S | | | §3.9 | B3 | |
| 207 | GET | `/documents/{documentId}` | A | Cl+F | `documents:read` | pr | – | | | §3.9 | B3 | Single GET implied by CAT |
| 208 | PATCH | `/documents/{documentId}` | A | Cl+F | `documents:update` | pw | – | ✓ | | §3.9 | B3 | |
| 403 | POST | `/patients/{patientId}/cover-sheets` | A | Ad+F | `documents:create` | pw | S | | | §3.9, #635 W11 | #635 | **New** (W11, Anand, 2026-12-26) (`createCoverSheet`): a scan cover sheet with a typed short code (8 characters, check character, unique per clinic, never reused, 30 days, files once) and its printable PDF (file purpose `cover-sheet`); the server never decodes a barcode (provisional, Vimal to confirm) |
| 404 | POST | `/cover-sheets/lookup` | A | Ad | `documents:create` | pr | – | | | §3.9, #635 W11 | #635 | **New** (W11) (`lookUpCoverSheet`): the sheet and its patient's summary from the typed code, in the body, never the URL; used and expired sheets returned with their status |
| 405 | POST | `/cover-sheets/{coverSheetId}/file` | A | Cl+F | `documents:create` | pw | S | | | §3.9, #635 W11 | #635 | **New** (W11) (`fileCoverSheetScan`): files an uploaded scan (purpose `document`) as a document of the sheet's patient, visit and order; a sheet files once |
| 209 | POST | `/faxes` | A | Ad+F | `faxes:create` | ex | R | | | §3.9 | B3 | Reaches a partner |
| 210 | GET | `/fax-inbox` | A | Ad+F | `fax-inbox:read` | pr | – | | | §3.9 | B3 | |
| 211 | POST | `/fax-inbox/{faxId}/file` | A | Ad+F | `fax-inbox:file` | pw | – | | | §3.9 | B3 | |
| 212 | POST | `/ccda/import` | A | Cl+F | `ccda:import` | pw | S | | ✓ | §3.9 | B6 | |
| 213 | GET | `/patients/{patientId}/ccda` | A | F | `ccda:export` | ex | – | | | §3.9 | B6 | **Anand's call (A27, D28):** if generation is slow, change to `POST /patients/{patientId}/ccda-exports` → 202 (API_STANDARDS §13) |
| 214 | GET | `/inbox` | A | Ad | `inbox:read` | pr | – | | | FR-ENC-05 | B3 | **Written in batch 3** (2026-10-26, D77): `view`, `itemType`, `status`, `priority`, `patientId`, `facilityId`, `dueBefore`; only kinds the user may read; restricted charts without access listed without the patient (D37) |
| 252 | GET | `/inbox/{inboxItemId}` | A | Ad | `inbox:read` | pr | – | | | FR-ENC-05 | B3 | **New** (batch 3, D77): the item with its thread and the `ETag` #215 needs |
| 255 | GET | `/inbox/summary` | A | Ad | `inbox:read` | – | – | | | FR-ENC-05 | B3 | **New** (batch 3, D77, Q10): badge counts only, no patient data |
| 215 | PATCH | `/inbox/{inboxItemId}` | A | Ad | `inbox:update` | pw | – | ✓ | | FR-ENC-05 | B3 | Take from a queue, reassign (ADM at their facilities, Q5), status `open`/`in-progress`/`on-hold`, priority, due time |
| 216 | POST | `/inbox/{inboxItemId}/complete` | A | Ad | `inbox:complete` | pw | – | | | FR-ENC-05 | B3 | Kinds that wait for an action are completed by it, not here (Q4) |
| 253 | POST | `/inbox/{inboxItemId}/cancel` | A | Ad | `inbox:update` | pw | – | | | FR-ENC-05 | B3 | **New** (batch 3, D77): a message or task closed by its creator, with a reason; nothing is deleted (D14) |
| 254 | POST | `/inbox/{inboxItemId}/replies` | A | Ad | `messages:create` | pw | S | | | FR-ENC-05 | B3 | **New** (batch 3, D77): message threads (D38); hands the item back to the other party. 2026-11-17: `toPatient` (default false) sends a reply on a `patient-message` item to the patient's portal thread (#333–335); notifications outside the app carry no content (D81) |
| 217 | POST | `/messages` | A | Ad | `messages:create` | pw | S | | | FR-ENC-05 | B3 | **Written in batch 3** (D77): `kind` `message` or `task`, one user or role, facility, title, body, priority, due time, optional patient and linked record (D67, D80) |
| 218 | POST | `/exports` | A | Ad+F | `exports:create` | ex | S | | ✓ | §3.10 | B6 | |
| 219 | GET | `/exports/{exportId}` | A | Ad+F | `exports:read` | ex | – | | | §3.10 | B6 | |

## 10. Communications and dashboard — Minalini

| # | Method | Path | Owner | Store | Permission | Audit | Idem | IfM | 202 | FRS | B | Change |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 220 | GET | `/message-templates` | M | Ad | `message-templates:read` | – | – | | | §3.9 | B3 | |
| 221 | POST | `/message-templates` | M | Ad | `message-templates:create` | adm | S | | | §3.9 | B3 | |
| 222 | PATCH | `/message-templates/{messageTemplateId}` | M | Ad | `message-templates:update` | adm | – | ✓ | | §3.9 | B3 | Also retires a template: `active: false` (no DELETE, D14); M16 |
| 248 | GET | `/message-templates/{messageTemplateId}` | M | Ad | `message-templates:read` | – | – | | | §3.9 | B3 | **New** (M16, 2026-10-24): returns the template with its `ETag`, which #222 needs for `If-Match` (list items carry no ETag, API_STANDARDS §11). Templates carry `active` (default `true`); the list returns active templates unless asked for all |
| 223 | GET | `/patients/{patientId}/communication-preferences` | M | Ad | `communication-preferences:read` | pr | – | | | §3.9 | B3 | |
| 224 | PUT | `/patients/{patientId}/communication-preferences` | M | Ad | `communication-preferences:update` | pw | – | ✓ | | §3.9 | B3 | |
| 225 | GET | `/patients/{patientId}/communications` | M | Ad | `communications:read` | pr | – | | | §3.9 | B3 | |
| 226 | GET | `/dashboards/operations` | M | C | `operations-dashboard:read` | – | – | | | §3.10 | B6 | Counts only, no PHI |

---

## Summary of changes from API_Catalogue.md

| Change | Endpoints | Decision |
|---|---|---|
| PHI search moved to POST | `GET /patients?search=` → `POST /patients/search` | VD-G2 |
| DELETE removed | `DELETE /encounters/{id}/diagnoses` → `POST …/diagnoses/{diagnosisId}/remove` and `…/entered-in-error` | VD-G1 |
| Generic entered-in-error split per type | `/records/{type}/{rid}/entered-in-error` → 9 per-type actions (#67, #70, #73, #83, #93, #97, #100, #103, #106) | VD-G6 |
| U.S. spelling | `/me/favourites` → `/me/favorites` | VD-G9 |
| `POST /encounters` scope | Unscheduled encounters only | VD-G4 |
| New endpoints from the Stage 1 gaps | #34–36, #44–45, #53, #61, #65, #76–77, #87–89 | Vimal, Stage 1 review |
| New endpoints from Stage 2 design | #15–16 (operations), #112 (chart summary read) | API_STANDARDS §13 |
| Agreed by Thulasi (issue #3) | #121–122, #136, #140–141 (links), new #227–229, state changes on #126–129, #139, #146; `/hooks/*` audited as `pw` | T31–T37 |
| Payers in two layers (Vimal, 2026-10-23) | `/payers` (#175–178) → `/practice-payers`; new read-only directory #230–231 (`payers:read`) | Needs Anand's review |
| Batch 1 review decisions (2026-10-23) | #232 coverage entered-in-error (D45), #233 dismiss a duplicate (D46), #234–235 read-only lab providers (D48) | Decided |
| Proposed to owners | Single GETs in practice setup and documents (Anand), #213 async export (Anand) | Pending owners |
| Batch 1 follow-up: Minalini's screen-mapping gaps (2026-10-24) | New #236–239 booking lists (D49), #240 merge list (D51), #241 summaries (D54), #242 undo check-in (D55), #243 reschedule (D61), #244–247 consent requirements (D59); #1–6, #14, #19, #148–150 written (D52, D53); #130 and #198–199 moved to batch 1 (D50, D58); `provider-schedules:create\|update` (D66) | D49–D70 |
| Contract batch 3: inbox, tasks and messages (2026-10-26) | #214–217 written; new #252 (single GET), #253 (cancel), #254 (replies), #255 (summary) | D77–D81 |
| Contracts follow-up 2 (2026-10-26) | New #256 single coverage, #257 single related person, #258–259 practice settings; `GET /me` gains `practiceSettings` | D39 (amended), D82 |
| Moved outside `/api/v1` | `/hooks/*`, `/health` (public through Nginx); `/ready` internal and **not in the contract** | API_STANDARDS §2; agreed T24 |

**Count:** 254 contract operations: 255 rows (27 platform, 24 patients, 12 scheduling and eligibility, 29 encounters and notes, 19 history, 9 AI, 17 medications, 18 orders, 80 Anand, 8 Minalini) minus `/ready` (#27), which is not in the contract. New rows are numbered from #227 so existing references stay valid; #230–231 are the payer directory, #232–235 come from D45, D46 and D48 (2026-10-23); #236–247 from the batch 1 follow-up (D49–D61, 2026-10-24); #248 from Minalini's M16 sign-off (2026-10-24); #249–251 from batch 2 (single GETs for problems, allergies and co-sign rules, 2026-10-24); #252–255 from batch 3 (inbox, 2026-10-26); #260–291 from portal batch B8a (D89, D92, 2026-10-26; P1, so not in the count above). Recounted when the contract is written.

## Later batches: items recorded on 2026-10-24 (no contract change now)

Minalini's clinical items from the screen mapping, to be written in the batch named; each gets its contract there, not before.

| Item | Batch | Note |
|---|---|---|
| Inbox task creation (`POST /messages`, #217) with assignee, due date and link to a record; clinicians request appointment changes this way (D67) | B3 | **Done in batch 3** (D77): `kind: task` |
| **Not in the MVP:** a self-service out-of-office forward for clinicians who are away. Until then, ADM reassigns their items and overdue items escalate (D79) | P1 | Anand |
| **Not in the MVP:** read / unread marks on inbox items (batch 3 plan Q11) | P1 | Anand, Minalini |
| Co-sign "return to author" with a comment (`POST /notes/{noteId}/cosign` with `decision: return`) | B4 | **Done in batch 2:** `cosignStatus: returned`; the note stays signed and the author answers with an addendum; event `note.cosign-returned` |
| Where patient instructions are stored (after-visit summary section vs. note section) | B4 | **Done in batch 2:** a note section, LOINC 69730-0, signed with the note and printed on the after-visit summary |
| Timeline filters (`GET /patients/{patientId}/timeline`: type, date range) | B4 | **Done in batch 2:** `types`, `dateFrom`, `dateTo` |
| Personal note templates (user-owned templates next to practice templates) | B4 | Stored with `note_template.owner_user_id` (there is no `user_clinical_preference`); the endpoint and permission are Anand's A46 and Thulasi's T42 (batch 2 plan Q2, Q3) |
| Results: filters (`unreviewed`, `patientId`, date range, abnormal), result versions, `acknowledge` body (comment, patient notified) | B5 | Thulasi |
| Orders: filters, cancel reason body, order sets, duplicate-order check at signing | B5 | Thulasi |
| Medication reconciliation request body (`POST /patients/{patientId}/medication-reconciliation`) | B5 | Thulasi |
| Whole-list interaction check (not only per prescription) | B5 | Thulasi |
| Prescription history per patient (`GET /patients/{patientId}/prescriptions`) | B5 | Thulasi |
| **Confirmed:** drug search is `GET /codes?system=rxnorm` (#74), no separate drug endpoint | B4 | Done in batch 2 |
| **Confirmed:** per-user alert suppression is in-product (FRS §3.4), in the medications batch | B5 | Thulasi |
| Vitals in U.S. customary UCUM units as entered (D69) | B4 | **Done in batch 2** |
| AI contract shapes from Minalini's Stage 3 design (D70) | B7 | **Written in batch 7** (2026-11-02, `ai.yaml`): her Stage 3 file is not in the repository, so the smallest shapes that meet D70; Minalini to confirm |

## Later batches: patient portal (B8, P1; mapped 2026-10-26)

Minalini's portal screens (#39) and her endpoint note (`frontend/src/features/portal/NOTE_FOR_VIMAL_PORTAL.md`), mapped to the decided shape (D83–D88).
- **Paths:** one `portal.yaml` under `/api/v1/portal`. Patient data sits under `/portal/me/...` with no patient ID; the patient comes from the session (`PAT`, D84). A record ID in a path must belong to the session's patient, otherwise `404`.
- **Ownership:** each operation keeps its owning module's `x-owner` (D83).
- **Release:** everything follows D86: drafts, entered-in-error records and psychotherapy notes are never shown, and items held by a clinician show as held.
- **Status (D89):** **B8a is in the contract** (#260–291 below, `x-release: P1`, served by the mock). The rows marked B8b are still only mapped; they follow their batches (D88).
- **Sign-in and enrollment** follow ADR-0013 (#67, proposed): the patient redeems the code with their date of birth and email **before** any account exists, and only then signs in.

| Screen | Her call | Decided path | x-owner | Staff data it reads | Batch (B8b: what it waits for) |
|---|---|---|---|---|---|
| Session | `GET /auth/session`, `POST /auth/refresh`, `POST /auth/logout` | `GET /portal/auth/session`, `POST /portal/auth/refresh`, `POST /portal/auth/logout` (patient realm, ADR-0013 §5) | thulasi | `admin.portal_session` (ADR-0013 §5) | **B8a** #262–264 |
| Sign-in | `POST /portal/auth/login` | `GET /portal/auth/login`, `GET /portal/auth/callback`: the patient realm's sign-in with multi-factor (code + PKCE), like the staff `#1–2` | thulasi | — | **B8a** #260–261 |
| Enrollment | (replaces registration, below) | `POST /portal/enrollments` `{ invitationCode, birthDate, email }`, public: redeems the code before any account exists, then the realm emails the set-up link (ADR-0013 §3); one answer for every failure. Staff side: `GET /patients/{patientId}/portal-account`, `POST /patients/{patientId}/portal-invitations` (code shown once), `POST …/portal-invitations/{invitationId}/revoke`, `POST /patients/{patientId}/portal-account/reset-factors`, `…/disable` and `…/enable` (ADM, D92) | thulasi (enrollment, factor reset, disable and enable); vimal (invitations, account) | `admin.portal_invitation`, `admin.portal_account` | **B8a** #265, #286–291 |
| Alerts and reminders | `GET /portal/alerts` | No separate endpoint: today's and upcoming appointments are `GET /portal/me/appointments?when=upcoming` | vimal | `appointment` | **B8a** #269 |
| Demographics | `GET`, `PUT /portal/demographics` | `GET /portal/me`; `POST /portal/me/change-requests` (proposed changes go to the front desk as an inbox task, not a direct write; name changes always reviewed) | vimal | `Patient`, `RelatedPerson` (emergency contact), employer (A45) | **B8a** #266–268 |
| E-signature | `GET`, `PUT /portal/signature` | `GET`, `PUT /portal/me/signature` (the PNG through the files flow) | anand | `binary_object` | B8b; B1 (files) |
| Reference lists | `GET /portal/reference-lists` | Not needed for B8a: the lists its screens use are enums in the contract. Revisit with forms | vimal | Code systems | B8b (forms) |
| Appointments | `GET /portal/appointments[/{appointmentId}]`, `POST …/cancel` | `GET /portal/me/appointments[/{appointmentId}]`, `POST /portal/me/appointments/{appointmentId}/cancel` (reason required) | vimal | `appointment` | **B8a** #269, #271–272 |
| Schedule and reschedule | `GET /portal/facilities`, `/portal/appointment-categories`, `/portal/providers`, `POST /portal/slots/search`, `POST /portal/appointments`, `POST …/reschedule` | `GET /portal/booking/facilities`, `/portal/booking/appointment-types`, `/portal/booking/providers` (bookable fields only, as D49); `GET /portal/me/slots?facilityId=&providerId=&appointmentTypeId=&date=` (no PHI, so `GET`); `POST /portal/me/appointments`, `POST /portal/me/appointments/{appointmentId}/reschedule` (`Idempotency-Key`, `409 booking-conflict`). The length comes from the appointment type, not a free 15–60-minute choice | vimal | Scheduling setup, `appointment` | **B8a** #270, #273–277 |
| Visit summary | `GET /portal/visit-summaries/{visitSummaryId}` | `GET /portal/me/visit-summaries`, `GET /portal/me/visit-summaries/{visitSummaryId}` (signed and released only, D86; a held one is listed as held, without content), `GET …/{visitSummaryId}/download-url` (the PDF, short-lived) | vimal | After-visit summary `document_reference` | **B8a** #278–280 |
| Video consult | `POST /portal/appointments/{appointmentId}/video-join` | `POST /portal/me/appointments/{appointmentId}/video-join` → `{ joinUrl }` | vimal | Telehealth appointment; Jitsi (P1) | B8b; B3; telehealth P1 |
| Messages | `GET /portal/messages?folder=`, `POST …/{messageId}/read`, `POST /portal/messages`, `POST …/trash`, `POST …/remove-from-trash`, `GET /portal/message-recipients` | **Written 2026-11-17** (#332–335): `GET`, `POST /portal/me/messages`, `GET /portal/me/messages/{threadId}`, `POST …/{threadId}/replies`. A thread is a `patient-message` inbox item routed to the practice's queue (D77); only staff replies with `toPatient: true` reach the portal. No folders, trash or recipient choice | anand | `work_item`, `work_item_event` | Demo (D119) |
| Test results | `GET /portal/results[/{resultId}]` | **Written 2026-11-17** (#331): `GET /portal/me/lab-results` (final, amended, corrected, appended only, Q32; held ones listed as held, without content, D90). Imaging results and one-result reads later | anand | `diagnostic_report`, `observation` | Demo (D119) |
| Health issues, allergies | `GET /portal/health-issues[/{id}]`, `/portal/allergies[/{id}]` | `GET /portal/me/problems[/{problemId}]`, `/portal/me/allergies[/{allergyId}]` (entered-in-error excluded, D24) | vimal | `condition`, `allergy_intolerance` | **B8a** #281–284 |
| Immunizations | `GET /portal/immunizations[/{id}]` | `GET /portal/me/immunizations[/{immunizationId}]` | to be decided (immunizations are P1, not in any batch yet) | `immunization` | Immunizations contract (P1) |
| Health trends | `GET /portal/vitals` | `GET /portal/me/vitals` | vimal | `observation` (vital signs) | **B8a** #285 |
| Prescriptions | `GET /portal/prescriptions`, `POST /portal/refill-requests`, `GET /portal/refill-requests/{id}` | `GET /portal/me/medications` (#300, written for the demo: prescriptions and reported medications in one list, with each prescription's transmission status); `GET`, `POST /portal/me/refill-requests` (#323–324, written 2026-11-17: a prescriber answers through `POST /refill-requests/{refillRequestId}/respond`; Schedule II not refillable) | thulasi | `medication_request`, refill requests | The list: demo (#300). Refills: B8b; B5 |
| Pay bills | `GET /portal/bills`, `POST /portal/payments` | `GET /portal/me/statements` (the ledger and statements are P1, D58); `POST /portal/me/payments/card-session` then `POST /portal/me/payments` (hosted fields only, Q17) | anand | Patient balance, `patient_payment` | B8b; B6; D58 |
| Documents | `GET /portal/documents?source=`, `POST /portal/documents` (multipart), `GET …/{documentId}/content` | `GET /portal/me/documents?source=`; uploads through the files flow (`POST /portal/me/files/upload-url`, then `…/complete`, scanned) and `POST /portal/me/documents`; `GET /portal/me/documents/{documentId}/download-url` (short-lived, not the content) | anand | `document_reference`, `binary_object` | B8b; B1 (files); B3 (documents) |
| Reports | `GET /portal/patient-report`, `…/ccr`, `…/ccd`, `…/pdf` | **Written 2026-11-17** (#336): `GET /portal/me/record-download-url?format=pdf\|fhir-r4` → a one-time link to `GET /portal/me/files/{fileId}/content` (#330, D105). C-CDA later (B6) | anand | PDF, FHIR R4 Bundle | Demo (D119) |
| Forms | `GET /portal/document-templates[/{id}]`, `PUT …/{id}`, `POST …/send-for-review`, `POST …/clear` | `GET /portal/me/forms[/{formId}]`, `PATCH /portal/me/forms/{formId}` (`If-Match`), `POST /portal/me/forms/{formId}/submit` (signature required), `POST /portal/me/forms/{formId}/clear` | anand | Consent requirements (D59), forms, `consent` | B8b; B1 (D59); B3 (documents) |
| Source code | (not in her note) | A "Source code" link on every portal page, to `/source.tar.gz` on the portal host (the running commit's source, with no version in the link because it shows before sign-in; ADR-0013 §1, D87). Not an API endpoint | thulasi (Nginx), with minalini | The build | — |

**B8a operations (D89, 2026-10-26).** All `x-release: P1`. Portal operations use `portalSessionCookie` and are audited with `actor: patient`, `patient: session` (SECURITY_MODEL §6). The `PAT` grants and the staff grants are proposed in NOTE_FOR_THULASI T45.

| # | Method | Path | Owner | Store | Permission | Audit | Idem | IfM | 202 | FRS | B | Change |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 260 | GET | `/portal/auth/login` | T | Ad | `public` | sec | – | | | §3.8 | B8a | **New**: patient realm sign-in, code + PKCE, `prompt=login`, no `login_hint` (ADR-0013 §1, §5) |
| 261 | GET | `/portal/auth/callback` | T | Ad | `public` | sec | – | | | §3.8 | B8a | **New**: new portal session, `__Host-shri_portal` |
| 262 | GET | `/portal/auth/session` | T | Ad | `authenticated` | – | – | | | §3.8 | B8a | **New**: patient display name, CSRF token, idle and absolute expiry (15 minutes, 4 hours) |
| 263 | POST | `/portal/auth/refresh` | T | Ad | `authenticated` | sec | – | | | §3.8 | B8a | **New**: "Stay signed in" |
| 264 | POST | `/portal/auth/logout` | T | Ad | `authenticated` | sec | – | | | §3.8 | B8a | **New**: also ends the realm session (back channel) |
| 406 | GET | `/portal/me/sessions` | T | Ad | `authenticated` | sec | – | | | §3.8, #635 Stage 5 | B8a | **New** (`listMyPortalSessions`): the account's live sessions, current one first; opaque ID and times only, no IP address or device |
| 407 | POST | `/portal/auth/logout-everywhere` | T | Ad | `authenticated` | sec | – | | | §3.8, #635 Stage 5 | B8a | **New** (`signOutOfPortalEverywhere`): ends every session of the account, this one included, and the realm's sessions (back channel) |
| 265 | POST | `/portal/enrollments` | T | Ad | `public` | sec | S | | | §3.8 | B8a | **Changed** 2026-11-19 (D124): from the **emailed link**: `{invitationToken, birthDate}` (token from the link's fragment, never a query string); the account's username is the chart's email; `200` with Keycloak's one-time set-password link (no second email); single use, 7 days, 5 wrong dates of birth lock it; one `422` for every failure; `Origin` must be the portal host |
| 338 | POST | `/portal/auth/demo-sign-in` | T | Ad | `public` | sec | – | | | §3.8 | B8a | **New**, written 2026-11-18, **demo servers only (D121)** (`signInToPortalForDemo`): mobile number + date of birth, no code, password or realm account; opens the portal session when exactly one chart matches; `404` unless `SHRI_DEMO=true` and the switch is on; `Origin` must be the portal host; one `401` `unauthenticated` for every refusal (only a body that doesn't match the schema is `422`); rate-limited per number and per address; the real sign-in (ADR-0013) returns after the demo |
| 344 | POST | `/portal/password-help` | T | Ad | `public` | sec (anonymous) | R | | | §3.8 | After demo | **New** 2026-11-19, D123 (`requestPortalPasswordHelp`): the patient "Forgot password?" for accounts with a password; `login` is a username or the chart's mobile number; same answer and token as #339 |
| 345 | POST | `/portal/password-help/status` | T | Ad | `public` | – | – | | | §3.8 | After demo | **New** 2026-11-19, D123 (`getPortalPasswordHelpStatus`): as #340 |
| 266 | GET | `/portal/me` | V | Cl | `portal-profile:read` | pr | – | | | §3.8 | B8a | **New**: own details with pending change requests; preferred language, race, ethnicity, marital status, and sexual orientation and gender identity where the practice shows them (D91) |
| 267 | GET | `/portal/me/change-requests` | V | Ad | `portal-profile:read` | pr | – | | | §3.8 | B8a | **New** |
| 268 | POST | `/portal/me/change-requests` | V | Ad | `portal-profile:request-change` | pw | S | | | §3.8 | B8a | **New**: a front-desk inbox task (D77); nothing on the chart changes until accepted (D91) |
| 269 | GET | `/portal/me/appointments` | V | Cl | `portal-appointments:read` | pr | – | | | §3.8 | B8a | **New**: `when` = `upcoming` or `past`; also feeds the alerts screen; a past visit carries `visitSummaryId` |
| 270 | POST | `/portal/me/appointments` | V | Cl | `portal-appointments:create` | pw | S | | | §3.8 | B8a | **New**: same rules as #51; length from the appointment type; `409 booking-conflict` |
| 271 | GET | `/portal/me/appointments/{appointmentId}` | V | Cl | `portal-appointments:read` | pr | – | | | §3.8 | B8a | **New** |
| 272 | POST | `/portal/me/appointments/{appointmentId}/cancel` | V | Cl | `portal-appointments:cancel` | pw | – | | | §3.8 | B8a | **New**: reason required; inside the practice's online window (`canCancel`) |
| 273 | POST | `/portal/me/appointments/{appointmentId}/reschedule` | V | Cl | `portal-appointments:reschedule` | pw | S | | | §3.8 | B8a | **New**: as #243 (D61), inside the online window (`canReschedule`) |
| 274 | GET | `/portal/booking/facilities` | V | Ad | `portal-booking:read` | – | – | | | §3.8 | B8a | **New**: bookable fields only (as D49) |
| 275 | GET | `/portal/booking/appointment-types` | V | Ad | `portal-booking:read` | – | – | | | §3.8 | B8a | **New**: types bookable online |
| 276 | GET | `/portal/booking/providers` | V | Ad | `portal-booking:read` | – | – | | | §3.8 | B8a | **New** |
| 277 | GET | `/portal/me/slots` | V | C | `portal-booking:read` | – | – | | | §3.8 | B8a | **New**: `facilityId`, `appointmentTypeId`, `date`, optional `providerId` |
| 278 | GET | `/portal/me/visit-summaries` | V | Cl | `portal-records:read` | pr | – | | | §3.8 | B8a | **New**: held ones listed as held (D86) |
| 279 | GET | `/portal/me/visit-summaries/{visitSummaryId}` | V | Cl | `portal-records:read` | pr | – | | | §3.8 | B8a | **New** |
| 280 | GET | `/portal/me/visit-summaries/{visitSummaryId}/download-url` | V | F | `portal-records:read` | ex | – | | | §3.8 | B8a | **New**: short-lived link; `409` while held |
| 281 | GET | `/portal/me/problems` | V | Cl | `portal-records:read` | pr | – | | | §3.8 | B8a | **New**: entered-in-error never shown (D24); a held problem listed as held, without content (D90) |
| 282 | GET | `/portal/me/problems/{problemId}` | V | Cl | `portal-records:read` | pr | – | | | §3.8 | B8a | **New**: a held problem returns only its `id` and `releaseStatus: held` (D90) |
| 283 | GET | `/portal/me/allergies` | V | Cl | `portal-records:read` | pr | – | | | §3.8 | B8a | **New** |
| 284 | GET | `/portal/me/allergies/{allergyId}` | V | Cl | `portal-records:read` | pr | – | | | §3.8 | B8a | **New** |
| 285 | GET | `/portal/me/vitals` | V | Cl | `portal-records:read` | pr | – | | | §3.8 | B8a | **New**: `type`, `dateFrom`, `dateTo`; units as entered (D69) |
| 286 | GET | `/patients/{patientId}/portal-account` | V | Ad | `portal-accounts:read` | pr | – | | | §3.8 | B8a | **New** (staff): account state and sign-in email, never a password, factor or code |
| 287 | POST | `/patients/{patientId}/portal-invitations` | V | Ad | `portal-invitations:create` | sec | – | | | §3.8 | B8a | **Changed** 2026-11-19 (D124): sends the invitation **by email** to the chart's address after the desk checks photo ID (`idChecked`); the response shows only `sentTo` (masked) and `expiresAt` (7 days), never a link or token; `422` `/email` when the chart has no email; re-invite replaces the open one; queued through the outbox |
| 288 | POST | `/patients/{patientId}/portal-invitations/{invitationId}/revoke` | V | Ad | `portal-invitations:revoke` | sec | – | | | §3.8 | B8a | **New** (staff) |
| 289 | POST | `/patients/{patientId}/portal-account/reset-factors` | T | Ad | `portal-accounts:reset-factors` | sec | – | | | §3.8 | B8a | **New** (staff): after an ID check, never on a call or email (ADR-0013 §2) |
| 290 | POST | `/patients/{patientId}/portal-account/disable` | T | Ad | `portal-accounts:disable` | sec | – | | | §3.8 | B8a | **New** (staff, ADM; D92): reason required; ends every portal session at once |
| 291 | POST | `/patients/{patientId}/portal-account/enable` | T | Ad | `portal-accounts:enable` | sec | – | | | §3.8 | B8a | **New** (staff, ADM; D92): reason required |
| 292 | GET | `/patients/{patientId}/appointments` | V | Cl | `appointments:read` | pr | – | | | FR-SCH-01 | B3 | **New** (Minalini's gap on #85): a patient's appointments, newest first, cursor-paged; optional `dateFrom`/`dateTo` with no cap; the user's facilities only; a restricted chart needs break-glass (D37) |
| 330 | GET | `/portal/me/files/{fileId}/content` | A | F | `authenticated` | ex (patient session) | – | | | §3.8 | Demo | **New** 2026-11-17 (`downloadPortalFileContent`; D105 for a patient session; Anand's request on #85): where every portal download link points (#280, #336); a one-time token bound to the patient's portal session and the file, about one minute; decrypts as it streams; every bad token the same `404`; the credentials-in-URL lint exception extended to this operation only |
| 331 | GET | `/portal/me/lab-results` | A | Cl | `portal-records:read` | pr (patient session) | – | | | §3.8 | Demo | **New** 2026-11-17 (`listPortalLabResults`): newest first; final, amended, corrected and appended only (Q32); a held report listed as held, with its `id` only (D90) |
| 332 | GET | `/portal/me/messages` | A | Ad | `portal-records:read` | pr (patient session) | – | | | §3.8 | Demo | **New** 2026-11-17 (`listPortalMessageThreads`): the patient's threads, no message text |
| 333 | POST | `/portal/me/messages` | A | Ad | `portal-messages:create` | pw (patient session) | S | | | §3.8 | Demo | **New** 2026-11-17 (`createPortalMessage`): a `patient-message` inbox item for the practice's queue (D77); subject 3–200, body 1–4000; no content in outside notifications (D81) |
| 334 | GET | `/portal/me/messages/{threadId}` | A | Ad | `portal-records:read` | pr (patient session) | – | | | §3.8 | Demo | **New** 2026-11-17 (`getPortalMessageThread`): the patient's messages and the staff replies sent with `toPatient: true` only |
| 335 | POST | `/portal/me/messages/{threadId}/replies` | A | Ad | `portal-messages:create` | pw (patient session) | S | | | §3.8 | Demo | **New** 2026-11-17 (`replyToPortalMessageThread`): `409` on a closed thread |
| 336 | GET | `/portal/me/record-download-url` | A | F | `portal-records:export` | ex (patient session) | – | | | §3.8, §3.9 | Demo | **New** 2026-11-17 (`getPortalRecordDownloadUrl`): "My records" as `pdf` or `fhir-r4`; released items only (D86, D90); a one-time link to #330 |
| 323 | GET | `/portal/me/refill-requests` | T | Cl | `portal-records:read` | pr (patient session) | – | | | §3.8 | B8b | **New**, written 2026-11-17 (Thulasi's spec on #85) (`listPortalRefillRequests`), newest first |
| 324 | POST | `/portal/me/refill-requests` | T | Cl | `portal-refill-requests:create` | pw (patient session) | R | | | §3.8, FR-MED-01 | B8b | **New**, written 2026-11-17 (Thulasi's spec on #85) (`createPortalRefillRequest`): a `MedicationRequest` with intent `proposal`; `409 invalid-state-transition` naming `/prescriptionId` (`not-active`, `refill-already-requested`, `not-refillable` for Schedule II); new patient permission (core follow-up) |

**Ruled out by the decisions, with their replacements:**

| Her call | Why not | Instead |
|---|---|---|
| `POST /portal/registrations`, `POST /portal/registrations/summary` (11-page self-registration that the practice approves) | D85: no self-registration that links to a chart, and no name and date-of-birth matching | Front-desk invitation code after an ID check, then `POST /portal/enrollments`. The patient's history and details arrive afterwards as patient-reported data through `/portal/me/change-requests` and forms, for clinician review |
| `POST /portal/auth/username-reminder` `{ firstName, lastName, birthDate, email, postalCode, phone }` | D85: no lookup by name and date of birth; recovery belongs to the patient realm | The realm's own recovery, by verified email or phone, rate-limited, never revealing whether an account exists (ADR-0013 §4) |
| `POST /portal/auth/password-reset`, `POST /portal/me/password` | D3, D85: our API never handles patient passwords | The patient realm's reset and account pages |
| `POST /portal/auth/login` with a password in our API | D85: the realm signs in, with multi-factor | `GET /portal/auth/login` → the realm, then `/portal/auth/callback` |
| `GET /portal/patient-report/ccr` | CCR is a legacy format; we export C-CDA (FRS §3.9) | `POST /portal/me/record-exports` with `ccda` or `pdf` |
| A free 15/30/45/60-minute length when booking | Lengths come from appointment types (practice setup) | Choose an appointment type |
| Proxy access (switching to a family member) | D85: P2 | Not in the MVP portal |

