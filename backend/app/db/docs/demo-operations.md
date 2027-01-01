# Demo operations guide (the demo server's data)

For whoever runs a deploy, a reset or a rehearsal on the demo server. The server itself (host setup, settings, TLS, the health check, admin access) is Thulasi's deploy kit: [infra/deploy/README.md](../../../../infra/deploy/README.md). This guide covers the data: what each command does to it, when to run it, and how to check it is ready. Synthetic data only: every person here is fictional. No credentials, hostnames or secrets belong in this file.

## How a deploy works: `up` and `reset`

| | `deploy.sh up` | `deploy.sh reset` |
|---|---|---|
| **When** | A new commit is deployed | Before every rehearsal and before the demo, after the clinic's day has started (below) |
| **Schema** | Migrates to head (today `0022`) | Drops the application database, creates it empty and migrates to head |
| **Demo data** | `python -m app.db.seed demo`: **additive**. Adds what is missing and moves the demo providers' clinic-hours rules; never changes other existing rows | `python -m app.db.seed reset`: everything from empty, booked on the demo day, then the reset's own check (it fails loudly if anything below is missing) |
| **Codes** | Not loaded | Loads the pinned ICD-10-CM and RxNorm releases (`python -m app.db.terminology all`) |
| **Demo accounts** | Put back with their fixed IDs | Put back, enabled, with their authenticators |
| **Sessions** | Kept | Everyone is signed out (sessions live in the database) |

**What `up` doesn't update.** Rows from an earlier seed stay as they were: the clinic's time zone and address, today's visits, the history patients' charts. Over a database seeded before the San Jose move, `up` adds the new rows without error (the history and results seeds find past visits by their fixed booking IDs), but the clinic stays where it was. **Only a reset moves the demo to the current seed.** A migration such as `0022` needs no reset of its own; it arrives with `up`.

**What survives a reset:** Keycloak's own database and the demo accounts, OpenBao's keys, the service roles and their passwords, the stored files (earlier runs' files stay in the object store, unreferenced) and the downloaded code releases. Everything in the application database is rebuilt: patients, visits, notes, prescriptions and overrides, payments, holds, AI settings.

## The reset rule: after the clinic's day starts

The demo clinic is in San Jose (`America/Los_Angeles`). Its day starts at midnight there, which is 08:00 UTC, **13:30 IST, in winter** (Pacific Standard Time, November to March), and 07:00 UTC, **about 12:30 IST, in summer** (Pacific Daylight Time). A reset before that books "today" on the previous San Jose day. So the reset runs after 13:30 IST in November, including on the demo day. **Before a call or a rehearsal, reset about 15 minutes ahead:** today's visits start just after the reset (below), so Lorraine Harrington's visit is not stale when the call starts.

## The demo day: `SHRI_DEMO_DAY`

- **Default (empty):** the demo patients are booked on the day the seed runs, in the clinic's time zone.
- **Set (`YYYY-MM-DD`):** booked on that day instead, to rehearse a particular day. Leave it empty afterwards. `deploy.sh` passes it to the seed only when set. Anything that isn't a date stops the seed with `SHRI_DEMO_DAY must be a date as YYYY-MM-DD (for example 2026-11-20), not '…'`.
- **What is booked on the demo day, all with demo.doctor, back to back (each as long as its visit type; Vimal's list on #85, 29 Dec, `demo.TODAYS_VISITS`):** **Lorraine Harrington first, checked in and roomed**, then Gerald Whitaker, Leonard Haskins, Robert Miller (checked in and roomed), Patricia Davis, Linda Thompson, Maria Gonzalez and James Wilson (annual, 40 minutes); three hours in all. Hannah Price, David Nguyen, Emily Carter, Daniel Brooks and Sofia Ramirez keep their charts but have no visit today.
  - **Default:** the first visit starts at the next 5-minute mark at least 10 minutes after the reset, in San Jose time, and never before the clinic opens at 07:30 (a reset at 00:10 or 06:12 puts Lorraine at 07:30; one at 10:00 puts her at 10:10). If the run would end after 23:55, it moves earlier on the same San Jose day, because check-in is same-day only. Nothing is at a fixed clock time, and Lorraine's is always the first visit on My Day.
  - **With `SHRI_DEMO_DAY` set:** at fixed times from 09:00 on that day (Lorraine 09:00, the last visit 11:20).
  - A re-run (`up`) never moves a visit already booked.
- **Open 24 hours:** the demo providers have free times from 00:00 to 23:59 on all seven days, in each facility's time zone (the last free time is 23:20), so a reset, a rehearsal or a call at any hour can book today. The dry run passes at any time of day (one of the two facilities, three hours apart, always has time left today).

## AI on the demo server (D118)

- **Every reset turns both AI features on** (`ambient-documentation`, `chart-summary`) for the demo clinic, through the seed.
- **A missing setting counts as on** on a demo server: the deploy kit gives the API `SHRI_AI_ON_BY_DEFAULT` from `SHRI_DEMO`, and the API ignores it in production.
- **A deliberate switch-off persists** (the AI settings screen, demo.admin) until it is switched back on or the next reset. `up` restores a missing setting as on and never touches an existing one.
- **Non-demo servers default off** until the ADR-08 decision. The Claude API takes fictional data only (D12).

## The readiness gate

Right after a reset, before any dry run or rehearsal (a dry run's new patient makes the patient-count line fail). On the server, as the master user, read-only, inside the API container. Follow the deploy kit for loading the settings file and exporting `SERVER_CHECK_DATABASE_URL`; the URL is never printed. Then:

```bash
python -m app.db.tools.server_check --patients 539 --demo
```

Expected: every line `PASS`, ending `21 of 21 passed`. A `FAIL` line ends with what to do. Who fixes it:

| Line | Expected | A FAIL means | Who |
|---|---|---|---|
| migrations at head | `0022` | The image isn't the merged main | Vimal (redeploy) |
| pgvector is RDS's (D31) | `0.8.2` | The database image changed | Thulasi |
| row security on and forced on every clinic table | `0` | A table without forced RLS | Anand |
| collation C.UTF-8 (D33) | `C.UTF-8` | The database was created wrongly | Thulasi (image), Anand |
| no service role bypasses row security | `0` | A role was altered | Thulasi |
| demo patients loaded | `539` (the 12 shown patients, the 500, demo data pack 2's 7, the 3 stroke patients, the 9 brain-bleed patients, the 4 ischemic stroke and breast cancer patients and the first 4 lung cancer patients) | The seed didn't run, or a dry run added a patient | Reset |
| both AI features on in the demo clinic | `2` | Someone switched one off | Switch it on as demo.admin, or reset |
| the demo clinic's time zone | `America/Los_Angeles` | `up` ran without a reset | Reset |
| the demo clinic's main office's time zone | `America/Los_Angeles` | The same | Reset |
| no demo-clinic facility outside Pacific or Eastern time | `0` | The same | Reset |
| visits today with demo.doctor | at least `6` | Today is a Saturday, Sunday, 25 Dec or 1 Jan in San Jose (the demo visits are booked for the reset day and the next 13 working days, never on those), the last reset was more than 13 working days ago, or `up` only | On a working day, reset |
| Lorraine Harrington's visit is the first of today's seeded visits | Lorraine's patient ID | The same, or a seed older than this guide | On a working day, reset |
| the 11 shown patients | `11` | Seed data missing | Reset; if it stays, Anand |
| portal accounts active on their charts | `4` | The same | Reset; if it stays, Anand |
| David Nguyen's chart restricted | `True` | The same | Reset; if it stays, Anand |
| the MRN counter is ahead of every MRN | `True` | The counter is behind | Stop registering; Anand |
| ICD-10-CM codes loaded | at least `90000` | The code load didn't run | Reset loads them; if not, Anand |
| RxNorm codes loaded | at least `30000` | The same | The same |
| history patients short of their lab reports | `0` | Seed data missing | Reset; if it stays, Anand |
| history patients short of their imaging reports | `0` | The same | The same |
| history patients short of their vital signs | `0` | The same | The same |
| the alert scenarios (James aspirin; Robert amoxicillin and metformin) | `3` | The same | The same |
| Robert Miller has 9 HbA1c values | `9` | A seed older than his 2023–2025 story (1 Dec) or than his new HbA1c a week before the demo day (#747), or `up` only | Reset |
| Robert Miller has 4 open care gaps as of the demo day | `4` (on 15 Dec 2026, the demo day: eye exam, urine ACR, foot exam, influenza vaccine); `SKIP … n/a: care_gaps not installed (#484)` until #484 is merged | The same | Reset; if it stays, Anand |
| the history-search patients' lab reports (demo data pack 2) | `46` | A seed older than demo data pack 2, or `up` only | Reset |
| Robert Miller's metformin is a signed order, sent and filled | `1` | A seed older than demo data pack 2, or `up` only | Reset |
| demo.doctor's open unsigned notes and results to review | `1 and 1` | A rehearsal signed Sandra Coleman's note or acknowledged her HbA1c | Reset |
| demo.doctor's visits in the 30 days before and after the demo day (the reset day) | `4 and 4` | A seed older than demo data pack 2, or `up` only | Reset |

## The shown patients

| Patient | What's there |
|---|---|
| **Hannah Price** | The demo visit's new patient (no visit today since 29 Dec); demo.patient's portal account |
| **Robert Miller** | The clinician AI workspace's patient: three years of diabetes, hypertension and high cholesterol care (eight visits from November 2023); amoxicillin allergy; metformin, lisinopril, atorvastatin; 26 lab reports, 9 HbA1c values (2 point-of-care; the newest a week before the demo day, waiting for review); a foot exam (2023), an eye exam (2024), a colonoscopy (2019), influenza (Oct 2025) and PCV20 (2024) vaccines; 4 open care gaps on 15 Dec 2026 (the demo day) |
| **Linda Thompson** | Chronic low back pain; 5 lab reports, a lumbar spine MRI; a portal account |
| **James Wilson** | Asthma; aspirin allergy; 6 lab reports, a chest X-ray; a portal account |
| **Patricia Davis** | Breast cancer on anastrozole; 8 lab reports, a mammogram and a bone density scan |
| **David Nguyen** | Migraine; **restricted chart** (break-glass to open, D37); 3 lab reports, a brain MRI |
| **Maria Gonzalez** | COPD and knee osteoarthritis; 2 lab reports, a chest X-ray and knee X-rays; a portal account |
| Emily Carter, Daniel Brooks, Sofia Ramirez, Michael Chen, Aisha Johnson | Registration and insurance only, no clinical history, by design. No visit today since 29 Dec |

## Demo data pack 2: the history-search patients (`seed/cohort.py`)

Seven more named, fictional patients of the demo doctor at the main office, for the patient search by history (D125), and the demo doctor's recent and upcoming work. Self-reviewed from public sources (CDC, NIH/NIDDK, USPSTF, FDA labels; D127); not a clinician review. They are not shown patients (no emergency contact). **Dates in the last and next month count from the demo day, the reset day (or `SHRI_DEMO_DAY`), so the story is the same on every run (15, 17 and 19 Dec)** (Vimal on #85, 7368264912); nothing lands on that day. Below, D is the reset day.

| Patient | What's there | Searches it shows |
|---|---|---|
| **Harold Foster**, 70 | Type 2 diabetes (E11.65), metformin; HbA1c 9.6% in Oct 2025, down to 7.4% on D−21 | Type 2 diabetes with an HbA1c over 9 in 2025; on metformin |
| **Yolanda Ortiz**, 55 | Type 2 diabetes; metformin stopped in 2024 (diarrhea), glipizide; HbA1c 10.2% then 9.3% in 2025 | HbA1c over 9 in 2025; not "on metformin, active only" |
| **Walter Hughes**, 76 | Type 2 diabetes with chronic kidney disease (E11.22, I12.9, N18.9 since Jun 2026; E11.9 and I10 before, resolved); eGFR 49, 44, 42, 38 (D−14); metformin reduced to 500 mg twice daily after a documented review | eGFR under 45; diabetes and metformin and eGFR under 45 |
| **Diane Wallace**, 64 | Type 2 diabetes since Feb 2025 (HbA1c 9.4%, confirmed 9.2%), metformin; latest 2025 HbA1c 8.1%; eGFR 56 | Over 9 in 2025 only when every result counts; eGFR under 60, not under 45 |
| **Raymond Russell**, 58 | No diabetes (HbA1c 5.5%); seen for chest pain with exertion on D−28 | Visit reason "chest pain" |
| **Sandra Coleman**, 47 | Prediabetes (R73.03, not under E11); her D−5 note **unsigned** and her HbA1c 5.8% **to acknowledge** | Left out of every diabetes search |
| **Tyler Simmons**, 34 | Type 1 diabetes (E10.65), insulin; HbA1c 9.2% in Aug 2025 | HbA1c over 9 in 2025, but not "type 2 diabetes and HbA1c over 9" |

- **Robert Miller's metformin** (Vimal's yes, #85 7368264912) is a prescription written at his 15 Sep 2026 visit (90 days, no refills, Larkwood Pharmacy, the seeded pharmacy; NewRx accepted; first filled 87 days before the demo day), not a reported entry: still one metformin on his list, so the duplicate warning and the alert-scenarios line are unchanged, and a renewal is due on the demo day.
- **Bookings:** past visits with demo.doctor on D−28, D−21, D−14 and D−5; revisits booked on D+7 (Raymond Russell), D+14 (Yolanda Ortiz), D+22 (Diane Wallace) and D+28 (Robert Miller, "Diabetes follow-up"). Nothing on the demo day, so today's visits and Lorraine Harrington's first place are unchanged.
- **Results to review:** every seeded report is acknowledged ("reviewed") by demo.doctor one business day after it was issued, except Sandra Coleman's HbA1c.

**Seeded results:** 69 studies for the six history patients, each ordered at a past visit and reported a few hours after collection; Robert Miller's two point-of-care HbA1c tests ten minutes after, by the practice, and the draws his notes quote on the morning of the visit, reported before the note is signed. Lab results carry UCUM units, reference ranges and `H`/`L` flags. Imaging reports are text only: the impression plus the technique and findings, with no images. The screens show each code's short clinical name ("Lipid panel", "LDL cholesterol (calculated)"); the coding keeps the LOINC code and its long name.

## The three alert scenarios (prescribing, as demo.doctor)

The alerts are fixed rules matching an exact RxNorm ingredient (D99, never AI). A reset rebuilds everything, so every alert fires again.

| Patient | Type | Pick | Alert |
|---|---|---|---|
| James Wilson | `aspirin 81` | aspirin 81 MG Oral Tablet | Allergy, high: an override with a reason is needed to sign |
| Robert Miller | `amoxicillin 500 capsule` | amoxicillin 500 MG Oral Capsule | Allergy, high |
| Robert Miller | `metformin 1000 tablet` | metFORMIN HCl 1000 MG Oral Tablet | Duplicate medication, warning (metformin 500 is already on his list) |

Type the words exactly: `metformin 1000` alone lists a combination product first (a known ranking limit).

## Demo accounts (names only)

- **Staff:** demo.frontdesk (Gloria Reyes), demo.ma (Kevin Tran), demo.doctor (Dr. Rachel Bennett, MD), demo.admin (Laura Mitchell), demo.rn (Olivia Bradley, RN) and demo.app (Maya Sullivan, NP; her own practitioner, so she can create drafts). Thulasi's realm script carries the same names in the same release.
- **Patients:** demo.patient (Hannah Price), plus the portal accounts of Linda Thompson, James Wilson and Maria Gonzalez for self-booking.

Passwords and second factors are never written down here; the deploy kit's reset script puts the accounts back.

## Known limits

- **No drug-class matching:** penicillin V for Robert raises no alert, because the rules match ingredients, not classes (after the demo, with a drug-interaction source).
- **Drug search ranking:** a one-ingredient search can list a combination first; type the strength and form, as above.
- **Held portal items:** the portal shows held problems once Vimal's #349 uses `admin.portal_held_records()`. `admin.portal_held_items()` stays until then.
- **One copay per visit** is enforced by the billing service (a lock on the visit), not yet by a database constraint.
- **Results** are seeded, not from a lab: the lab interface waits on the vendor choice (Q14).
- **The other locations,** the New York office and the Denver clinic, keep their own time zones. Only the demo story's clinic is in San Jose.
