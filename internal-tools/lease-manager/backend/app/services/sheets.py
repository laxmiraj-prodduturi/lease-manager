import uuid
from datetime import date
from functools import lru_cache

import gspread
from google.oauth2.service_account import Credentials

from app.config import settings

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]

PROPERTIES_TAB = "Properties"
TENANTS_TAB = "Tenants"
LEASES_TAB = "Leases"
INSURANCE_TAB = "Insurance"


@lru_cache
def _client() -> gspread.Client:
    creds = Credentials.from_service_account_file(
        settings.google_service_account_file, scopes=SCOPES
    )
    return gspread.authorize(creds)


def _properties_sheet():
    return _client().open_by_key(settings.properties_spreadsheet_id)


def _tenants_leases_sheet():
    return _client().open_by_key(settings.tenants_leases_spreadsheet_id)


_SPREADSHEET_BY_TAB = {
    PROPERTIES_TAB: _properties_sheet,
    TENANTS_TAB: _tenants_leases_sheet,
    LEASES_TAB: _tenants_leases_sheet,
    INSURANCE_TAB: _tenants_leases_sheet,
}


def _worksheet(tab_name: str):
    return _SPREADSHEET_BY_TAB[tab_name]().worksheet(tab_name)


def _worksheet_records(tab_name: str) -> list[dict]:
    return _worksheet(tab_name).get_all_records()


def _append_row(tab_name: str, row: list) -> None:
    _worksheet(tab_name).append_row(row, value_input_option="USER_ENTERED")


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def list_properties() -> list[dict]:
    properties = _worksheet_records(PROPERTIES_TAB)
    tenants = _worksheet_records(TENANTS_TAB)

    tenants_by_property: dict[str, list[str]] = {}
    for t in tenants:
        if t.get("status") == "active":
            tenants_by_property.setdefault(t["property_id"], []).append(t["name"])

    return [
        {
            "property_id": p["property_id"],
            "address": p["address"],
            "unit_count": p["unit_count"],
            "rent": p["rent"],
            "notes": p.get("notes", ""),
            "county": p.get("county", ""),
            "hoa_name": p.get("hoa_name", ""),
            "parking_arrangement": p.get("parking_arrangement", ""),
            "utilities_split": p.get("utilities_split", ""),
            "keys_issued": p.get("keys_issued", ""),
            "key_replacement_fee": p.get("key_replacement_fee", ""),
            "current_tenants": tenants_by_property.get(p["property_id"], []),
        }
        for p in properties
    ]


def list_tenants(property_id: str | None = None) -> list[dict]:
    tenants = _worksheet_records(TENANTS_TAB)
    if property_id:
        tenants = [t for t in tenants if t["property_id"] == property_id]
    return tenants


def add_tenant(tenant: dict) -> dict:
    tenant_id = _new_id("ten")
    row = {
        "tenant_id": tenant_id,
        "name": tenant["name"],
        "email": tenant["email"],
        "phone": tenant["phone"],
        "property_id": tenant["property_id"],
        "lease_start": tenant["lease_start"],
        "lease_end": tenant["lease_end"],
        "status": "active",
        "occupants": tenant.get("occupants", ""),
        "pet_policy": tenant.get("pet_policy", ""),
        "security_deposit": tenant.get("security_deposit", 0),
        "move_in_charges_note": tenant.get("move_in_charges_note", ""),
    }
    _append_row(
        TENANTS_TAB,
        [
            row["tenant_id"],
            row["name"],
            row["email"],
            row["phone"],
            row["property_id"],
            row["lease_start"],
            row["lease_end"],
            row["status"],
            row["occupants"],
            row["pet_policy"],
            row["security_deposit"],
            row["move_in_charges_note"],
        ],
    )
    return row


def get_property(property_id: str) -> dict | None:
    return next(
        (p for p in _worksheet_records(PROPERTIES_TAB) if p["property_id"] == property_id),
        None,
    )


def get_tenants_by_ids(tenant_ids: list[str]) -> list[dict]:
    tenants = _worksheet_records(TENANTS_TAB)
    return [t for t in tenants if t["tenant_id"] in tenant_ids]


def list_leases() -> list[dict]:
    return _worksheet_records(LEASES_TAB)


def add_lease(
    tenant_id: str,
    property_id: str,
    template_used: str,
    rent: float,
    lease_start: str,
    lease_end: str,
    notes: str = "",
) -> dict:
    lease_id = _new_id("lease")
    row = {
        "lease_id": lease_id,
        "tenant_id": tenant_id,
        "property_id": property_id,
        "template_used": template_used,
        "generated_date": date.today().isoformat(),
        "signed_doc_link": "",
        "status": "draft",
        "rent": rent,
        "lease_start": lease_start,
        "lease_end": lease_end,
        "notes": notes,
        "extra_answers_json": "{}",
    }
    _append_row(
        LEASES_TAB,
        [
            row["lease_id"],
            row["tenant_id"],
            row["property_id"],
            row["template_used"],
            row["generated_date"],
            row["signed_doc_link"],
            row["status"],
            row["rent"],
            row["lease_start"],
            row["lease_end"],
            row["notes"],
            row["extra_answers_json"],
        ],
    )
    return row


def create_leases(
    property_id: str,
    tenant_ids: list[str],
    template_used: str,
    rent: float,
    lease_start: str,
    lease_end: str,
    notes: str = "",
) -> list[dict]:
    """Validates the property/tenants exist, then creates one lease row per
    tenant id (so roommates each get their own signed-doc slot).

    Raises LookupError if the property or none of the tenant_ids are found.
    """
    if get_property(property_id) is None:
        raise LookupError(f"No property found with id {property_id}")

    tenants = get_tenants_by_ids(tenant_ids)
    if not tenants:
        raise LookupError(f"No matching tenants found for ids {tenant_ids}")

    return [
        add_lease(tenant["tenant_id"], property_id, template_used, rent, lease_start, lease_end, notes)
        for tenant in tenants
    ]


def get_lease(lease_id: str) -> dict | None:
    return next(
        (l for l in _worksheet_records(LEASES_TAB) if l["lease_id"] == lease_id),
        None,
    )


def update_lease_signed(lease_id: str, signed_doc_link: str) -> None:
    worksheet = _worksheet(LEASES_TAB)
    cell = worksheet.find(lease_id)
    if cell is None:
        raise ValueError(f"Lease {lease_id} not found")
    header = worksheet.row_values(1)
    link_col = header.index("signed_doc_link") + 1
    status_col = header.index("status") + 1
    worksheet.update_cell(cell.row, link_col, signed_doc_link)
    worksheet.update_cell(cell.row, status_col, "signed")


def update_lease_status(lease_id: str, status: str) -> None:
    worksheet = _worksheet(LEASES_TAB)
    cell = worksheet.find(lease_id)
    if cell is None:
        raise ValueError(f"Lease {lease_id} not found")
    header = worksheet.row_values(1)
    status_col = header.index("status") + 1
    worksheet.update_cell(cell.row, status_col, status)


def update_lease_answers(lease_id: str, extra_answers_json: str) -> None:
    """Saves the full lease-review form state (JSON string) for a lease,
    so it can be reloaded and re-edited, and so draft generation overlays
    it on top of the auto-derived defaults.
    """
    worksheet = _worksheet(LEASES_TAB)
    cell = worksheet.find(lease_id)
    if cell is None:
        raise ValueError(f"Lease {lease_id} not found")
    header = worksheet.row_values(1)
    col = header.index("extra_answers_json") + 1
    worksheet.update_cell(cell.row, col, extra_answers_json)


def find_draft_lease_by_tenant_name(tenant_name: str) -> dict | None:
    """Best-effort match for an uploaded signed-lease document: finds a
    tenant by case-insensitive name match, then their most recently
    generated draft lease. Used because a document's extracted tenant name
    has no way to know our internal lease_id.
    """
    name = tenant_name.strip().lower()
    tenants = [t for t in _worksheet_records(TENANTS_TAB) if t["name"].strip().lower() == name]
    if not tenants:
        return None
    tenant_ids = {t["tenant_id"] for t in tenants}

    candidates = [
        lease
        for lease in _worksheet_records(LEASES_TAB)
        if lease["tenant_id"] in tenant_ids and lease["status"] == "draft"
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda lease: lease["generated_date"])


def list_insurance_records(property_id: str | None = None) -> list[dict]:
    records = _worksheet_records(INSURANCE_TAB)
    if property_id:
        records = [r for r in records if r["property_id"] == property_id]
    return records


def add_insurance_record(
    property_id: str,
    provider: str,
    policy_number: str,
    coverage_amount: float,
    effective_date: str,
    expiration_date: str,
    gcs_path: str,
) -> dict:
    insurance_id = _new_id("ins")
    row = {
        "insurance_id": insurance_id,
        "property_id": property_id,
        "provider": provider,
        "policy_number": policy_number,
        "coverage_amount": coverage_amount,
        "effective_date": effective_date,
        "expiration_date": expiration_date,
        "gcs_path": gcs_path,
        "uploaded_date": date.today().isoformat(),
    }
    _append_row(
        INSURANCE_TAB,
        [
            row["insurance_id"],
            row["property_id"],
            row["provider"],
            row["policy_number"],
            row["coverage_amount"],
            row["effective_date"],
            row["expiration_date"],
            row["gcs_path"],
            row["uploaded_date"],
        ],
    )
    return row
