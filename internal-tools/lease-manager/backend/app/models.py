from typing import Literal, Optional

from pydantic import BaseModel, field_validator

# "out_for_signature" sits between final and signed: the lease has been sent
# to SignWell and is waiting on recipients. It's a distinct state because
# "final" means ready to send and "signed" means a fully executed PDF is on
# file - neither describes a lease that's mid-signature.
LeaseStatus = Literal["draft", "final", "out_for_signature", "signed"]
TenantStatus = Literal["active", "past", "pending"]
# What an uploaded document is filed as. app/services/document_filing.py
# names each stored file after its property, type and upload time.
DocumentType = Literal["insurance", "signed_lease", "lease_draft", "receipt", "inspection", "notice", "other"]


class Property(BaseModel):
    property_id: str
    address: str
    street: str = ""
    city: str = ""
    state: str = ""
    postal_code: str = ""
    unit_count: int
    # Not stored - computed by db.households(): the rent of each home being
    # rented here (its lease's rent, shared by its co-tenants), 0 if vacant.
    rent: float
    deposits_held: float = 0
    notes: str = ""
    county: str = ""
    hoa_name: str = ""
    parking_arrangement: str = ""
    utilities_split: str = ""
    keys_issued: str = ""
    key_replacement_fee: str = ""
    current_tenants: list[str] = []


class PropertyCreate(BaseModel):
    street: str
    city: str
    state: str
    postal_code: str
    unit_count: int = 1
    notes: str = ""
    county: str = ""
    hoa_name: str = ""
    parking_arrangement: str = ""
    utilities_split: str = ""
    keys_issued: str = ""
    key_replacement_fee: str = ""


class Tenant(BaseModel):
    tenant_id: str
    name: str
    # Contact details can be added after the tenant; signing needs the email.
    email: str = ""
    phone: str = ""
    property_id: str
    rent: float = 0
    lease_start: str
    lease_end: str
    status: TenantStatus = "pending"
    occupants: str = ""
    pet_policy: str = ""
    security_deposit: float = 0
    move_in_charges_note: str = ""


class TenantCreate(BaseModel):
    name: str
    email: str = ""
    phone: str = ""
    property_id: str
    rent: float = 0
    lease_start: str
    lease_end: str
    occupants: str = ""
    pet_policy: str = ""
    security_deposit: float = 0
    move_in_charges_note: str = ""


class TenantUpdate(BaseModel):
    """A partial tenant edit. Every field is optional and None means "leave
    as it is", so a caller that only knows the lease dates can send just
    those without blanking the rest of the record.
    """

    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    property_id: Optional[str] = None
    rent: Optional[float] = None
    lease_start: Optional[str] = None
    lease_end: Optional[str] = None
    status: Optional[TenantStatus] = None
    occupants: Optional[str] = None
    pet_policy: Optional[str] = None
    security_deposit: Optional[float] = None
    move_in_charges_note: Optional[str] = None


class Lease(BaseModel):
    lease_id: str
    # Every co-tenant named on this one agreement, in signing order.
    tenant_ids: list[str]
    property_id: str
    template_used: str
    generated_date: str
    signed_doc_link: str = ""
    status: LeaseStatus = "draft"
    # The home's rent and deposit, shared by every co-tenant on the lease.
    rent: float = 0
    security_deposit: float = 0
    lease_start: str = ""
    lease_end: str = ""
    notes: str = ""
    # SignWell's document id, set when the lease is sent for signature. Kept
    # so status can be re-polled and the completed PDF fetched later.
    signwell_document_id: str = ""
    # Per-recipient progress, mirrored from SignWell on each refresh purely
    # so the UI can say who has signed and who is still outstanding.
    signature_recipients: list["SignatureRecipient"] = []
    signature_sent_at: str = ""
    # What the uploaded signed copy says (app/services/lease_terms.py), and
    # where it disagrees with this record and the owner hasn't decided yet.
    signed_terms: Optional["SignedLeaseTerms"] = None
    term_conflicts: list["TermConflict"] = []


class LeaseTerms(BaseModel):
    """The key terms read off a lease document. Blank / None means the
    document didn't say (or couldn't be read), never zero or "nobody".
    """

    tenant_names: list[str] = []
    lease_start: str = ""
    lease_end: str = ""
    rent: Optional[float] = None
    security_deposit: Optional[float] = None
    # The rented premises, so a lease for a property not on record yet can
    # set it up too.
    premises_street: str = ""
    premises_city: str = ""
    premises_state: str = ""
    premises_postal_code: str = ""


class SignedLeaseTerms(LeaseTerms):
    document_id: str = ""
    read_at: str = ""


class TermConflict(BaseModel):
    field: str
    label: str
    on_file: str
    in_document: str
    # False for a difference the owner can only acknowledge here (tenant
    # names: renaming or adding people is done on the tenant itself).
    can_apply: bool = True


class TermResolution(BaseModel):
    # field -> "document" (take the signed copy's value) or "record" (keep ours)
    choices: dict[str, Literal["document", "record"]]


class SignatureRecipient(BaseModel):
    name: str = ""
    email: str = ""
    # SignWell's own recipient status string (e.g. "sent", "viewed",
    # "signed"), passed through rather than re-mapped - it's display-only.
    status: str = ""
    signing_order: int = 0

    # SignWell sends null for a recipient it hasn't acted on yet, and leases
    # sent before that was handled have nulls stored on them. Coerce on read
    # so an existing lease still serialises instead of 500ing the whole
    # lease list - one bad row shouldn't hide every lease.
    @field_validator("name", "email", "status", mode="before")
    @classmethod
    def _blank_if_none(cls, v):
        return "" if v is None else v

    @field_validator("signing_order", mode="before")
    @classmethod
    def _zero_if_none(cls, v):
        return 0 if v is None else v


class LeaseGenerateRequest(BaseModel):
    property_id: str
    tenant_ids: list[str]
    rent: float
    lease_start: str
    lease_end: str
    notes: Optional[str] = None
    # Defaults to the deposit recorded with the tenants.
    security_deposit: Optional[float] = None


# landlord: the owner's dwelling / landlord (DP-3) policy on the property.
# renters: a tenant's renter's (HO-4) policy, linked to their lease.
PolicyType = Literal["landlord", "renters", "umbrella", "flood", "earthquake", "other"]


class InsuranceTerms(BaseModel):
    """What an insurance policy or declarations page states. Blank / None
    means the document didn't say, never zero or nobody.
    """

    policy_type: PolicyType = "other"
    provider: str = ""
    policy_number: str = ""
    named_insured: list[str] = []
    # Additional insureds / interests - a renter's policy is meant to name
    # the landlord here (lease paragraph 30C).
    additional_insured: list[str] = []
    insured_address: str = ""
    effective_date: str = ""
    expiration_date: str = ""
    premium: Optional[float] = None
    deductible: Optional[float] = None
    dwelling_coverage: Optional[float] = None
    liability_coverage: Optional[float] = None
    personal_property_coverage: Optional[float] = None
    loss_of_rent_coverage: Optional[float] = None


class InsuranceIssueOption(BaseModel):
    id: str
    label: str


class InsuranceIssue(BaseModel):
    """Something about a filed policy the owner has to decide or confirm
    (app/services/insurance.py) - nothing is changed for it until they do.
    """

    kind: str
    label: str
    detail: str
    options: list[InsuranceIssueOption]
    other_insurance_id: str = ""


class InsuranceRecord(BaseModel):
    insurance_id: str
    property_id: str
    provider: str
    policy_number: str
    # The headline limit (dwelling, else liability, else contents), kept
    # for records filed before the coverages were read separately.
    coverage_amount: float = 0
    effective_date: str = ""
    expiration_date: str = ""
    storage_uri: str = ""
    uploaded_date: str = ""
    policy_type: PolicyType = "landlord"
    # "replaced" once a newer policy took its place; reminders skip it.
    status: Literal["active", "replaced"] = "active"
    named_insured: list[str] = []
    additional_insured: list[str] = []
    insured_address: str = ""
    premium: Optional[float] = None
    deductible: Optional[float] = None
    dwelling_coverage: Optional[float] = None
    liability_coverage: Optional[float] = None
    personal_property_coverage: Optional[float] = None
    loss_of_rent_coverage: Optional[float] = None
    # renters only: whose policy it is.
    tenant_id: str = ""
    lease_id: str = ""
    document_id: str = ""
    # Earlier terms of this policy, newest first, as each renewal replaced them.
    history: list[dict] = []
    issues: list[InsuranceIssue] = []


class InsuranceResolution(BaseModel):
    # issue kind -> the chosen option id
    choices: dict[str, str]


class DocumentAnalysisResult(BaseModel):
    """Structured output the LLM fills in for one uploaded document."""

    document_type: DocumentType
    matched_property_id: Optional[str] = None
    tenant_name: Optional[str] = None
    # Flat insurance fields read by analyses made before insurance_terms;
    # new reads fill insurance_terms instead.
    provider: str = ""
    policy_number: str = ""
    coverage_amount: float = 0
    effective_date: str = ""
    expiration_date: str = ""
    # insurance only.
    insurance_terms: Optional[InsuranceTerms] = None
    # signed_lease / lease_draft only.
    lease_terms: Optional[LeaseTerms] = None
    summary: str


class Document(BaseModel):
    """A filed document (see app/services/document_filing.py)."""

    document_id: str
    document_type: DocumentType
    # A property_id, or "unassigned" when it was filed without one.
    property_id: str
    lease_id: Optional[str] = None
    tenant_ids: list[str] = []
    file_name: str
    original_filename: str = ""
    content_type: str = ""
    size: int = 0
    summary: str = ""
    source: str = ""
    details: dict = {}
    insurance_id: Optional[str] = None
    uploaded_at: str = ""
    filed_at: str = ""
    # Who and until when, for the documents list: tenants + lease_end for
    # a lease, insurer + expires for a policy (app/routers/documents.py).
    key_facts: dict = {}
