"""Request and response shapes for the patients API, from contracts/openapi/modules/patients.yaml.

Field names are the contract's camelCase (aliases); request bodies the contract closes
(`additionalProperties: false`) forbid unknown fields, so a typo is a 422, not a silent drop.
Only the operations built so far are here (PR-1, coverages and consents, and pre-registration,
D96, #89); later PRs add theirs.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from pydantic.alias_generators import to_camel


def _text(max_length: int, *, min_length: int = 0, pattern: str | None = None) -> object:
    return StringConstraints(min_length=min_length, max_length=max_length, pattern=pattern)


PhoneNumber = Annotated[str, _text(16, pattern=r"^\+[1-9]\d{6,14}$")]
State = Annotated[str, _text(2, pattern=r"^[A-Z]{2}$")]
PostalCode = Annotated[str, _text(10, pattern=r"^\d{5}(-\d{4})?$")]
LanguageTag = Annotated[str, _text(35, pattern=r"^[a-zA-Z]{2,3}(-[a-zA-Z0-9]{2,8})*$")]
Gender = Literal["male", "female", "other", "unknown"]
BirthSex = Literal["F", "M", "UNK"]
MaritalStatus = Literal["A", "D", "I", "L", "M", "P", "S", "T", "U", "W"]
ContactUse = Literal["home", "work", "mobile", "temp", "old"]
IdentifierType = Literal["MR", "DL", "PI"]
IdentifierUse = Literal["usual", "official", "temp", "secondary", "old"]


class Closed(BaseModel):
    """A request body the contract closes: unknown fields are refused."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class Out(BaseModel):
    """A response body."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class HumanName(Closed):
    family: Annotated[str, _text(100)]
    given: Annotated[list[Annotated[str, _text(100)]], Field(max_length=5)] = []
    prefix: Annotated[str, _text(20)] | None = None
    suffix: Annotated[str, _text(20)] | None = None


class CodedValue(Closed):
    system: Annotated[str, _text(300)] | None = None
    code: Annotated[str, _text(64)] | None = None
    display: Annotated[str, _text(500)] | None = None
    text: Annotated[str, _text(1000)] | None = None


class RaceEthnicity(Closed):
    omb_categories: Annotated[list[Annotated[str, _text(10)]], Field(max_length=7)] = []
    detailed: Annotated[list[Annotated[str, _text(10)]], Field(max_length=20)] = []
    text: Annotated[str, _text(200)] | None = None


class Phone(Closed):
    number: PhoneNumber
    use: ContactUse | None = None
    text_messages: bool | None = None


class Email(Closed):
    address: Annotated[str, _text(254, pattern=r"^[^@\s]+@[^@\s]+$")]
    use: ContactUse | None = None


class Address(Closed):
    lines: Annotated[list[Annotated[str, _text(100)]], Field(min_length=1, max_length=3)]
    city: Annotated[str, _text(60)]
    state: State
    postal_code: PostalCode
    country: Literal["US"]


class Employer(Closed):
    name: Annotated[str, _text(200)]
    phone: PhoneNumber | None = None
    address: Address | None = None


# ------------------------------------------------------------------------------------ identifiers
class PatientIdentifierCreate(Closed):
    type: Literal["DL", "PI"]  # MR is server-generated only (D41)
    system: Annotated[str, _text(300)] | None = None
    value: Annotated[str, _text(200, min_length=1)]
    assigner: Annotated[str, _text(300)] | None = None
    document_id: UUID | None = None


class PatientIdentifier(Out):
    id: UUID
    type: IdentifierType
    system: str | None = None
    value: str
    assigner: str | None = None
    document_id: UUID | None = None
    use: IdentifierUse | None = None
    created_at: datetime


class PatientIdentifierList(Out):
    items: list[PatientIdentifier]
    next_cursor: str | None = None


# --------------------------------------------------------------------------------------- patients
class PatientCreate(Closed):
    name: HumanName
    preferred_name: Annotated[str, _text(100)] | None = None
    previous_names: Annotated[list[HumanName], Field(max_length=5)] = []
    birth_date: date
    gender: Gender | None = None
    birth_sex: BirthSex | None = None
    gender_identity: CodedValue | None = None
    sexual_orientation: CodedValue | None = None
    race: RaceEthnicity | None = None
    ethnicity: RaceEthnicity | None = None
    preferred_language: LanguageTag | None = None
    marital_status: MaritalStatus | None = None
    occupation: CodedValue | None = None
    industry: CodedValue | None = None
    tribal_affiliation: CodedValue | None = None
    phones: Annotated[list[Phone], Field(max_length=5)] = []
    emails: Annotated[list[Email], Field(max_length=3)] = []
    address: Address | None = None
    employer: Employer | None = None
    general_practitioner_id: UUID | None = None  # a provider from GET /booking/providers
    #: The facility the patient is registered at (D138 (1a)): one of the user's; omitted, the
    #: user's only facility (service.home_facility).
    home_facility_id: UUID | None = None
    identifiers: Annotated[list[PatientIdentifierCreate], Field(max_length=10)] = []
    duplicate_check: Literal["default", "override"] = "default"
    duplicate_override_reason: Annotated[str, _text(500)] | None = None
    #: Consents signed at registration, written in the patient's transaction (D120; #398).
    consents: Annotated[list[ConsentCreate], Field(max_length=10)] = []


class PharmacyAddress(Out):
    line: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None


class PharmacyRef(Out):
    """The patient's preferred pharmacy on the Patient read (D50; contract PharmacyRef)."""
    id: UUID
    name: str
    address: PharmacyAddress | None = None


class Patient(Out):
    id: UUID
    mrn: str
    name: HumanName
    preferred_name: str | None = None
    previous_names: list[HumanName] = []
    birth_date: date | None = None
    gender: Gender | None = None
    birth_sex: BirthSex | None = None
    gender_identity: CodedValue | None = None
    sexual_orientation: CodedValue | None = None
    race: RaceEthnicity | None = None
    ethnicity: RaceEthnicity | None = None
    preferred_language: str | None = None
    marital_status: MaritalStatus | None = None
    occupation: CodedValue | None = None
    industry: CodedValue | None = None
    tribal_affiliation: CodedValue | None = None
    phones: list[Phone] = []
    emails: list[Email] = []
    address: Address | None = None
    employer: Employer | None = None
    general_practitioner_id: UUID | None = None
    home_facility_id: UUID | None = None  # D138 (1a); read-only, set at registration
    identifiers: list[PatientIdentifier] = []
    preferred_pharmacy: PharmacyRef | None = None
    #: The current consent of each kind recorded (D120; patients.yaml PatientConsent).
    consents: list[PatientConsent] = []
    restricted: bool
    active: bool
    merged_into_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


class SearchCriteria(Closed):
    # What was typed in a search box, from one letter (D117): every word matches the start of a
    # name or of the MRN. Enough on its own.
    query: Annotated[str, _text(100, min_length=1, pattern=r"\S")] | None = None
    family: Annotated[str, _text(100, min_length=2)] | None = None
    given: Annotated[str, _text(100, min_length=1)] | None = None
    birth_date: date | None = None
    phone: PhoneNumber | None = None
    mrn: Annotated[str, _text(40, min_length=1)] | None = None
    drivers_license_number: Annotated[str, _text(200, min_length=1)] | None = None
    member_id: Annotated[str, _text(200, min_length=1)] | None = None
    include_inactive: bool = False


class PatientSearchRequest(Closed):
    criteria: SearchCriteria
    limit: Annotated[int, Field(ge=1, le=50)] = 20
    cursor: Annotated[str, _text(512, pattern=r"^[A-Za-z0-9_-]+$")] | None = None


class PatientSummary(Out):
    id: UUID
    name: HumanName
    birth_date: date | None = None
    gender: Gender | None = None
    mrn: str
    phone_last4: str | None = None
    restricted: bool
    active: bool


class PatientSummaryList(Out):
    items: list[PatientSummary]
    #: True when nobody matched as typed and these are near spellings (#635 W15).
    close_matches: bool | None = None
    next_cursor: str | None = None


# -------------------------------------------------------------------------------- related persons
Relationships = Annotated[list[CodedValue], Field(min_length=1, max_length=5)]


class RelatedPersonCreate(Closed):
    name: HumanName
    relationships: Relationships
    gender: Gender | None = None
    birth_date: date | None = None
    phones: Annotated[list[Phone], Field(max_length=5)] = []
    emails: Annotated[list[Email], Field(max_length=3)] = []
    address: Address | None = None
    employer: Employer | None = None


class RelatedPersonPatch(Closed):
    """JSON merge patch (RFC 7396): an absent field is unchanged, `null` clears it."""

    name: HumanName | None = None
    relationships: Relationships | None = None
    gender: Gender | None = None
    birth_date: date | None = None
    phones: Annotated[list[Phone], Field(max_length=5)] | None = None
    emails: Annotated[list[Email], Field(max_length=3)] | None = None
    address: Address | None = None
    employer: Employer | None = None
    active: bool | None = None


class RelatedPerson(Out):
    id: UUID
    patient_id: UUID
    name: HumanName
    relationships: list[CodedValue]
    gender: Gender | None = None
    birth_date: date | None = None
    phones: list[Phone] = []
    emails: list[Email] = []
    address: Address | None = None
    employer: Employer | None = None
    active: bool
    created_at: datetime
    updated_at: datetime


class RelatedPersonList(Out):
    items: list[RelatedPerson]
    next_cursor: str | None = None


class PatientPatch(Closed):
    """JSON merge patch (RFC 7396) for demographics: an absent field is unchanged, `null` clears
    it, lists replace the stored list. The MRN, identifiers, restriction and status aren't here."""

    name: HumanName | None = None
    preferred_name: Annotated[str, _text(100)] | None = None
    previous_names: Annotated[list[HumanName], Field(max_length=5)] | None = None
    birth_date: date | None = None
    gender: Gender | None = None
    birth_sex: BirthSex | None = None
    gender_identity: CodedValue | None = None
    sexual_orientation: CodedValue | None = None
    race: RaceEthnicity | None = None
    ethnicity: RaceEthnicity | None = None
    preferred_language: LanguageTag | None = None
    marital_status: MaritalStatus | Literal[""] | None = None
    occupation: CodedValue | None = None
    industry: CodedValue | None = None
    tribal_affiliation: CodedValue | None = None
    phones: Annotated[list[Phone], Field(max_length=5)] | None = None
    emails: Annotated[list[Email], Field(max_length=3)] | None = None
    address: Address | None = None
    employer: Employer | None = None
    general_practitioner_id: UUID | None = None  # null clears it


class PatientSummariesRequest(Closed):
    patient_ids: Annotated[list[UUID], Field(min_length=1, max_length=50)]


class PatientSummaryBatch(Out):
    items: list[PatientSummary]


class RestrictRequest(Closed):
    category: Literal["sensitive", "vip"]
    reason: Annotated[str, _text(500, min_length=1)]


class PreferredPharmacySet(Closed):
    pharmacy_id: UUID


class PreferredPharmacy(Out):
    """The patient's default pharmacy (D50; ``admin.patient_pharmacy``)."""
    patient_id: UUID
    pharmacy_id: UUID
    name: str
    ncpdp_id: str
    phone: str | None = None
    city: str | None = None
    state: str | None = None
    updated_at: datetime


class UnrestrictRequest(Closed):
    reason: Annotated[str, _text(500, min_length=1)]


class PatientRestriction(Out):
    patient_id: UUID
    restricted: bool
    category: Literal["sensitive", "vip"] | None = None
    changed_at: datetime


# --------------------------------------------------------------------- coverages (insurance)
Relationship = Literal["self", "spouse", "child", "parent", "common", "other", "injured"]
CoverageOrder = Annotated[int, Field(ge=1, le=9)]
MemberId = Annotated[str, _text(200, min_length=1)]


class CoverageCreate(Closed):
    order: CoverageOrder
    payer_id: UUID
    member_id: MemberId
    subscriber_id: Annotated[str, _text(80)] | None = None
    group_number: Annotated[str, _text(80)] | None = None
    group_name: Annotated[str, _text(200)] | None = None
    plan_name: Annotated[str, _text(200)] | None = None
    relationship_to_subscriber: Relationship
    subscriber_related_person_id: UUID | None = None
    start_date: date | None = None
    end_date: date | None = None


class CoveragePatch(Closed):
    """JSON Merge Patch: absent keeps, `null` clears where the contract allows it."""

    order: CoverageOrder | None = None
    payer_id: UUID | None = None
    member_id: MemberId | None = None
    subscriber_id: Annotated[str, _text(80)] | None = None
    group_number: Annotated[str, _text(80)] | None = None
    group_name: Annotated[str, _text(200)] | None = None
    plan_name: Annotated[str, _text(200)] | None = None
    relationship_to_subscriber: Relationship | None = None
    subscriber_related_person_id: UUID | None = None
    start_date: date | None = None
    end_date: date | None = None


class CoverageCardImage(Out):
    side: Literal["front", "back"]
    file_id: UUID
    added_at: datetime


class Coverage(Out):
    id: UUID
    patient_id: UUID
    order: int
    payer_id: UUID
    member_id: str
    subscriber_id: str | None = None
    group_number: str | None = None
    group_name: str | None = None
    plan_name: str | None = None
    relationship_to_subscriber: Relationship
    subscriber_related_person_id: UUID | None = None
    start_date: date | None = None
    end_date: date | None = None
    payer_name: str | None = None
    status: Literal["active", "cancelled", "draft", "entered-in-error"]
    card_images: list[CoverageCardImage] = []
    created_at: datetime
    updated_at: datetime


class CoverageList(Out):
    items: list[Coverage]
    next_cursor: str | None = None


class EnteredInErrorRequest(Closed):
    reason: Annotated[str, _text(500, min_length=1)]


# ----------------------------------------------------------------------------------- consents
ConsentKind = Literal["treatment", "privacy-notice", "ambient-recording", "telehealth", "research",
                      "information-sharing", "financial", "procedure"]


class ConsentCreate(Closed):
    kind: ConsentKind
    decision: Literal["permit", "deny"]
    signature_method: Literal["verbal", "written", "electronic"]
    signed_at: datetime
    policy_version: Annotated[str, _text(40)] | None = None
    grantor_related_person_id: UUID | None = None
    signed_form_file_id: UUID | None = None


PatientCreate.model_rebuild()  # consents names ConsentCreate, defined above


class StaffRef(Out):
    """A staff user, for display (patients.yaml StaffRef: the user's ID, never a practitioner's)."""
    id: UUID
    display_name: str


class PatientConsent(Out):
    """The current consent of one kind, on the Patient (patients.yaml PatientConsent)."""
    kind: ConsentKind
    decision: Literal["permit", "deny"]
    signed_at: datetime
    policy_version: str | None = None
    recorded_by: StaffRef | None = None


Patient.model_rebuild()  # consents names PatientConsent, defined here


class Consent(Out):
    id: UUID
    patient_id: UUID
    kind: ConsentKind
    decision: Literal["permit", "deny"]
    signature_method: Literal["verbal", "written", "electronic"]
    signed_at: datetime
    policy_version: str | None = None
    grantor_related_person_id: UUID | None = None
    signed_form_file_id: UUID | None = None
    status: Literal["active", "inactive", "entered-in-error"]
    created_at: datetime
    #: The staff user who recorded it (D120), from the consent's creating user.
    recorded_by: StaffRef | None = None


class ConsentList(Out):
    items: list[Consent]
    next_cursor: str | None = None

# ------------------------------------------------------------------- pre-registration (D96, #89)
EmailAddress = Annotated[str, _text(254, pattern=r"^[^@\s]+@[^@\s]+$")]
IdDocumentType = Literal["drivers-license", "state-id", "passport", "military-id", "other"]
RejectionReason = Literal["duplicate", "incomplete", "not-our-practice", "spam", "other"]
PreRegistrationStatus = Literal["pending", "accepted", "rejected"]


class PreRegistrationInsurance(Closed):
    payer_name: Annotated[str, _text(200)] | None = None
    member_id: Annotated[str, _text(80)] | None = None
    group_number: Annotated[str, _text(80)] | None = None


class PreRegistrationDetails(Closed):
    """What a person types into the public form: patient-reported until the front desk checks
    it against ID (FR-PAT-02)."""

    name: HumanName
    birth_date: date
    gender: Gender | None = None
    phones: Annotated[list[Phone], Field(min_length=1, max_length=3)] | None = None
    email: EmailAddress | None = None
    address: Address | None = None
    preferred_language: LanguageTag | None = None
    insurance: PreRegistrationInsurance | None = None
    reason_for_visit: Annotated[str, _text(1000)] | None = None

    @model_validator(mode="after")
    def _a_way_to_reach_them(self) -> PreRegistrationDetails:
        if not self.phones and not self.email:
            raise ValueError("a phone or an email is required")
        return self


class PreRegistrationCreate(Closed):
    details: PreRegistrationDetails
    contact_consent: Literal[True]
    bot_check: Annotated[str, _text(4000)]


class PreRegistrationRejection(Out):
    reason_code: RejectionReason
    reason_text: str | None = None


class PreRegistrationIdentityCheck(Out):
    id_document_type: IdDocumentType
    verified_by: UUID
    verified_at: datetime


class PreRegistration(Out):
    id: UUID
    status: PreRegistrationStatus
    #: Left out for a restricted chart the user may not open; ``patient`` instead (§5.2).
    details: PreRegistrationDetails | None = None
    restricted: bool = False
    patient: PatientSummary | None = None
    entry_source: Literal["patient-reported"] = "patient-reported"
    submitted_at: datetime
    decided_at: datetime | None = None
    decided_by: UUID | None = None
    patient_id: UUID | None = None
    rejection: PreRegistrationRejection | None = None
    identity_check: PreRegistrationIdentityCheck | None = None
    delete_after: datetime | None = None


class PreRegistrationList(Out):
    items: list[PreRegistration]
    next_cursor: str | None = None


class PreRegistrationAccept(Closed):
    identity_verified: Literal[True]
    id_document_type: IdDocumentType
    patient_id: UUID | None = None
    duplicate_check: Literal["default", "override"] = "default"
    duplicate_override_reason: Annotated[str, _text(500)] | None = None
    #: D138 (1a), as at registration: one of the user's facilities; required with several
    #: (Vimal, 22 Dec). Ignored with ``patient_id``: a linked patient keeps their own.
    home_facility_id: UUID | None = None


class PreRegistrationReject(Closed):
    reason_code: RejectionReason
    reason_text: Annotated[str, _text(500)] | None = None


# ------------------------------------------------------------ search by history (D125, #525)
Icd10Code = Annotated[str, _text(8, pattern=r"^[A-TV-Z][0-9][0-9A-Z](\.[0-9A-Z]{1,4})?$")]
RxCui = Annotated[str, _text(10, pattern=r"^[0-9]{1,10}$")]
LoincCode = Annotated[str, _text(10, pattern=r"^[0-9]{1,7}-[0-9]$")]
DecimalText = Annotated[str, _text(17, pattern=r"^-?[0-9]{1,9}(\.[0-9]{1,6})?$")]
Comparator = Literal["gt", "ge", "lt", "le", "eq"]


class HistorySearchConditionAlternative(Closed):
    code: Icd10Code
    display: Annotated[str, _text(200)] | None = None


class HistorySearchCondition(Closed):
    code: Icd10Code
    display: Annotated[str, _text(200)] | None = None
    include_descendants: bool = True
    #: A group of diagnoses as one criterion (hypertension, I10 to I16): any one matches.
    any_of: Annotated[list[HistorySearchConditionAlternative],
                      Field(min_length=2, max_length=12)] | None = None

    def other_codes(self) -> tuple[str, ...]:
        """The group's codes besides ``code``, each once."""
        return tuple(dict.fromkeys(a.code for a in self.any_of or () if a.code != self.code))


class HistorySearchMedicationAlternative(Closed):
    code: RxCui
    display: Annotated[str, _text(200)] | None = None


class HistorySearchMedication(Closed):
    code: RxCui
    display: Annotated[str, _text(200)] | None = None
    active_only: bool = False
    #: A medicine class (#635 Plan v2 0.1): any one of these ingredients matches; ``code`` is
    #: the first of them. At least two; at most 12.
    any_of: Annotated[list[HistorySearchMedicationAlternative],
                      Field(min_length=2, max_length=12)] | None = None


class HistorySearchLab(Closed):
    code: LoincCode
    display: Annotated[str, _text(200)] | None = None
    comparator: Comparator | None = None
    value: DecimalText | None = None
    unit: Annotated[str, _text(32)] | None = None
    date_from: date | None = Field(default=None, alias="from")
    date_to: date | None = Field(default=None, alias="to")
    latest_only: bool = False


class HistorySearchAlternative(Closed):
    """Or these (#635 0.1): a patient matches the filter's items, or all of these."""
    conditions: Annotated[list[HistorySearchCondition], Field(min_length=1, max_length=3)]
    #: With lab results and vital signs too (#694): hypertension with the latest diastolic of
    #: 90 or more, as the alternative of the filter's latest systolic of 140 or more.
    labs: Annotated[list[HistorySearchLab], Field(min_length=1, max_length=3)] | None = None


class HistorySearchFilter(Closed):
    conditions: Annotated[list[HistorySearchCondition], Field(max_length=10)] = []
    medications: Annotated[list[HistorySearchMedication], Field(max_length=10)] = []
    labs: Annotated[list[HistorySearchLab], Field(max_length=10)] = []
    visit_reasons: Annotated[list[Annotated[str, _text(100, min_length=2)]],
                             Field(max_length=5)] = []
    visit_reasons_from: date | None = None
    visit_reasons_to: date | None = None
    #: Age in whole years on the clinic's date and the chart's legal sex (#577, Anand's #584):
    #: they narrow the items above and never stand alone (check_filter).
    age_from: Annotated[int, Field(ge=0, le=130)] | None = None
    age_to: Annotated[int, Field(ge=0, le=130)] | None = None
    gender: Gender | None = None
    #: Or any of these (a concept's coded alternative, such as E11.65 for uncontrolled
    #: diabetes; #635 0.1): each runs with this filter's age and legal sex; results are joined.
    any_of: Annotated[list[HistorySearchAlternative], Field(min_length=1, max_length=3)] | None \
        = None


class HistorySearchRequest(Closed):
    filter: HistorySearchFilter
    limit: Annotated[int, Field(ge=1, le=50)] = 50
    cursor: Annotated[str, _text(512, pattern=r"^[A-Za-z0-9_-]+$")] | None = None


class HistorySearchResult(Out):
    items: list[PatientSummary]
    count: int
    next_cursor: str | None = None
