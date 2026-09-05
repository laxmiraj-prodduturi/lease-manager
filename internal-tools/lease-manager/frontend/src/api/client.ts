export interface Property {
  property_id: string;
  address: string;
  unit_count: number;
  rent: number;
  notes: string;
  county: string;
  hoa_name: string;
  parking_arrangement: string;
  utilities_split: string;
  keys_issued: string;
  key_replacement_fee: string;
  current_tenants: string[];
}

export interface Tenant {
  tenant_id: string;
  name: string;
  email: string;
  phone: string;
  property_id: string;
  lease_start: string;
  lease_end: string;
  status: "active" | "past" | "pending";
  occupants: string;
  pet_policy: string;
  security_deposit: number;
  move_in_charges_note: string;
}

export interface Lease {
  lease_id: string;
  tenant_id: string;
  property_id: string;
  template_used: string;
  generated_date: string;
  signed_doc_link: string;
  status: "draft" | "sent" | "signed";
  rent: number;
  lease_start: string;
  lease_end: string;
  notes: string;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json" },
    ...init,
  });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(`${res.status} ${res.statusText}: ${detail}`);
  }
  return res.json();
}

export const api = {
  getProperties: () => request<Property[]>("/properties"),

  getTenants: (propertyId?: string) =>
    request<Tenant[]>(propertyId ? `/tenants?property_id=${propertyId}` : "/tenants"),

  addTenant: (tenant: Omit<Tenant, "tenant_id" | "status">) =>
    request<Tenant>("/tenants", { method: "POST", body: JSON.stringify(tenant) }),

  getLeases: () => request<Lease[]>("/leases"),

  generateLease: (payload: {
    property_id: string;
    tenant_ids: string[];
    rent: number;
    lease_start: string;
    lease_end: string;
  }) => request<Lease>("/leases/generate", { method: "POST", body: JSON.stringify(payload) }),

  draftDownloadUrl: (leaseId: string) => `/api/leases/${leaseId}/draft`,

  chat: (sessionId: string, message: string) =>
    request<{
      reply: string;
      awaiting_upload_lease_id: string | null;
      draft_download_path: string | null;
      pending_action: { action_type: string; fields: Record<string, unknown> } | null;
    }>("/chat", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, message }),
    }),

  uploadSignedLease: async (leaseId: string, file: File): Promise<Lease> => {
    const formData = new FormData();
    formData.append("file", file);
    const res = await fetch(`/api/leases/${leaseId}/signed`, {
      method: "POST",
      body: formData,
    });
    if (!res.ok) {
      const detail = await res.text();
      throw new Error(`${res.status} ${res.statusText}: ${detail}`);
    }
    return res.json();
  },
};
