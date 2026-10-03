export interface Property {
  property_id: string;
  address: string;
  street: string;
  city: string;
  state: string;
  postal_code: string;
  unit_count: number;
  // Not settable - server-computed as the sum of this property's active
  // tenants' rent (0 if vacant). Rent is set per tenant now.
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
  rent: number;
  lease_start: string;
  lease_end: string;
  status: "active" | "past" | "pending";
  occupants: string;
  pet_policy: string;
  security_deposit: number;
  move_in_charges_note: string;
}

// One entry in an assistant run's event log (see backend app/agents).
export interface AgentEvent {
  run_id: string;
  session_id: string;
  seq: number;
  type: string;
  data: Record<string, any>;
  ts: string;
}

export interface PendingAgentAction {
  action_id: string;
  session_id: string;
  tool: string;
  title: string;
  summary: Record<string, unknown>;
  status: string;
  created_at: string;
}

export interface InsuranceRecord {
  insurance_id: string;
  property_id: string;
  provider: string;
  policy_number: string;
  coverage_amount: number;
  effective_date: string;
  expiration_date: string;
  storage_uri: string;
  uploaded_date: string;
}

export type FieldType = "text" | "date" | "currency" | "number" | "choice" | "checkbox";

export interface FieldOption {
  value: string;
  label?: string;
}

export interface FieldDef {
  id: string;
  q: string;
  type: FieldType;
  options?: FieldOption[];
  optional?: boolean;
  default?: string;
  dependsOn?: Record<string, unknown>;
}

export interface FieldSection {
  id: string;
  title: string;
  fields: FieldDef[];
}

export interface FieldSchema {
  sections: FieldSection[];
  notes: string[];
}

export type LeaseAnswers = Record<string, unknown>;

export interface LeaseIssue {
  level: "blocking" | "warning";
  message: string;
}

export interface SignatureRecipient {
  name: string;
  email: string;
  // SignWell's own recipient status ("sent", "viewed", "signed", ...),
  // passed through verbatim for display.
  status: string;
  signing_order: number;
}

export interface Lease {
  lease_id: string;
  // Every co-tenant named on this one agreement, in signing order.
  tenant_ids: string[];
  property_id: string;
  template_used: string;
  generated_date: string;
  signed_doc_link: string;
  status: "draft" | "final" | "out_for_signature" | "signed";
  signwell_document_id: string;
  signature_recipients: SignatureRecipient[];
  signature_sent_at: string;
  rent: number;
  lease_start: string;
  lease_end: string;
  notes: string;
}

export interface OwnerProfile {
  owner_id: string;
  email: string;
  name: string;
}

export interface SettingsResponse {
  identity_fields: FieldDef[];
  sections: FieldSection[];
  answers: LeaseAnswers;
  // Stock code-level values, so Settings can mark which answers the owner
  // has actually customised and offer a one-click revert.
  defaults: LeaseAnswers;
  // ISO timestamp of the last save; null for an owner who has never
  // opened Settings.
  updated_at: string | null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    ...init,
  });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(`${res.status} ${res.statusText}: ${detail}`);
  }
  return res.json();
}

export const api = {
  signup: (email: string, password: string, name: string) =>
    request<OwnerProfile>("/auth/signup", { method: "POST", body: JSON.stringify({ email, password, name }) }),

  login: (email: string, password: string) =>
    request<OwnerProfile>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),

  logout: () => request<{ status: string }>("/auth/logout", { method: "POST" }),

  me: async (): Promise<OwnerProfile | null> => {
    const res = await fetch("/api/auth/me", { credentials: "include" });
    if (res.status === 401) return null;
    if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
    return res.json();
  },

  getProperties: () => request<Property[]>("/properties"),

  addProperty: (property: Omit<Property, "property_id" | "current_tenants" | "address" | "rent">) =>
    request<Property>("/properties", { method: "POST", body: JSON.stringify(property) }),

  // One property, so the detail page works on a fresh load rather than
  // depending on the list page having been visited first.
  getProperty: (propertyId: string) => request<Property>(`/properties/${propertyId}`),

  getPropertyInsurance: (propertyId: string) =>
    request<InsuranceRecord[]>(`/properties/${propertyId}/insurance`),

  getSettings: () => request<SettingsResponse>("/settings"),

  saveSettings: (answers: LeaseAnswers) =>
    request<{ status: string }>("/settings", { method: "POST", body: JSON.stringify({ answers }) }),

  getTenants: (propertyId?: string) =>
    request<Tenant[]>(propertyId ? `/tenants?property_id=${propertyId}` : "/tenants"),

  addTenant: (tenant: Omit<Tenant, "tenant_id" | "status">) =>
    request<Tenant>("/tenants", { method: "POST", body: JSON.stringify(tenant) }),

  // Partial by design: send only the fields being changed. Anything omitted
  // keeps its current value rather than being blanked.
  updateTenant: (tenantId: string, updates: Partial<Omit<Tenant, "tenant_id">>) =>
    request<Tenant>(`/tenants/${tenantId}`, {
      method: "PATCH",
      body: JSON.stringify(updates),
    }),

  getLeases: () => request<Lease[]>("/leases"),

  generateLease: (payload: {
    property_id: string;
    tenant_ids: string[];
    rent: number;
    lease_start: string;
    lease_end: string;
  }) => request<Lease>("/leases/generate", { method: "POST", body: JSON.stringify(payload) }),

  draftDownloadUrl: (leaseId: string) => `/api/leases/${leaseId}/draft`,

  getLeaseReview: (leaseId: string) =>
    request<{
      schema: FieldSchema;
      answers: LeaseAnswers;
      issues: LeaseIssue[];
      blocking_issues: string[];
      status: string;
    }>(`/leases/${leaseId}/review`),

  markLeaseReady: (leaseId: string) =>
    request<Lease>(`/leases/${leaseId}/ready`, { method: "POST" }),

  sendForSignature: (leaseId: string) =>
    request<Lease>(`/leases/${leaseId}/send-for-signature`, { method: "POST" }),

  // There's no SignWell webhook, so signatures only land in the app when
  // something asks. Returns the whole lease list, already refreshed.
  refreshSignatures: () =>
    request<Lease[]>("/leases/signatures/refresh", { method: "POST" }),

  saveLeaseAnswers: (leaseId: string, answers: LeaseAnswers) =>
    request<{ status: string }>(`/leases/${leaseId}/answers`, {
      method: "POST",
      body: JSON.stringify({ answers }),
    }),

  // The assistant. A run returns straight away; its progress arrives as
  // events over agentEventsUrl (Server-Sent Events, resumable with ?after).
  startAgentRun: (sessionId: string, message: string) =>
    request<{ run_id: string; status: string }>("/agent/runs", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, message }),
    }),

  agentEventsUrl: (runId: string, after = 0) => `/api/agent/runs/${runId}/events?after=${after}`,

  agentSessionEvents: (sessionId: string) => request<AgentEvent[]>(`/agent/sessions/${sessionId}/events`),

  pendingAgentActions: (sessionId: string) =>
    request<PendingAgentAction[]>(`/agent/actions?status=pending&session_id=${encodeURIComponent(sessionId)}`),

  resolveAgentAction: (actionId: string, approve: boolean) =>
    request<{ action_id: string; status: string; run_id: string }>(
      `/agent/actions/${actionId}/${approve ? "approve" : "reject"}`,
      { method: "POST" }
    ),

  uploadSignedLease: async (leaseId: string, file: File): Promise<Lease> => {
    const formData = new FormData();
    formData.append("file", file);
    const res = await fetch(`/api/leases/${leaseId}/signed`, {
      method: "POST",
      credentials: "include",
      body: formData,
    });
    if (!res.ok) {
      const detail = await res.text();
      throw new Error(`${res.status} ${res.statusText}: ${detail}`);
    }
    return res.json();
  },
};
