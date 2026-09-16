from typing import Literal, Optional

from pydantic import BaseModel

LeaseStatus = Literal["draft", "final", "signed"]
TenantStatus = Literal["active", "past", "pending"]
DocumentType = Literal["insurance", "signed_lease", "other"]


class Property(BaseModel):
    property_id: str
    address: str
    street: str = ""
    city: str = ""
    state: str = ""
    postal_code: str = ""
    unit_count: int
    # Not stored - computed by db.list_properties() as the sum of this
    # property's active tenants' rent (0 if vacant). Rent is set per
    # tenant now, not per property - see Tenant.rent.
    rent: float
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
    email: str
    phone: str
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
    email: str
    phone: str
    property_id: str
    rent: float = 0
    lease_start: str
    lease_end: str
    occupants: str = ""
    pet_policy: str = ""
    security_deposit: float = 0
    move_in_charges_note: str = ""


class Lease(BaseModel):
    lease_id: str
    # Every co-tenant named on this one agreement, in signing order.
    tenant_ids: list[str]
    property_id: str
    template_used: str
    generated_date: str
    signed_doc_link: str = ""
    status: LeaseStatus = "draft"
    rent: float = 0
    lease_start: str = ""
    lease_end: str = ""
    notes: str = ""


class LeaseGenerateRequest(BaseModel):
    property_id: str
    tenant_ids: list[str]
    rent: float
    lease_start: str
    lease_end: str
    notes: Optional[str] = None


class InsuranceRecord(BaseModel):
    insurance_id: str
    property_id: str
    provider: str
    policy_number: str
    coverage_amount: float = 0
    effective_date: str = ""
    expiration_date: str = ""
    storage_uri: str = ""
    uploaded_date: str = ""


class DocumentAnalysisResult(BaseModel):
    """Structured output the LLM fills in for one uploaded document."""

    document_type: DocumentType
    matched_property_id: Optional[str] = None
    tenant_name: Optional[str] = None
    provider: str = ""
    policy_number: str = ""
    coverage_amount: float = 0
    effective_date: str = ""
    expiration_date: str = ""
    summary: str


class DocumentAnalysisResponse(DocumentAnalysisResult):
    matched_lease_id: Optional[str] = None
    storage_uri: str
    filename: str


class DocumentApplyRequest(BaseModel):
    confirmed: bool
    document_type: DocumentType
    storage_uri: str
    matched_property_id: Optional[str] = None
    matched_lease_id: Optional[str] = None
    provider: str = ""
    policy_number: str = ""
    coverage_amount: float = 0
    effective_date: str = ""
    expiration_date: str = ""


class DocumentApplyResponse(BaseModel):
    status: Literal["applied", "cancelled"]
    message: str
    insurance_record: Optional[InsuranceRecord] = None
    lease: Optional[Lease] = None
