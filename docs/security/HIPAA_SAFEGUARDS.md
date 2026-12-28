# HIPAA Security Rule safeguards: our controls and gaps

Owner: Thulasi (security). A working map, not a legal opinion: the privacy officer and counsel
confirm it before the pilot (#606, "Security and compliance"). Each row names the Security Rule
standard (45 CFR Part 164 Subpart C), what we have in the repository today, and what is still
missing. "Required" and "addressable" follow the rule's own labels. Decisions are cited as
`Dn` (docs/context/DECISIONS.md); `Qn` is an open question there.

**Status words:** **In place**: built, tested and on `main`. **Partial**: built for the demo or
part of the standard only. **Gap**: not built. **Not ours**: the hosting provider's or the
clinic's, under its own agreement.

The demo and preview servers hold synthetic data only (D12, D112), so nothing below is yet
claimed for real patient data.

## 1. Administrative safeguards (§164.308)

| Standard | Our control | Status | Gap and owner |
|---|---|---|---|
| Security management process: risk analysis (required) | Threat notes in SECURITY_MODEL; the decisions log | **Gap** | A written risk analysis for the pilot clinic's setup: Thulasi with the privacy officer |
| Risk management (required) | Licence and vulnerability checks in CI (D75; `vulnerabilities.yml`: every lockfile, and every image we build); gitleaks on every PR; reviewed `.trivyignore` | **Partial** | A risk register with owners and review dates: Thulasi |
| Sanction policy (required) | — | **Gap** | Clinic and company policy: Sena |
| Information system activity review (required) | `audit.audit_event` on every chart read and write, sign-in and access decision; break-glass grants audited (D53) | **Partial** | A regular review of the audit trail (who looks, how often), alerting on unusual access; tamper-evident chain (backlog 6b): Thulasi |
| Assigned security responsibility (required) | Thulasi owns core security (D3, D5) | **In place** | A named security official for the company: Sena |
| Workforce security and clearance (addressable) | Roles and permissions per user (SECURITY_MODEL §4); ADM disables a user at once (D94, D101) | **Partial** | Joiner, mover and leaver procedure for clinic staff: clinic and Sena |
| Information access management (required for clearinghouses; addressable otherwise) | `require()` on every endpoint; forced row-level security per clinic; restricted charts and sensitivity labels behind break-glass or care team (D37, D141); minimum-necessary views (D47, D64, D65) | **In place** | The clinical advisors approve the permission matrix (Q21) |
| Security awareness and training (addressable) | — | **Gap** | Training for the team and the clinic's users, with phishing and password guidance: Sena |
| Protection from malicious software (addressable) | Uploads quarantined and scanned with ClamAV before use (D105 register) | **In place** | — |
| Log-in monitoring (addressable) | Sign-ins and failures audited; rate limits on sign-in and public forms | **Partial** | Alerts on repeated failures; shared rate-limit store across processes (backlog 6f): Thulasi |
| Password management (addressable) | Keycloak owns passwords (D3); staff and patient realms with password policy; reset through the realm only | **In place** | — |
| Security incident procedures (required) | — | **Gap** | An incident response plan with breach notification steps and timelines: Thulasi with counsel |
| Contingency plan: data backup, disaster recovery, emergency mode (required) | RDS with point-in-time recovery and cross-region snapshot copies, in Terraform (D30, `infra/terraform/rds.tf`) | **Partial** | Restore drills every quarter, a written DR plan, recovery targets (Q25): Thulasi with Anand |
| Testing and revision of the contingency plan (addressable) | — | **Gap** | The first restore drill before the pilot: Thulasi and Anand |
| Applications and data criticality analysis (addressable) | — | **Gap** | Which services must come back first: Thulasi |
| Evaluation (required) | Code review rule (D74), CI on every PR | **Partial** | A yearly technical and non-technical evaluation: Thulasi |
| Business associate contracts (required) | Licence exceptions register lists every outside service | **Gap** | BAAs with hosting (AWS), AI (Anthropic, D12), email and SMS (Q15), fax (Q16), speech (Q37). Brevo signs none, so it is never used with real data: Sena |

## 2. Physical safeguards (§164.310)

| Standard | Our control | Status | Gap and owner |
|---|---|---|---|
| Facility access controls | Production on AWS (D30) | **Not ours** | AWS's data-centre controls, under the BAA: Sena |
| Workstation use and security | Sign-out after 30 minutes idle and 12 hours at most (D129); disabled or signed-out staff lose access at once (D94); the waiting-room display role sees initials only (D47) | **Partial** | The clinic's workstation policy (screen locks, placement): clinic |
| Device and media controls: disposal, re-use, accountability, backup | Data at rest encrypted (RDS with KMS, `kms.tf`; files envelope-encrypted with OpenBao keys, D105; field encryption, `core/crypto.py`); no patient data outside production (D12) | **Partial** | A media disposal record for any laptop that ever holds real data (none should): Thulasi |

## 3. Technical safeguards (§164.312)

| Standard | Our control | Status | Gap and owner |
|---|---|---|---|
| Access control: unique user identification (required) | One Keycloak account per person; the session ties every request to that user (D21) | **In place** | — |
| Emergency access procedure (required) | Break-glass with a reason, 4 hours, audited (D53); never opens PSY, SUD or ETH (D141) | **Partial** | 42 CFR Part 2 medical-emergency access with documentation (#635): Thulasi with Vimal |
| Automatic logoff (addressable) | 30 minutes idle for staff and patients, with a warning; absolute limits (D129) | **In place** | — |
| Encryption and decryption (addressable) | TLS for every connection, HSTS; encryption at rest as in §2; keys in OpenBao, never in code or logs | **In place** | Key rotation schedule and a tested rotation: Thulasi |
| Audit controls (required) | `audit.audit_event`, append-only for every role (D23: insert and read only, never update or delete) | **Partial** | A hash chain and a verify command, so an edited row is detected (backlog 6b): Thulasi |
| Integrity (addressable) | No DELETE on clinical records; entered-in-error with Provenance (D14, D24); signed notes locked with every version kept (D8) | **In place** | — |
| Person or entity authentication (required) | Staff: password and one-time code on every sign-in (`infra/keycloak/README.md`); patients: separate realm with multi-factor (D85); machine clients for `/fhir` through their own tokens (#554, after the demo) | **Partial** | The demo's mobile + date-of-birth portal sign-in (D121) is removed before any real patient (plan on #85): Thulasi with Vimal, Minalini and Anand |
| Transmission security (addressable) | TLS everywhere; no patient data in URLs (D13) or outside notifications (D81); query strings dropped from logs (D22, D105) | **In place** | — |

## 4. Also needed before real patient data

- The pilot gates already recorded: Q33 (the bot check's newer format), Q34 (the download audit
  names the patient), Q36 (browser dictation off), Q37 (a speech-to-text service with a BAA),
  ADR-08 (no real data to the Claude API without a BAA and a new decision).
- Prompt-injection tests for the AI gateway (backlog 6c).
- Monitoring and alerting, and a staging environment (#606, "Scale and reliability").
