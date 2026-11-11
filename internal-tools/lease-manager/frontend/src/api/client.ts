export interface Property {
  property_id: string;
  address: string;
  street: string;
  city: string;
  state: string;
  postal_code: string;
  unit_count: number;
  // Not settable - server-computed from the homes being rented here: each
  // lease's rent, shared by its co-tenants (0 if vacant).
  rent: number;
  deposits_held: number;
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

// One entry in the permanent audit log (see backend app/services/audit.py).
export interface AuditEntry {
  entry_id: string;
  ts: string;
  action: string;
  summary: string;
  actor: "owner" | "assistant" | "signwell" | "import";
  source: { session_id?: string; run_id?: string; action_id?: string; document_id?: string };
  property_ids: string[];
  tenant_ids: string[];
  lease_id: string | null;
  details: Record<string, any>;
  // Pass as `before` to fetch the page of entries older than this one.
  cursor: string;
}

// A filed document (backend app/models.py Document). Not named Document,
// which would shadow the DOM's.
export interface StoredDocument {
  document_id: string;
  document_type: string;
  // A property_id, or "unassigned".
  property_id: string;
  lease_id: string | null;
  tenant_ids: string[];
  file_name: string;
  original_filename: string;
  content_type: string;
  size: number;
  summary: string;
  source: string;
  details: Record<string, unknown>;
  insurance_id: string | null;
  uploaded_at: string;
  filed_at: string;
  // Who and until when: a lease's tenants and end date, a policy's insurer and expiry.
  key_facts: { tenants?: string[]; lease_end?: string; insurer?: string; expires?: string };
}

// Something that needs the owner's attention (backend app/services/reminders.py).
export interface Reminder {
  reminder_id: string;
  rule: string;
  title: string;
  detail: string;
  event_date: string | null;
  days_left: number | null;
  // "todo": no date - something missing, like a policy or an email.
  severity: "overdue" | "todo" | "soon" | "upcoming";
  status: "open" | "snoozed";
  snoozed_until?: string;
  property_ids: string[];
  lease_id: string | null;
  tenant_ids: string[];
}

export interface AgentUpload {
  document_id: string;
  original_filename: string;
  size: number;
  content_type: string;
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

export type PolicyType = "landlord" | "renters" | "umbrella" | "flood" | "earthquake" | "other";

export interface InsuranceIssue {
  kind: string;
  label: string;
  detail: string;
  options: { id: string; label: string }[];
  other_insurance_id: string;
}

export interface InsuranceRecord {
  insurance_id: string;
  property_id: string;
  provider: string;
  policy_number: string;
  // The headline limit: dwelling for the owner's policy, liability for a renter's.
  coverage_amount: number;
  effective_date: string;
  expiration_date: string;
  storage_uri: string;
  uploaded_date: string;
  policy_type: PolicyType;
  // "replaced" once a newer policy took its place.
  status: "active" | "replaced";
  named_insured: string[];
  additional_insured: string[];
  insured_address: string;
  premium: number | null;
  deductible: number | null;
  dwelling_coverage: number | null;
  liability_coverage: number | null;
  personal_property_coverage: number | null;
  loss_of_rent_coverage: number | null;
  // A renter's policy: whose it is.
  tenant_id: string;
  lease_id: string;
  document_id: string;
  // Earlier terms of this policy, newest first.
  history: Partial<InsuranceRecord>[];
  issues: InsuranceIssue[];
}

// What uploading a policy did: added it, renewed the one on record, filled
// in an identical copy, or found an earlier term to decide about.
export type PolicyAction = "add" | "renew" | "refresh" | "older";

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
  // Settings only: optional until this other field is filled in.
  required_with?: string;
  // Always calculated from other answers (e.g. a move-in balance); shown
  // read-only.
  computed?: boolean;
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
  // The home's rent and deposit, shared by every co-tenant on the lease.
  rent: number;
  security_deposit: number;
  lease_start: string;
  lease_end: string;
  notes: string;
  // What the uploaded signed copy says, and where it disagrees with this
  // record without the owner having decided yet.
  signed_terms: SignedLeaseTerms | null;
  term_conflicts: TermConflict[];
}

export interface SignedLeaseTerms {
  tenant_names: string[];
  lease_start: string;
  lease_end: string;
  rent: number | null;
  security_deposit: number | null;
  document_id: string;
  read_at: string;
}

export interface TermConflict {
  field: string;
  label: string;
  on_file: string;
  in_document: string;
  // False for tenant names: those are acknowledged here, changed on the tenant.
  can_apply: boolean;
}

export type TermChoice = "document" | "record";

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

// An API failure, with a message fit to show the owner. `detail` keeps the
// server's structured detail (e.g. a lease's blocking issues).
export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, message: string, detail: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

// Fired when the session has expired, so the app can return to the login
// screen instead of every page showing its own "401".
export const SESSION_EXPIRED_EVENT = "lease-manager:session-expired";

function describe(status: number, detail: unknown): string {
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    // FastAPI validation errors: [{loc: [..., "field"], msg}]
    const parts = detail.map((d) => {
      const field = Array.isArray(d?.loc) ? String(d.loc[d.loc.length - 1]).replace(/_/g, " ") : "";
      return field ? `${field}: ${d.msg}` : String(d?.msg ?? d);
    });
    return `Please check: ${parts.join("; ")}`;
  }
  if (detail && typeof detail === "object" && "message" in detail) {
    const d = detail as { message: string; blocking_issues?: string[] };
    return d.blocking_issues?.length ? `${d.message} ${d.blocking_issues.join(" ")}` : d.message;
  }
  if (status === 401) return "Your session has expired. Please log in again.";
  if (status === 404) return "That couldn't be found - it may have been deleted.";
  if (status === 429) return "Too many requests in a short time. Wait a minute and try again.";
  if (status >= 500) return "Something went wrong on our side. Please try again.";
  return "That didn't work. Please try again.";
}

async function failure(res: Response, path: string): Promise<ApiError> {
  let detail: unknown = null;
  try {
    detail = (await res.json())?.detail ?? null;
  } catch {
    /* not JSON (e.g. a proxy error page) */
  }
  // A 401 from login itself means wrong credentials, not an expired session.
  if (res.status === 401 && !path.startsWith("/auth/")) {
    window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT));
  }
  return new ApiError(res.status, describe(res.status, detail), detail);
}

async function send(path: string, init?: RequestInit): Promise<Response> {
  try {
    return await fetch(`/api${path}`, { credentials: "include", ...init });
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection and try again.", null);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await send(path, { ...init, headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) } });
  if (!res.ok) throw await failure(res, path);
  return res.json();
}

// For multipart uploads: the browser sets the multipart Content-Type itself.
async function upload<T>(path: string, form: FormData): Promise<T> {
  const res = await send(path, { method: "POST", body: form });
  if (!res.ok) throw await failure(res, path);
  return res.json();
}

export const api = {
  signup: (email: string, password: string, name: string) =>
    request<OwnerProfile>("/auth/signup", { method: "POST", body: JSON.stringify({ email, password, name }) }),

  login: (email: string, password: string) =>
    request<OwnerProfile>("/auth/login", { method: "POST", body: JSON.stringify({ email, password }) }),

  requestAccess: (form: {
    name: string;
    email: string;
    homes: string;
    location: string;
    phone: string;
    note: string;
    website: string;
  }) => request<{ status: string }>("/access-requests", { method: "POST", body: JSON.stringify(form) }),

  forgotPassword: (email: string) =>
    request<{ status: string }>("/auth/forgot-password", { method: "POST", body: JSON.stringify({ email }) }),

  resetPassword: (token: string, password: string) =>
    request<OwnerProfile>("/auth/reset-password", { method: "POST", body: JSON.stringify({ token, password }) }),

  logout: () => request<{ status: string }>("/auth/logout", { method: "POST" }),

  me: async (): Promise<OwnerProfile | null> => {
    const res = await fetch("/api/auth/me", { credentials: "include" });
    if (res.status === 401) return null;
    if (!res.ok) throw await failure(res, "/auth/me");
    return res.json();
  },

  getProperties: () => request<Property[]>("/properties"),

  addProperty: (property: Omit<Property, "property_id" | "current_tenants" | "address" | "rent" | "deposits_held">) =>
    request<Property>("/properties", { method: "POST", body: JSON.stringify(property) }),

  // One property, so the detail page works on a fresh load rather than
  // depending on the list page having been visited first.
  getProperty: (propertyId: string) => request<Property>(`/properties/${propertyId}`),

  getPropertyInsurance: (propertyId: string) =>
    request<InsuranceRecord[]>(`/properties/${propertyId}/insurance`),

  uploadInsurance: (propertyId: string, file: File) => {
    const formData = new FormData();
    formData.append("file", file);
    return upload<{ action: PolicyAction; record: InsuranceRecord }>(
      `/properties/${encodeURIComponent(propertyId)}/insurance`,
      formData
    );
  },

  resolveInsurance: (propertyId: string, insuranceId: string, choices: Record<string, string>) =>
    request<InsuranceRecord>(
      `/properties/${encodeURIComponent(propertyId)}/insurance/${encodeURIComponent(insuranceId)}/resolve`,
      { method: "POST", body: JSON.stringify({ choices }) }
    ),

  getAuditEntries: (filter: {
    propertyId?: string;
    actor?: string;
    category?: string;
    before?: string;
    limit?: number;
  }) => {
    const params = new URLSearchParams();
    if (filter.propertyId) params.set("property_id", filter.propertyId);
    if (filter.actor) params.set("actor", filter.actor);
    if (filter.category) params.set("category", filter.category);
    if (filter.before) params.set("before", filter.before);
    if (filter.limit) params.set("limit", String(filter.limit));
    return request<AuditEntry[]>(`/audit?${params}`);
  },

  listReminders: (propertyId?: string) =>
    request<Reminder[]>(`/reminders${propertyId ? `?property_id=${encodeURIComponent(propertyId)}` : ""}`),

  snoozeReminder: (reminderId: string, days: number) =>
    request<Reminder>(`/reminders/${encodeURIComponent(reminderId)}/snooze`, {
      method: "POST",
      body: JSON.stringify({ days }),
    }),

  dismissReminder: (reminderId: string) =>
    request<Reminder>(`/reminders/${encodeURIComponent(reminderId)}/dismiss`, { method: "POST" }),

  createReminder: (reminder: { title: string; due_date: string; note?: string; property_id?: string }) =>
    request<Reminder>("/reminders", { method: "POST", body: JSON.stringify(reminder) }),

  listDocuments: (propertyId?: string) =>
    request<StoredDocument[]>(`/documents${propertyId ? `?property_id=${encodeURIComponent(propertyId)}` : ""}`),

  // Opens through the API, which redirects to a short-lived private S3 link.
  documentFileUrl: (documentId: string, download = false) =>
    `/api/documents/${encodeURIComponent(documentId)}/file${download ? "?download=true" : ""}`,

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

  // Deletes cascade server-side: a tenant takes the leases naming only them,
  // a property takes its tenants, leases and insurance records.
  deleteProperty: (propertyId: string) =>
    request<{ tenants: string[]; leases: string[] }>(`/properties/${propertyId}`, { method: "DELETE" }),

  deleteTenant: (tenantId: string) =>
    request<{ leases_deleted: string[]; removed_from_leases: string[] }>(`/tenants/${tenantId}`, { method: "DELETE" }),

  deleteLease: (leaseId: string) => request<{ lease_id: string }>(`/leases/${leaseId}`, { method: "DELETE" }),

  resolveTermConflicts: (leaseId: string, choices: Record<string, TermChoice>) =>
    request<Lease>(`/leases/${encodeURIComponent(leaseId)}/term-conflicts/resolve`, {
      method: "POST",
      body: JSON.stringify({ choices }),
    }),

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
  startAgentRun: (sessionId: string, message: string, fileIds: string[] = []) =>
    request<{ run_id: string; status: string }>("/agent/runs", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId, message, file_ids: fileIds }),
    }),

  // Stages a file attached in the chat. It's stored but not filed until the
  // assistant reads it and the owner approves filing it.
  uploadAgentFile: (sessionId: string, file: File): Promise<AgentUpload> => {
    const formData = new FormData();
    formData.append("file", file);
    return upload<AgentUpload>(`/agent/sessions/${encodeURIComponent(sessionId)}/files`, formData);
  },

  agentEventsUrl: (runId: string, after = 0) => `/api/agent/runs/${runId}/events?after=${after}`,

  agentSessionEvents: (sessionId: string) => request<AgentEvent[]>(`/agent/sessions/${sessionId}/events`),

  // Ends a conversation before a new chat starts, cancelling any approvals
  // it left waiting. The new chat uses a fresh session id, so no history
  // from this one reaches the assistant.
  closeAgentSession: (sessionId: string) =>
    request<{ cancelled: number }>(`/agent/sessions/${encodeURIComponent(sessionId)}/close`, { method: "POST" }),

  pendingAgentActions: (sessionId: string) =>
    request<PendingAgentAction[]>(`/agent/actions?status=pending&session_id=${encodeURIComponent(sessionId)}`),

  resolveAgentAction: (actionId: string, approve: boolean) =>
    request<{ action_id: string; status: string; run_id: string }>(
      `/agent/actions/${actionId}/${approve ? "approve" : "reject"}`,
      { method: "POST" }
    ),

  uploadSignedLease: (leaseId: string, file: File): Promise<Lease> => {
    const formData = new FormData();
    formData.append("file", file);
    return upload<Lease>(`/leases/${encodeURIComponent(leaseId)}/signed`, formData);
  },
};
