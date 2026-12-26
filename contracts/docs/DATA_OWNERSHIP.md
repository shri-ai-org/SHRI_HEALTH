# Data ownership, consistency and lifecycles

Status: **PROPOSED** · Version 0.2 · 2026-10-23 · Author: Vimal (drafted with Claude Code)
**Signed off:** Thulasi (her parts, issue #3, 2026-10-22; §5.4–§5.6) and Anand (2026-10-23, D28).

**Since ADR-0011 (2026-10-23):** there is one PostgreSQL 18 database. Clinical data lives in FHIR-shaped tables (Sam's schema, PR #9) and administrative data in normalized tables, in three schemas: `clinical`, `admin` and `audit` (D1, D23). There is no HAPI, so there is no mirroring, no HAPI reconciliation, no HAPI-down failure mode and no partitions.

**Schema locked (D72, 2026-10-24); changes by migration.** Exact table and column names come from the locked schema's data dictionary. A remaining "pending schema lock" marker below means the name has not yet been checked against the locked schema; each batch resolves its own markers, and anything the schema lacks becomes a migration item for Anand. A table name still marked **pending schema lock** stays so until its batch checks it.

Fixed by source documents:

- **One database (D1, ADR-0011):** FHIR-shaped clinical tables and normalized admin tables in one PostgreSQL 18 database.
- **One transaction:** writes that belong together commit together, through each module's repository and Anand's helpers in `backend/app/db/` (root `CLAUDE.md`).
- **Outbox for partners only (D25):** labs, e-prescribing, clearinghouse, fax and SMS.
- **Signed records:** signing locks the row and writes its `Provenance` in the same transaction; every version is kept in `_history` (D8). The signed note row is the legal record.
- **No DELETE on clinical tables:** corrections use `entered-in-error`. A diagnosis removed before signing is set to `entered-in-error` with a reason and a Provenance record, and is excluded everywhere except audit (D24, §2.5).
- **Outside systems** read the read-only `/fhir` API (D22). Our screens use `/api/v1` only.

---

## 1. Storage patterns

| Code | Pattern | Consistency | Used for |
|---|---|---|---|
| **Cl** | **Clinical**: FHIR-shaped table in schema `clinical` | One transaction; the database keeps every version in `_history` | The 27 P0 FHIR resources: Patient, RelatedPerson, Practitioner, PractitionerRole, Organization, Location, Schedule, Appointment, Encounter, Composition, Condition, AllergyIntolerance, Observation, Procedure, FamilyMemberHistory, Medication, MedicationRequest, MedicationStatement, MedicationDispense, DetectedIssue, ServiceRequest, Specimen, DiagnosticReport, DocumentReference, Consent, Coverage, Provenance (P0_SCHEMA_SCOPE.md) |
| **Ad** | **Admin**: normalized table in schema `admin` | One transaction | Settings, users and roles, scheduling setup, visit flow, templates and favorites, CDS rules, inbox, compendium, eligibility, billing and claims, communications, AI records, duplicates and merges, integration messages |
| **Au** | **Audit**: append-only, hash-chained, in schema `audit` | Inserted in the same transaction as the change it records; never updated or deleted. `shri_app` has audit read and insert (D23); `/fhir` and the partner worker insert only | Audit events, break-glass |
| **F** | Files | File service; the database stores the file ID and hash | Card images, audio, PDFs, faxes, raw partner payloads (TA §6) |
| **C** | Computed | Read-only query over the tables above | Slots, status board, timeline, reports, dashboards |

## 2. Resources

US Core profiles are named from **US Core 9.0.0**, the current published version on hl7.org (checked 2026-10-22). The version we target is **still open** (schema locked; changes by migration, D72) (DECISIONS.md "Still open", owner Anand with management on ONC).

### 2.1 Vimal's resources

| Resource | API (base `/api/v1`) | Record | FHIR resource | US Core profile | Concurrency | Tables (locked schema, D72; batch 1 checked 2026-10-24, batch 2 named 2026-10-26) |
|---|---|---|---|---|---|---|
| Patient (demographics, contacts) | `/patients`, `/patients/{patientId}` | **Cl** | Patient | US Core Patient | Row version → ETag; `If-Match` on PATCH | `patient`, `human_name`, `contact_point`, `address`, `patient_contact`, `patient_communication`, `patient_race_ethnicity`, `patient_link`; D38/D39 columns not yet in the schema files: A45 |
| Patient identifiers (MRN, driver's license) | `/patients/{patientId}/identifiers` | **Cl** (child of Patient) | Patient.identifier | (US Core Patient) | Parent's ETag | `identifier`; the per-practice MRN counter (D41) is A45 |
| Related persons, emergency contacts | `/patients/{patientId}/related-persons` | **Cl** | RelatedPerson (emergency contacts, guarantors, subscribers; P0_SCHEMA_SCOPE.md) | US Core RelatedPerson | Row version | `related_person`, `related_person_relationship` |
| Coverage (insurance) | `/patients/{patientId}/coverages`; ends by `endDate`, mistakes via `…/{coverageId}/entered-in-error` (D45) | **Cl** | Coverage | US Core Coverage | Row version; `If-Match` on PATCH | `coverage`, `coverage_payor`, `coverage_class`, `coverage_cost_to_beneficiary`; payers in **Ad** (`payer`, `practice_payer`) |
| Card images | `…/coverages/{coverageId}/card-images` | **F** | — | — | Append-only | `coverage_card_image` (file IDs) |
| Consents | `/patients/{patientId}/consents` | **Cl** | Consent | none in US Core 9.0.0 | Insert-only; revocation is a new version | `consent`, `consent_category`, `consent_performer`, `consent_verification` |
| Preferred pharmacy | `/patients/{patientId}/preferred-pharmacy` | **Ad** | — | — | Row version | `patient_pharmacy` (one default per patient) |
| Restriction flag | `/patients/{patientId}/restrict`, `/unrestrict` | **Cl** | Patient (restricted-chart flag) | — | State action | `patient` (`meta_security` R or V) |
| Timeline | `/patients/{patientId}/timeline` | **C** | — | — | Read-only | — |
| Duplicates, merges | `/duplicates`, `/duplicates/{duplicateId}/merge`, `/duplicates/{duplicateId}/dismiss` (D46), `/patient-merges/{mergeId}/undo` | **Ad** + **Cl** | Patient.link (`replaced-by` / `replaces`) | US Core Patient | Lock both patients during merge | `duplicate_candidate`, `duplicate_match_evidence`, `patient_merge`, `patient_merge_record` |
| Slots | `/slots` | **C** | Slot is computed, not stored | — | Read-only | `schedule`, `schedule_actor`, `schedule_availability_rule`, `availability_rule_appointment_type`, `schedule_exception`, `appointment` |
| Appointment | `/appointments`, `/appointments/{appointmentId}` | **Cl** | Appointment | none in US Core 9.0.0 | Row version; no double booking (database exclusion constraint, plus the provider-day lock, VG Step 3) | `appointment`, `appointment_participant`, `appointment_reason`; visit flow in **Ad** (`visit_flow_event`) |
| Status board | `/status-board` | **C** | — | — | Read-only | — |
| Eligibility check | `/eligibility-checks`, `/appointments/{appointmentId}/eligibility-checks` | **Ad** + **F** (raw X12) | — | — | Insert-only; status by system | `eligibility_check`, `eligibility_service_type`, `eligibility_benefit` |
| Encounter | `/encounters`, `/encounters/{encounterId}` | **Cl** | Encounter | US Core Encounter | Row version | `encounter`, `encounter_participant`, `encounter_location`, `encounter_reason`, `encounter_type`, `encounter_status_history`; entered-in-error with `provenance`, `provenance_agent` |
| Vitals | `/encounters/{encounterId}/vitals`, `/patients/{patientId}/vitals` | **Cl** | Observation (category `vital-signs`) | US Core Vital Signs, plus the specific profiles (Blood Pressure, Body Height, Body Weight, BMI, Body Temperature, Heart Rate, Respiratory Rate, Pulse Oximetry, Head Circumference) | Insert-only; corrections are entered-in-error + new | `observation`, `observation_category`, `observation_coding`, `observation_component` (blood pressure), `observation_interpretation`; entered-in-error with `provenance`, `provenance_agent` |
| Encounter diagnoses | `/encounters/{encounterId}/diagnoses` | **Cl** | Condition (category `encounter-diagnosis`) | US Core Condition Encounter Diagnosis | Row version; see §2.5 | `condition`, `condition_category`, `condition_coding`, `encounter_diagnosis` (rank 1–12); removal and entered-in-error with `provenance`, `provenance_agent` (D24) |
| Code search | `/codes` | **Ad** (terminology) | — | — | Read-only | `code_system`, `concept`, `concept_property` |
| Note (draft, versions, signed) | `/encounters/{encounterId}/notes`, `/notes/{noteId}`, `/notes/{noteId}/versions` | **Cl** | Composition + Provenance (P0_SCHEMA_SCOPE.md: clinical notes, signing, co-signature, addenda) | US Core Provenance. Composition has no US Core profile in 9.0.0; US Core exposes clinical notes through DocumentReference, so how `/fhir` presents notes is part of Anand's facade design (guide v2, Step 5) | Row version; `If-Match` on PATCH and sign (VG Step 5); versions in `_history` | `composition`, `composition_section`, `composition_section_entry`, `composition_author`, `composition_attester`; signing with `provenance`, `provenance_agent`, `provenance_signature`; versions in `fhir_resource_history` |
| Addendum | `/notes/{noteId}/addenda` | **Cl** | Composition (addendum) + Provenance | US Core Provenance | Insert-only | `composition` with `composition_relates_to` `appends`, signed at once (`composition_attester`) |
| Co-signature | `/notes/{noteId}/cosign` | **Cl** | Provenance (co-signer as an additional agent) | US Core Provenance | `If-Match` on the note | `composition_attester`, `provenance`, `provenance_agent`; co-sign status and review rows are A46 |
| Co-signature rules | `/cosign-rules` | **Ad** | — | — | Row version | `cosign_rule`; its `version` column is A46 |
| Favorites | `/me/favorites` | **Ad** | — | — | Row version, PUT with `If-Match` | `user_favorite`, referring to `note_template`; its `version` column is A46 |
| After-visit summary | `/encounters/{encounterId}/after-visit-summary` | **F** + **Cl** | Composition (after-visit summary) | — | Generated per signed note version | `document_reference`, `document_reference_content` (linked to the signed `composition`); the PDF in `binary_object` |
| Problem list | `/patients/{patientId}/problems` | **Cl** | Condition (category `problem-list-item`) | US Core Condition Problems and Health Concerns | Row version; `If-Match` on PATCH | `condition`, `condition_category`, `condition_coding`, `condition_body_site`, `annotation`; entered-in-error with `provenance`, `provenance_agent` |
| Allergies | `/patients/{patientId}/allergies` | **Cl** | AllergyIntolerance | US Core AllergyIntolerance | Same | `allergy_intolerance`, `allergy_intolerance_coding`, `allergy_intolerance_reaction`, `allergy_reaction_manifestation`, `annotation`; entered-in-error with `provenance`, `provenance_agent` |
| Family history | `/patients/{patientId}/family-history` | **Cl** | FamilyMemberHistory | US Core FamilyMemberHistory | Insert + entered-in-error | `family_member_history`, `family_member_history_condition`, `annotation`; entered-in-error with `provenance`, `provenance_agent` |
| Social history | `/patients/{patientId}/social-history` | **Cl** | Observation (category `social-history`) | US Core Smoking Status Observation (smoking); US Core Simple Observation or Observation Occupation for others | Insert + entered-in-error | `observation`, `observation_category`, `observation_coding`, `annotation`; entered-in-error with `provenance`, `provenance_agent`; occupation, industry and tribal affiliation are A45 |
| Surgical history | `/patients/{patientId}/surgical-history` | **Cl** | Procedure | US Core Procedure | Insert + entered-in-error | `procedure`, `procedure_coding`, `procedure_body_site`, `procedure_performer`, `annotation`; entered-in-error with `provenance`, `provenance_agent` |
| Encounter audio | `/encounters/{encounterId}/audio` | **F** + **Ad** | — | — | Insert-only; needs an active recording consent of the same patient (database-enforced) | AI audio table |
| Transcription | `/ai/transcriptions` | **Ad** | — | — | Insert-only; edits are new versions | AI transcript and request tables |
| AI note draft | `/ai/note-drafts` | **Ad** → **Cl** (becomes a draft Composition) | — | — | — | AI request and suggestion tables, Composition |
| Chart summary | `/ai/chart-summaries` | **Ad** | — | — | Insert-only | AI request and suggestion tables |
| AI decision | `/ai/suggestions/{suggestionId}/decision` | **Ad** | Provenance records AI involvement on the signed note | US Core Provenance | Recorded once per suggestion (database-enforced) | AI suggestion table |
| AI settings | `/ai-settings` | **Ad** | — | — | Row version, PUT with `If-Match` | AI settings table |

### 2.2 Thulasi's resources (signed off on issue #3)

| Resource | API | Record | FHIR resource | US Core profile | Concurrency |
|---|---|---|---|---|---|
| Users, roles | `/users`, `/roles`, `/users/{userId}/roles` | **Ad** (synced with Keycloak) | Practitioner link for clinical users | US Core Practitioner | Row version |
| Audit events | `/audit-events`, `/reports/chart-access` | **Au** (append-only, per-clinic hash chain) | AuditEvent is served from the audit table | — | Append-only |
| Break-glass grants | `/patients/{patientId}/break-glass` | **Au** | — | — | Insert-only |
| Integration messages | `/admin/integration-messages` | **Ad** + **F** (raw payloads) | — | — | System only |
| Medication list | `/patients/{patientId}/medications` | **Cl** | MedicationRequest with `intent` and `reported[x]` for patient-reported items (D28: Thulasi T36, Anand A35) | US Core MedicationRequest; US Core Medication | Row version |
| Prescription | `/prescriptions` | **Cl** | MedicationRequest + Provenance | US Core MedicationRequest; US Core Provenance | `If-Match` on edits and sign-and-send |
| Safety alerts, overrides | `/prescriptions/{prescriptionId}/safety-check`, `/alerts/{alertId}/override` | **Cl** | DetectedIssue (rule-based alerts and override reasons) | — | Insert-only |
| Refill and change requests | `/refill-requests` with `type`: `renewal` \| `change` (T35) | **Ad** (e-prescribing transactions) | MedicationRequest on approval | US Core MedicationRequest | State machine |
| Pharmacy directory | `/pharmacies` | **Ad** | — | — | Read-only |
| Outside medication history | `/patients/{patientId}/medication-history/fetch` | **Cl** | MedicationDispense | US Core MedicationDispense | Insert-only |
| Lab compendium | `/lab-compendium` | **Ad** | — | — | Read-only (loaded by Anand's onboarding) |
| Order | `/orders` | **Cl** | ServiceRequest + Provenance | US Core ServiceRequest; US Core Provenance | `If-Match` on edits |
| Order status history | (inside `/orders/{orderId}`) | **Ad** | — | — | Append-only |
| Specimen | (inside orders) | **Cl** | Specimen | US Core Specimen | — |
| Result | `/results` | **Cl** | DiagnosticReport + Observation | US Core DiagnosticReport Profile for Laboratory Results Reporting; US Core Laboratory Result Observation | Versions by lab corrections; a final result changes only as `corrected` / `amended` (database-enforced) |
| Result acknowledgement | `/results/{resultId}/acknowledge` | **Ad** | — | — | Insert-only |
| Unmatched results | `/unmatched-results` | **Ad** + **F** | — | — | State machine |
| In-office results | `/encounters/{encounterId}/in-office-results` | **Cl** | Observation | US Core Laboratory Result Observation or US Core Observation Clinical Result (Anand, with the US Core version) | Insert-only |

~~NEEDS DECISION (Thulasi, Anand): Thulasi's T36 represents the medication list as MedicationRequest with `intent` and `reported[x]`, which is how US Core profiles it. The approved P0 scope puts the medication list in a MedicationStatement table. Both tables exist in Sam's schema. It needs deciding whether `/api/v1` writes the list to MedicationStatement and `/fhir` presents it as US Core MedicationRequest, or the list is kept in MedicationRequest.~~ **Decided (D28):** Thulasi (T36) and Anand (A35) agree: the medication list is `MedicationRequest` with `intent` and `reported[x]`, as US Core profiles it. `MedicationStatement` is tagged P1 during Anand's tagging: the table is kept, not locked (P0_SCHEMA_SCOPE.md).

### 2.3 Anand's resources

| Resource | API | Record | FHIR resource | US Core profile |
|---|---|---|---|---|
| Files | `/files/…` | **F** + **Ad** metadata | — | — |
| Facilities, locations | `/facilities`, `/locations` | **Cl** | Organization, Location | US Core Organization, US Core Location |
| Practice settings | `/practice-settings` (read for everyone through `GET /me`) | **Ad**: `tenant_setting` rows with their `setting_definition` (A49); today `registration.show_sogi_fields` (D39) | — | — |
| Providers | `/providers` | **Cl** | Practitioner, PractitionerRole | US Core Practitioner, US Core PractitionerRole |
| Appointment types, provider schedules, fee schedules, lab accounts, note templates | `/appointment-types`, `/provider-schedules`, `/fee-schedules`, `/lab-accounts`, `/note-templates` | **Ad** (provider calendars as FHIR Schedule in **Cl**) | Schedule (for provider calendars) | — |
| Payer directory | `/payers` (read-only) | **Ad**, platform-wide (`payer`, `payer_clearinghouse_id`); maintained by the platform from the clearinghouse payer list (Vimal, 2026-10-23) | Organization | US Core Organization |
| Lab providers | `/lab-providers` (read-only, D48) | **Ad** (`lab_provider`); set up by onboarding or the platform; lab accounts stay practice-level (`/lab-accounts`) | — | — |
| Practice payers | `/practice-payers` | **Ad**: a directory payer the practice works with, and its enrollments: `practice_payer` (A39: `is_active`, `version`) and `payer_enrollment` | — | — |
| Onboarding import | `/onboarding/import` | **Ad** + **F** | — | — |
| Superbill, charges | `/encounters/{encounterId}/superbill` | **Ad** | — | — |
| Claims, claim status events | `/claims` | **Ad** + **F** (X12) | — (FHIR Claim not used) | — |
| Patient payments, card sessions | `/patients/{patientId}/payments`, `/payments/card-session` | **Ad** (card data stays with the processor, FRS FR-RCM-03; card numbers are rejected by the database) | — | — |
| Remittances | `/remittances` | **Ad** + **F** (835) | — | — |
| Billing reports | `/reports/ar-aging`, `/reports/charges-payments` | **C** | — | — |
| Documents | `/documents`, `/patients/{patientId}/documents` | **Cl** + **F** | DocumentReference | US Core DocumentReference |
| Faxes, fax inbox | `/faxes`, `/fax-inbox` | **Ad** + **F**; filed faxes become DocumentReference (**Cl**) | DocumentReference | US Core DocumentReference |
| C-CDA import and export | `/ccda/import`, `/patients/{patientId}/ccda` | **Cl** + **F** | DocumentReference | US Core DocumentReference |
| Inbox, messages | `/inbox`, `/messages` | **Ad** (`work_item`, `work_item_event`; staff messages and their threads are an approved P0 item, D38, D77); lifecycle §5.9 | — | — |
| Exports | `/exports` | **Ad** + **F** | — | — |

### 2.4 Minalini's resources

| Resource | API | Record |
|---|---|---|
| Message templates | `/message-templates` | **Ad** |
| Communication preferences | `/patients/{patientId}/communication-preferences` | **Ad** |
| Communications log | `/patients/{patientId}/communications` | **Ad** |
| Operations dashboard | `/dashboards/operations` | **C** (plain queries) |

### 2.5 Encounter diagnoses (decided)

Option B ("draft in ours, write to HAPI on signing") is **replaced by ADR-0011**: there is no HAPI, so a diagnosis is a Condition row in our database from the start.

| Step | What happens |
|---|---|
| Add | `POST /encounters/{encounterId}/diagnoses` inserts a Condition (category `encounter-diagnosis`) with Provenance, in one transaction |
| Remove before signing | `POST …/diagnoses/{diagnosisId}/remove` sets `verificationStatus = entered-in-error` with a reason, and writes a Provenance record of who removed it and why, in one transaction (D24). The diagnosis is then excluded from the chart, the problem list, decision support, AI summaries, claims and patient-facing views; it is kept only for audit. No DELETE |
| After signing | Only `POST …/diagnoses/{diagnosisId}/entered-in-error` with a reason; a diagnosis added later is a new Condition |
| "The encounter is signed" | Its first note reaches `final` (§5.3) |
| Billing | A charge can only point at a diagnosis on its own encounter (database-enforced composite key). The database refuses a charge or claim line that points at an entered-in-error diagnosis (D24) |

## 3. Consistency

### 3.1 One transaction

1. A request's writes, including clinical rows, admin rows, Provenance, the audit event and any outbox row for a partner, commit in **one database transaction**, or none of them do.
2. Each module writes through its own repository, using Anand's helpers in `backend/app/db/`. The helpers handle child tables, versions, Provenance and entered-in-error (Anand's guide v2, Step 3).
3. `tenant_db` sets `app.current_tenant_id`, `app.current_user_id` and `app.correlation_id` for the transaction; forced row-level security does the rest (D21).
4. No module reads or writes another module's tables directly; it calls that module's service.

### 3.2 Signed records (notes, prescriptions, orders)

1. Signing locks the row in the same transaction: signed content is frozen and the database blocks signed → draft.
2. The `Provenance` row is written in that transaction.
3. The database writes every committed version, with its child rows, to `_history` (read-only for the API).
4. **The signed note row is the legal record.** There is no second copy and no hash comparison.
5. Partner messages for signed prescriptions and orders (NewRx, ORM) are queued through the outbox in the same transaction (§3.3).

### 3.3 The outbox: external partners only (D25)

1. **Transactional.** `enqueue(db, partner, message_type, payload, idempotency_key, ordering_key=None)` writes the outbox row in the caller's transaction (Thulasi, T29). Its signature change comes as a separate core PR that all four review.
2. **Partners only:** labs, e-prescribing, clearinghouse, fax and SMS. It is never used for writes to our own database.
3. **Retries.** Exponential backoff with jitter. After the retry limit the job goes to the dead-letter queue with an alert, and an operator can replay it (`/admin/integration-messages/{id}/replay`, TA §7.1).
4. **Inbound partner data** (results, acknowledgements, replies) is filed by the integration worker's role in one transaction (D23).

### 3.4 Clinic isolation

There are no partitions. Clinic isolation is:

- **forced row-level security** on every clinic table, read from the settings `tenant_db` sets;
- **clinic-carrying links:** composite foreign keys that include the clinic ID, so a row can only point at a row of the same clinic;
- **same-patient links:** composite foreign keys that include the patient, so a patient's row can only point at the same patient's rows;
- **database roles that never bypass RLS** (D23).

Outside `/fhir` clients get their clinic from their machine token through Thulasi's core code (D22).

## 4. Concurrency control summary

| Kind | Mechanism | Source |
|---|---|---|
| Edits | Optimistic: row version → strong `ETag`; `If-Match` required on PATCH/PUT | VG Step 1; API_STANDARDS §11; ADR-0008 |
| Signing and co-signing | `If-Match` required: you sign exactly the version you saw | VG Step 5 |
| Booking | Database exclusion constraint against double booking, plus the provider-day lock in the booking transaction | VG Step 3; Sam's schema |
| Merge and undo merge | Lock both patient rows in a fixed order (lower UUID first) to avoid deadlocks | **PROPOSED** |
| State transitions | Guarded in the service with `SELECT … FOR UPDATE`, then checked against §5; signed and final states are also guarded by database triggers | **PROPOSED**; Sam's schema |
| Partner-bound actions | `Idempotency-Key` | VG Step 1; ADR-0007 |

## 5. Lifecycle state machines

Every state change goes through an action endpoint, never PATCH (API_STANDARDS §7.3). A transition not listed here → `409 invalid-state-transition`. Roles use the codes in SECURITY_MODEL §4.3. FHIR codes are used where FHIR defines the states.

### 5.1 Appointment (clinical `Appointment`; FHIR Appointment.status codes) — owner Vimal

```mermaid
stateDiagram-v2
  [*] --> booked: book
  booked --> booked: reschedule
  booked --> arrived: arrive
  booked --> checked_in: check-in
  arrived --> checked_in: check-in
  checked_in --> fulfilled: check out
  booked --> cancelled: cancel
  arrived --> cancelled: cancel
  checked_in --> cancelled: cancel (left without being seen)
  booked --> noshow: no-show
  fulfilled --> [*]
  cancelled --> [*]
  noshow --> [*]
```

| From → To | Endpoint | Who | Guards | Side effects |
|---|---|---|---|---|
| — → `booked` | `POST /appointments` | FD, ADM (`appointments:create`) | Patient active and not merged; slot free under the provider-day lock, unless the appointment type allows overbooking (FRS FR-SCH-01) | Eligibility check queued (VD-G3); reminders scheduled (Minalini); `appointment.booked` |
| `booked` → `booked` | `PATCH /appointments/{appointmentId}` | FD, ADM (`appointments:update`) | Room, reason for visit, staff note and patient instructions only; no slot or time fields (D61) | — |
| `booked`/`arrived` → `cancelled`, new `booked` | `POST /appointments/{appointmentId}/reschedule` `{ startAt, reasonCode, … }` | FD, ADM (`appointments:reschedule`, D61) | Reason required; the new slot follows the booking rules | One transaction: old appointment `cancelled` with the reason, new one `booked` with `rescheduledFromId`; eligibility re-queued if the date changes; `appointment.rescheduled` |
| `checked-in` → `booked` | `POST /appointments/{appointmentId}/undo-check-in` `{ reason }` | FD, ADM (`appointments:undo-check-in`, D55) | Not roomed; the encounter has no vitals, notes or diagnoses | Encounter → `entered-in-error` with Provenance (§5.2); the eligibility check is kept; `appointment.status-changed`, `encounter.entered-in-error` |
| `booked` → `arrived` | `POST /appointments/{appointmentId}/status` `{ "status": "arrived" }` | FD (`appointments:status`) | Same day | `appointment.status-changed` |
| `booked`/`arrived` → `checked-in` | `POST /appointments/{appointmentId}/check-in` | FD, MA, ADM (`appointments:check-in`; MA by D139) | Same day; insurance or self-pay recorded | Encounter created by the encounter service (VD-G4); real-time eligibility check (VD-G3); copay prompt; `appointment.checked-in` |
| `checked-in` → `fulfilled` | `POST /appointments/{appointmentId}/check-out` (D98) | FD, ADM (`appointments:check-out`) | Checked in or later; no open follow-up request (D98). An unpaid copay or an unsigned note never blocks it; a restricted chart needs no break-glass (D107) | `appointment.checked-out`. The encounter may stay open until notes are signed |
| `booked`/`arrived` → `cancelled` | `POST /appointments/{appointmentId}/cancel` `{ reasonCode, reasonText? }` | FD, ADM (`appointments:cancel`) | Reason required | Slot freed; reminders cancelled; `appointment.cancelled` |
| `checked-in` → `cancelled` | Same, `reasonCode: left-without-being-seen` | FD, ADM | Encounter not `in-progress` | Encounter → `cancelled`; `appointment.cancelled` |
| `booked` → `noshow` | `POST /appointments/{appointmentId}/status` `{ "status": "noshow" }` | FD | Start time passed | `appointment.status-changed` |

**Visit status** (FRS FR-SCH-02: arrived, checked in, roomed, with provider, checked out) is shown on the status board and derived from appointment + encounter states. `POST /appointments/{appointmentId}/status` accepts `arrived`, `roomed`, `with-provider`, `noshow` (check-out is its own action, D98); `roomed` and `with-provider` change the **encounter** (§5.2). **PROPOSED**: one command endpoint for the front-desk and rooming screens, with each state stored where it belongs.

### 5.2 Encounter (clinical `Encounter`; FHIR R4 Encounter.status) — owner Vimal

```mermaid
stateDiagram-v2
  [*] --> arrived: check-in
  [*] --> in_progress: unscheduled encounter
  arrived --> triaged: roomed
  arrived --> in_progress: with provider / first note
  triaged --> in_progress: with provider / first note
  in_progress --> finished: close
  arrived --> cancelled: left without being seen
  triaged --> cancelled: left without being seen
  arrived --> entered_in_error
  triaged --> entered_in_error
  in_progress --> entered_in_error
  finished --> entered_in_error
```

| From → To | Endpoint | Who | Guards | Side effects |
|---|---|---|---|---|
| — → `arrived` | Check-in (§5.1) | System (encounter service, triggered by FD) | Appointment checked in | Encounter row written in the check-in transaction (§3.1) |
| — → `in-progress` | `POST /encounters` `{ patientId, class, type, reason }` | MD, APP (`encounters:create`) | Type is unscheduled (telephone, documentation-only) (VD-G4) | `encounter.opened` |
| `arrived` → `triaged` | `POST /appointments/{appointmentId}/status` `{ "status": "roomed" }` | MA, RN | — | `encounter.status-changed` |
| `arrived` → `entered-in-error` | Undo check-in (§5.1, D55) | System (triggered by FD, ADM) | No vitals, notes or diagnoses | Provenance with the reason; `encounter.entered-in-error` |
| `arrived`/`triaged` → `in-progress` | `POST /encounters/{encounterId}/start-consultation`, or `…/status` `{ "status": "with-provider" }` | **MD, APP only** (Vimal, 2026-12-15, #635 W17; was also RN) | — | `encounter.status-changed` |
| `arrived`/`triaged` → `in-progress` | Automatically on the first `POST /encounters/{encounterId}/notes` | MD, APP, RN (nursing notes) | The visit step stays as it was: a nursing note never means "with provider" | `encounter.status-changed` |
| `in-progress` → `finished` | `POST /encounters/{encounterId}/close` | MD, APP (`encounters:close`) | At least one note signed; no open drafts; at least one diagnosis for billable encounter types (**pending clinical advisors**, DECISIONS "Still open") | `encounter.closed` → Anand's billing builds the superbill (VG Step 5) |
| `arrived`/`triaged` → `cancelled` | Appointment cancel with `left-without-being-seen` | FD, ADM | Not `in-progress` | Same transaction as the cancellation |
| any → `entered-in-error` | `POST /encounters/{encounterId}/entered-in-error` `{ reason }` (new, VD-G6) | MD, APP, ADM (`encounters:entered-in-error`) | All notes entered-in-error first; superbill not yet claimed (**pending schema lock**); ADM only for an encounter with no signed note (T14) | `encounter.entered-in-error`; billing notified |

No reopening of `finished` encounters in the MVP: late information goes in addenda (FRS FR-ENC-01). **PROPOSED.**

Co-signature still pending does **not** block closing; billing holds the claim until co-signature is complete (agreed by Anand, A29, D28; the RCM analyst reviews the billing details).

### 5.3 Note (clinical `Composition`; FHIR Composition.status) — owner Vimal

The note's `status` uses Composition.status codes: `preliminary` (draft), `final` (signed), `amended` (signed with addenda), `entered-in-error`. A separate `cosignStatus`: `not-required`, `pending`, `returned`, `cosigned` (batch 2: `returned` means the co-signer sent it back with a comment; the note stays signed, and the author's addendum makes it `pending` again).

```mermaid
stateDiagram-v2
  [*] --> preliminary: create (template or AI draft)
  preliminary --> preliminary: autosave
  preliminary --> final: sign
  final --> amended: addendum
  amended --> amended: addendum
  preliminary --> entered_in_error: discard draft
  final --> entered_in_error
  amended --> entered_in_error
```

| From → To | Endpoint | Who | Guards | Side effects |
|---|---|---|---|---|
| — → `preliminary` | `POST /encounters/{encounterId}/notes` `{ templateId }` | MD, APP, RN (`notes:create`) | Encounter not `finished`/`entered-in-error` | Encounter → `in-progress` if earlier |
| — → `preliminary` (AI) | `POST /ai/note-drafts` → operation; the AI gateway saves the draft **through the notes service** (VD-G11) | MD, APP (`note-drafts:create`) | AI feature on; recording consent present | Note `origin: ai-draft`, author = requesting clinician; each AI section linked to an `ai_suggestion` |
| `preliminary` → `preliminary` | `PATCH /notes/{noteId}` with `If-Match` | Author only | Version matches | New draft version: every committed autosave is a version in `_history` (the schema writes one per transaction); screens autosave at most every 30 seconds (batch 2 plan Q11) |
| `preliminary` → `final` | `POST /notes/{noteId}/sign` with `If-Match` | Author with `notes:sign` (MD, APP; RN for nursing notes) | Required template sections have text (batch 2 default; DECISIONS Q22 with the clinical advisors); **every AI suggestion in the note has an accept, edit or reject decision** (FRS §3.4, §8) | Row locked; Provenance written in the same transaction (§3.2); version kept in `_history`; `cosignStatus = pending` if a co-signature rule matches; `note.signed`; inbox item for the co-signer |
| `final`/`amended` (co-sign) | `POST /notes/{noteId}/cosign` `{ decision: "cosign" }` with `If-Match` | Supervising MD (`notes:cosign`) | `cosignStatus = pending`; co-signer ≠ author; co-signer allowed by the rule | `cosignStatus = cosigned`; Provenance with the co-signer, same transaction; `note.cosigned` |
| `final`/`amended`, `pending` → `returned` | `POST /notes/{noteId}/cosign` `{ decision: "return", comment }` with `If-Match` | Supervising MD (`notes:cosign`) | `cosignStatus = pending` | Note stays signed and frozen; comment stored; `note.cosign-returned` → inbox task for the author |
| `final`/`amended` → `amended` | `POST /notes/{noteId}/addenda` `{ text }` | MD, APP, RN (`note-addenda:create`) | — | Addendum stored as a Composition that `appends` to the note, signed at once, with its Provenance, in one transaction; `cosignStatus` `returned` → `pending`; `note.amended` |
| `preliminary` → `entered-in-error` | `POST /notes/{noteId}/entered-in-error` `{ reason }` (new, VD-G6) | Author (`notes:entered-in-error`) | — | Draft kept for audit, hidden from the chart |
| `final`/`amended` → `entered-in-error` | Same | Author, MD, APP | Reason required | Status `entered-in-error`, with Provenance; `note.entered-in-error`; billing notified if the encounter is closed |
| `final` → any edit | `PATCH /notes/{noteId}` | — | — | Always `409 record-locked` |

### 5.4 Prescription (clinical `MedicationRequest`; FHIR MedicationRequest.status) — owner Thulasi, agreed (issue #3, T31–T35)

`status` (FHIR): `draft`, `active`, `cancelled`, `stopped`, `completed`, `entered-in-error`. `transmissionStatus` (ours): `not-sent`, `queued`, `sent`, `accepted`, `rejected`, `error`, `cancel-requested` (T35: the screen shows a cancel waiting for the pharmacy).

| From → To | Endpoint | Who | Guards | Side effects |
|---|---|---|---|---|
| — → `draft` | `POST /prescriptions` | MD, APP, RN, MA per clinic protocol (`prescriptions:create`; ‡ pending clinical advisors) | — | — |
| read | `GET /prescriptions/{prescriptionId}` (T31) | `prescriptions:read` | — | — |
| `draft` → `draft` | `PATCH /prescriptions/{prescriptionId}` with `If-Match` (T31) | Author (`prescriptions:update`) | **Drafts only**; a signed prescription → `409 record-locked` | New draft version |
| `draft` (safety check) | `POST /prescriptions/{prescriptionId}/safety-check` | System on request | — | Alerts created as DetectedIssue (rule-based, TA §5.4) |
| Alert overridden | `POST /alerts/{alertId}/override` `{ reason }` | MD, APP (`alerts:override`) | Reason required for high severity (FRS §3.4) | Audited |
| `draft` → `active` | `POST /prescriptions/{prescriptionId}/sign-and-send` with `If-Match` + `Idempotency-Key` | MD, APP (`prescriptions:sign-and-send`) | Safety check run on this version; high-severity alerts overridden; controlled substances blocked until EPCS (P1, TA ADR-17) | Row locked; Provenance in the same transaction; eRx NewRx queued through the outbox (partner, D25); `transmissionStatus: queued`; `prescription.signed` |
| transmission updates | none (integration engine and `/hooks/erx`) | System | — | `queued` → `sent` → `accepted` / `rejected` / `error`; failures go to the prescriber's inbox; `prescription.transmission-updated` |
| `active` → `cancelled` | `POST /prescriptions/{prescriptionId}/cancel` `{ reason }` with `Idempotency-Key` | MD, APP | — | CancelRx sent; `transmissionStatus: cancel-requested`; becomes `cancelled` when the pharmacy confirms; on denial stays `active`, inbox item |
| `active` → `stopped` + new `active` | `POST /prescriptions/{prescriptionId}/change` with `If-Match` + `Idempotency-Key` | MD, APP | — | The prescriber's change is a **CancelRx plus a NewRx**, the new prescription linked to the old by `replaces` (T35) |
| Pharmacy-initiated change | none (`/hooks/erx`, NCPDP RxChangeRequest) | System | — | Arrives as a refill request with `type: change`; answered with `POST /refill-requests/{refillRequestId}/respond`, like renewals. Depends on the e-prescribing vendor (T35) |
| `active` → `stopped` | `POST /medications/{medicationId}/discontinue` `{ reason }` | MD, APP | — | — |
| `draft` → `entered-in-error` | `POST /prescriptions/{prescriptionId}/entered-in-error` `{ reason }` (T34) | Author (`prescriptions:entered-in-error`) | **Drafts only**; anything already sent uses cancel → otherwise `409 invalid-state-transition` | Kept for audit |

### 5.5 Order (clinical `ServiceRequest`; FHIR ServiceRequest.status) — owner Thulasi, agreed (issue #3, T32–T34)

`status` (FHIR): `draft`, `active`, `completed`, `revoked`, `entered-in-error`. `fulfillmentStatus` (ours, FRS FR-ORD-01): `signed`, `transmitted`, `acknowledged`, `specimen-collected`, `partial-result`, `final-result`, `cancelled`.

| From → To | Endpoint | Who | Guards | Side effects |
|---|---|---|---|---|
| — → `draft` | `POST /orders` | MD, APP, RN (`orders:create`; ‡ pending clinical advisors) | — | — |
| read | `GET /orders/{orderId}` (T32) | `orders:read` | — | — |
| `draft` (necessity check) | `POST /orders/{orderId}/medical-necessity-check` | System on request | — | Sets `abnRequired` (FRS FR-ORD-01) |
| `draft` → `active` (`signed`) | `POST /orders/{orderId}/sign-and-send` with `Idempotency-Key` | MD, APP (`orders:sign-and-send`) | AOE answers complete; at least one ICD-10-CM diagnosis linked; ABN signed or refusal recorded when required | Row locked; Provenance in the same transaction; HL7 order queued through the outbox (partner, D25) |
| requisition, labels | `GET /orders/{orderId}/requisition`, `GET /orders/{orderId}/labels` (T33) | `orders:read` | — | Generated on demand through the file service; returns a download link; audited as `export` |
| `signed` → `transmitted` → `acknowledged` → `specimen-collected` → `partial-result` → `final-result` | none (integration engine) | System | — | Status events stored (order status history, **Ad**); `order.status-changed`; on `final-result`, FHIR `completed` |
| `draft`/`active` → `revoked` (`cancelled`) | `POST /orders/{orderId}/cancel` `{ reason }` | MD, APP (`orders:cancel`) | **Only before `specimen-collected`**; after that → `409 invalid-state-transition` (T34) | Cancel message to the lab if transmitted |
| `draft` → `entered-in-error` | `POST /orders/{orderId}/entered-in-error` `{ reason }` | Author (`orders:entered-in-error`, T13) | **Drafts only**, mirroring prescriptions (confirmed by Thulasi, issue #3); a signed order uses cancel, before `specimen-collected`; otherwise `409 invalid-state-transition` | Kept for audit |

### 5.6 Result (clinical `DiagnosticReport` + `Observation`; FHIR DiagnosticReport.status) — owner Thulasi, agreed (issue #3, T34–T35)

Two independent dimensions:

- **Report status (FHIR, set only by the lab via the integration engine):** `registered` → `partial` → `preliminary` → `final` → `corrected` / `amended`; or `cancelled`, `entered-in-error`.
- **Review status (ours):** `unreviewed` → `acknowledged`.

| Transition | Endpoint | Who | Guards | Side effects |
|---|---|---|---|---|
| Message received, matched | none | System | Placer/filler number and patient identifiers match (TA §10.4) | DiagnosticReport + Observations filed in one transaction by the integration worker (D23); review `unreviewed`; `result.received` within 60 s (FRS FR-ORD-02) |
| Message received, not matched | none | System | — | Unmatched queue item `unmatched`; never filed automatically (FRS FR-ORD-02) |
| `unmatched` → `matched` | `POST /unmatched-results/{unmatchedResultId}/match` `{ patientId, orderId? }` | RN, MD (`unmatched-results:match`) | `orderId` is **optional**, for outside results that have no order of ours (T35) | Filed as above |
| `unmatched` → `rejected` | `POST /unmatched-results/{unmatchedResultId}/reject` `{ reason }` (T34) | RN, MD (`unmatched-results:reject`) | Reason required | Rejected items are kept and can be reviewed, never deleted |
| `unreviewed` → `acknowledged` | `POST /results/{resultId}/acknowledge` | Ordering clinician or covering MD, APP (`results:acknowledge`) | — | Critical-result escalation stops; `result.acknowledged` |
| Corrected or amended report | none | System | — | New report version; review resets to `unreviewed`; clinician re-notified (TA §10.4) |
| In-office result | `POST /encounters/{encounterId}/in-office-results` | MA, RN, MD, APP | — | `final` at once; `unreviewed` unless entered by a clinician |

### 5.7 Claim (admin) — owner Anand

```mermaid
stateDiagram-v2
  [*] --> draft: build from superbill
  draft --> scrubbed: scrub (passes)
  draft --> scrub_failed: scrub (fails)
  scrub_failed --> draft: fix
  scrubbed --> submitted: submit
  submitted --> clearinghouse_rejected: 999 / 277CA reject
  clearinghouse_rejected --> draft: fix
  submitted --> accepted: 277CA accepted
  accepted --> paid: 835
  accepted --> partially_paid: 835
  accepted --> denied: 835
  paid --> closed
  partially_paid --> closed
  denied --> closed
  accepted --> replaced: correct
  paid --> replaced: correct
  partially_paid --> replaced: correct
  denied --> replaced: correct
  accepted --> voided: void
  paid --> voided: void
```

| From → To | Endpoint | Who | Guards | Side effects |
|---|---|---|---|---|
| — → `draft` | `POST /claims` `{ superbillId }` | BIL (`claims:create`) | Encounter `finished`; superbill reviewed; co-signature complete if required | — |
| `draft` → `scrubbed` / `scrub-failed` | `POST /claims/{claimId}/scrub` | BIL | — | Edit results stored |
| `scrubbed` → `submitted` | `POST /claims/{claimId}/submit` with `Idempotency-Key` | BIL (`claims:submit`) | — | 837P queued to the clearinghouse (FRS FR-RCM-02) |
| `submitted` → `clearinghouse-rejected` / `accepted` | none (999, 277CA via `/hooks/clearinghouse`) | System | — | `claim_status_event`; `claim.status-changed` |
| status checks | `POST /claims/{claimId}/status-check` with `Idempotency-Key` | BIL | — | 276 sent; 277 updates status |
| `accepted` → `paid` / `partially-paid` / `denied` | none (835 posting, `POST /remittances/{remittanceId}/post`) | BIL / system | — | Payments posted |
| → `replaced` | `POST /claims/{claimId}/correct` | BIL | — | New claim with frequency code 7 linked to the old |
| → `voided` | `POST /claims/{claimId}/void` | BIL | — | Void claim with frequency code 8 |
| `paid`/`partially-paid`/`denied` → `closed` | none, or by biller when the balance is settled (**pending schema lock**) | BIL / system | — | — |

### 5.8 Eligibility check (admin) — owner Vimal

| From → To | Trigger | Who | Side effects |
|---|---|---|---|
| — → `pending` | Booking, nightly pre-visit batch for next-day appointments, check-in (VD-G3), or `POST /eligibility-checks` (manual) | System; FD, BIL (`eligibility-checks:create`) | 270 queued via `integration.enqueue("clearinghouse", "270", …)` (VG Step 4); `202` + operation for manual checks |
| `pending` → `complete` | 271 through Thulasi's webhook receiver | System | Coverage status (`active`, `inactive`, `unknown`), copay, deductible stored; `eligibility.completed` |
| `pending` → `error` | Partner error or timeout | System | Front desk sees "unable to verify"; can retry manually |
| — → `error` (`errorCode: not-sent`) | An automatic check (booking, pre-visit batch, check-in) when the practice has no clearinghouse connection | System | The check is recorded in the same transaction with a fixed message and nothing is sent; the front desk can run it by hand later |

### 5.9 Inbox item (admin `work_item`) — owner Anand; contract batch 3 (D77)

Statuses are the schema's: `open`, `in-progress`, `on-hold`, `completed`, `cancelled`. Who has the item is `assignee` (one user or one role), not the status: "new" is `open` in a role's queue, "assigned" is `open` with one user, and a reassignment is an `assigned` event in the thread (`work_item_event`).

| From → To | Trigger | Who | Side effects |
|---|---|---|---|
| — → `open` | `POST /messages` (`message`, `task`), or the inbox service on an event (BATCH3_PLAN §3) | Sender (`messages:create`); system | `created` event; `inbox.item-assigned` to the user, or to the role's users at the facility |
| assignee change | `PATCH /inbox/{inboxItemId}` `{ assignee }` with `If-Match` | The assignee; a user holding the role (taking from the queue); ADM at their facilities (D77) | `assigned` event; `inbox.item-assigned`. A colleague who took it first makes `If-Match` fail (`412`) |
| `open` ↔ `in-progress` ↔ `on-hold` | `PATCH` `{ status }` with `If-Match` | The assignee | `status-change` event |
| any open status → `completed` | `POST …/complete`; or the action the kind waits for (co-sign, addendum, sign, file, acknowledge, respond, match), done by the system | The assignee; system | `status-change` event, `completedAt`, `completedBy` (absent for the system); `inbox.item-completed`. Kinds that wait for an action refuse `complete` (`422`, D77) |
| any open status → `cancelled` | `POST …/cancel` `{ reason }` | The creator of a message or task | The reason in the thread; `inbox.item-completed` |
| reply | `POST …/replies` `{ text, assignBack }` | Anyone who can see the item | `comment` event. For a message or task replied to by its assignee (or a holder of its role) or its sender, by default the item goes to the other party (`assigned` event, `inbox.item-assigned`); checked inside the transaction. Other replies never move the item |
| escalation | System job: past `dueAt`, past the co-sign rule's days, or a critical result not acknowledged in time (D78) | System | `escalationLevel + 1`, `escalated` event, priority raised one step; normal items notify the assignee, then the facility's ADM role; critical results go to the covering clinician, then the practice lead (D78) |

Nothing is deleted (D14). Notifications outside the app never carry patient data, titles or bodies (D81).

## 6. Open items in this document

Storage questions are settled by ADR-0011. What remains:

| Item | Owner | Blocks | Status |
|---|---|---|---|
| Exact table and column names for every resource above | Anand, Sam | Each contract batch | schema locked; changes by migration (D72); each batch checks its names against the locked schema |
| US Core version to target | Anand, with management (ONC) | Before certification work (schema locked; changes by migration) | DECISIONS.md "Still open" |
| ~~Medication list: MedicationStatement (P0 scope) vs MedicationRequest (T36)~~ | — | — | **Decided (D28):** MedicationRequest (§2.2) |
| Claim close rule; co-signature hold before claiming | Anand | Pilot | As in §5.7; the claim tables are in the locked schema (D72) |
| Close-encounter guards (is a diagnosis required?) | Clinical advisors (raised by Vimal) | Pilot | DECISIONS.md "Still open" |
| `enqueue()` signature change (§3.3) | Thulasi; all four review | Pilot (first partner integration) | Separate core PR |

**Resolved by ADR-0011** (kept for history):

- ~~mirroring of Patient, Practitioner, PractitionerRole, Organization, Location and Coverage~~;
- ~~an encounter row in ours next to a HAPI Encounter~~;
- ~~encounter diagnoses drafted in ours and written to HAPI on signing~~;
- ~~the legal-record hash between two copies~~;
- ~~clinical writes failing while HAPI is down~~;
- ~~tenant isolation through HAPI partitions and the shared-resource question (T30, A33)~~;
- ~~client-assigned HAPI IDs and our identifier system on HAPI resources~~;
- ~~emergency contacts as Patient.contact vs RelatedPerson~~ (RelatedPerson, per the approved P0 scope);
- ~~merge representation in HAPI~~ (Patient.link in our database).
