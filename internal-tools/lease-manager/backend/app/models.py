from typing import Literal, Optional

from pydantic import BaseModel

LeaseStatus = Literal["draft", "sent", "signed"]
TenantStatus = Literal["active", "past", "pending"]


class Property(BaseModel):
    property_id: str
    address: str
    unit_count: int
    rent: float
    notes: str = ""
    county: str = ""
    hoa_name: str = ""
    parking_arrangement: str = ""
    utilities_split: str = ""
    keys_issued: str = ""
    key_replacement_fee: str = ""
    current_tenants: list[str] = []


class Tenant(BaseModel):
    tenant_id: str
    name: str
    email: str
    phone: str
    property_id: str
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
    lease_start: str
    lease_end: str
    occupants: str = ""
    pet_policy: str = ""
    security_deposit: float = 0
    move_in_charges_note: str = ""


class Lease(BaseModel):
    lease_id: str
    tenant_id: str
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
