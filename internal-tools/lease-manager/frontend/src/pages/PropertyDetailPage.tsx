import { useEffect, useMemo, useState } from "react";
import { InsuranceRecord, Lease, Property, Reminder, StoredDocument, Tenant, api } from "../api/client";
import ReminderList from "../components/ReminderList";
import DocumentList from "../components/DocumentList";
import ActivityLog from "../components/ActivityLog";
import LeaseTable from "../components/LeaseTable";
import { StatusBadge } from "../components/StatusBadge";
import { STATUS_RANK, buildLeaseRows, initials } from "../lib/leaseRows";
import { avatarTint, PropertyCover, Skeleton, TermBar } from "../components/ui";
import { daysUntil, formatDate, money, plural } from "../lib/format";
import {
  BoltIcon,
  BuildingIcon,
  CalendarIcon,
  CarIcon,
  ChevronLeftIcon,
  DollarIcon,
  FileIcon,
  KeyIcon,
  MailIcon,
  MapPinIcon,
  PencilIcon,
  PhoneIcon,
  ShieldIcon,
  TrashIcon,
  UsersIcon,
} from "../components/icons";

type Tab = "overview" | "tenants" | "leases" | "insurance" | "documents" | "activity";

const TABS: { id: Tab; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "tenants", label: "Tenants" },
  { id: "leases", label: "Leases" },
  { id: "insurance", label: "Insurance" },
  { id: "documents", label: "Documents" },
  { id: "activity", label: "Activity" },
];

interface Props {
  propertyId: string;
  onBack: () => void;
  onOpenReview: (leaseId: string) => void;
  onRequestChat: (message: string) => void;
}

// The tenant fields worth correcting inline. Anything more structural (moving
// a tenant to a different property, changing their status) stays with the
// chat assistant, which can explain the consequences first.
const TENANT_EDIT_FIELDS: { id: keyof Tenant; label: string; type: "text" | "date" | "number" }[] = [
  { id: "name", label: "Full name", type: "text" },
  { id: "email", label: "Email", type: "text" },
  { id: "phone", label: "Phone", type: "text" },
  { id: "rent", label: "Monthly rent for the home ($)", type: "number" },
  { id: "lease_start", label: "Lease start", type: "date" },
  { id: "lease_end", label: "Lease end", type: "date" },
  { id: "security_deposit", label: "Security deposit for the home ($)", type: "number" },
  { id: "occupants", label: "Occupants", type: "text" },
  { id: "pet_policy", label: "Pet policy", type: "text" },
];

function TenantEditor({
  tenant,
  onSaved,
  onCancel,
}: {
  tenant: Tenant;
  onSaved: () => void | Promise<void>;
  onCancel: () => void;
}) {
  const [draft, setDraft] = useState<Record<string, string>>(() =>
    Object.fromEntries(
      TENANT_EDIT_FIELDS.map((f) => [f.id, String(tenant[f.id] ?? "")])
    )
  );
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Only what actually changed is sent. The endpoint treats an absent field
  // as "leave alone", so a one-field correction can't blank the rest.
  const changed = useMemo(() => {
    const out: Record<string, string | number> = {};
    for (const f of TENANT_EDIT_FIELDS) {
      const before = String(tenant[f.id] ?? "");
      const now = draft[f.id] ?? "";
      if (now === before) continue;
      out[f.id] = f.type === "number" ? Number(now || 0) : now;
    }
    return out;
  }, [draft, tenant]);

  async function handleSave() {
    setSaving(true);
    setError(null);
    try {
      await api.updateTenant(tenant.tenant_id, changed);
      await onSaved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="tenant-editor">
      <div className="tenant-editor-grid">
        {TENANT_EDIT_FIELDS.map((f) => (
          <div key={f.id} className="form-field">
            <label htmlFor={`${tenant.tenant_id}-${f.id}`}>{f.label}</label>
            <input
              id={`${tenant.tenant_id}-${f.id}`}
              type={f.type === "number" ? "number" : f.type === "date" ? "date" : "text"}
              value={draft[f.id] ?? ""}
              onChange={(e) => setDraft((d) => ({ ...d, [f.id]: e.target.value }))}
            />
          </div>
        ))}
      </div>
      {error && <p className="error">{error}</p>}
      <div className="tenant-editor-actions">
        <button
          type="button"
          disabled={saving || Object.keys(changed).length === 0}
          onClick={handleSave}
        >
          {saving
            ? "Saving…"
            : Object.keys(changed).length === 0
              ? "No changes"
              : `Save ${Object.keys(changed).length} change${
                  Object.keys(changed).length === 1 ? "" : "s"
                }`}
        </button>
        <button type="button" className="button-subtle" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </div>
  );
}

export default function PropertyDetailPage({
  propertyId,
  onBack,
  onOpenReview,
  onRequestChat,
}: Props) {
  const [property, setProperty] = useState<Property | null>(null);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [leases, setLeases] = useState<Lease[]>([]);
  const [insurance, setInsurance] = useState<InsuranceRecord[]>([]);
  const [documents, setDocuments] = useState<StoredDocument[]>([]);
  const [reminders, setReminders] = useState<Reminder[]>([]);
  const [tab, setTab] = useState<Tab>("overview");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [editingTenantId, setEditingTenantId] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);

  async function loadAll() {
    const [property, tenants, allLeases, insurance, documents] = await Promise.all([
      api.getProperty(propertyId),
      api.getTenants(propertyId),
      api.getLeases(),
      // Insurance is the newest endpoint and the least essential; a failure
      // here shouldn't blank the whole page.
      api.getPropertyInsurance(propertyId).catch(() => [] as InsuranceRecord[]),
      api.listDocuments(propertyId).catch(() => [] as StoredDocument[]),
    ]);
    api
      .listReminders(propertyId)
      .then((rs) => setReminders(rs.filter((r) => r.status === "open")))
      .catch(() => setReminders([]));
    setProperty(property);
    setTenants(tenants);
    setLeases(allLeases.filter((l) => l.property_id === propertyId));
    setInsurance(insurance);
    setDocuments(documents);
  }

  useEffect(() => {
    setLoading(true);
    loadAll()
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [propertyId]);

  async function handleDeleteProperty() {
    if (!property) return;
    const parts = [
      tenants.length && plural(tenants.length, "tenant"),
      leases.length && plural(leases.length, "lease"),
      insurance.length && plural(insurance.length, "insurance record"),
    ].filter(Boolean);
    const also = parts.length ? `\n\nThis also deletes its ${parts.join(", ")}.` : "";
    if (!window.confirm(`Delete ${property.address}?${also}\n\nThe activity log keeps a record of it.`)) return;
    setDeleting(true);
    try {
      await api.deleteProperty(property.property_id);
      onBack();
    } catch (e) {
      window.alert((e as Error).message);
      setDeleting(false);
    }
  }

  async function handleDeleteTenant(tenant: Tenant) {
    const own = leases.filter((l) => l.tenant_ids.length === 1 && l.tenant_ids[0] === tenant.tenant_id).length;
    const also = own ? `\n\nThis also deletes ${own === 1 ? "the lease" : `the ${own} leases`} naming only them.` : "";
    if (!window.confirm(`Delete ${tenant.name}?${also}`)) return;
    try {
      await api.deleteTenant(tenant.tenant_id);
      setEditingTenantId(null);
      await loadAll();
    } catch (e) {
      window.alert((e as Error).message);
    }
  }

  if (loading)
    return (
      <div className="page-skeleton" aria-busy="true">
        <Skeleton width={120} height={14} />
        <Skeleton width="100%" height={180} radius={18} />
        <div className="stat-grid">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="stat-card">
              <Skeleton width="70%" height={40} radius={10} />
            </div>
          ))}
        </div>
      </div>
    );
  if (error) return <p className="error">{error}</p>;
  if (!property) return <p className="error">Property not found.</p>;

  const rows = buildLeaseRows(leases, tenants);
  // The property's headline paperwork state: its furthest-along lease.
  const leaseState = rows.reduce<(typeof rows)[number] | null>(
    (best, r) => (best === null || STATUS_RANK[r.status] > STATUS_RANK[best.status] ? r : best),
    null
  );
  const activeTenants = tenants.filter((t) => t.status !== "past");
  // Server-derived per home, so co-tenants sharing one rent aren't counted twice.
  const monthlyRent = property.rent;
  const depositsHeld = property.deposits_held;
  const leaseEndsIn = leaseState?.leaseEnd ? daysUntil(leaseState.leaseEnd) : null;
  const cityLine = [property.city, property.state, property.postal_code].filter(Boolean).join(", ");
  const coverage = insurance[0];

  const facts: { icon: JSX.Element; label: string; value: string }[] = [
    { icon: <MapPinIcon size={15} />, label: "County", value: property.county || "Not on file" },
    {
      icon: <BuildingIcon size={15} />,
      label: "Units",
      value: `${property.unit_count} unit${property.unit_count === 1 ? "" : "s"}`,
    },
    { icon: <ShieldIcon size={15} />, label: "HOA", value: property.hoa_name || "None" },
    {
      icon: <CarIcon size={15} />,
      label: "Parking",
      value: property.parking_arrangement || "Not specified",
    },
    {
      icon: <BoltIcon size={15} />,
      label: "Utilities note",
      value: property.utilities_split || "Per lease settings",
    },
    { icon: <KeyIcon size={15} />, label: "Keys", value: property.keys_issued || "Not recorded" },
    {
      icon: <DollarIcon size={15} />,
      label: "Key replacement fee",
      value: property.key_replacement_fee || "Not set",
    },
  ];

  return (
    <div className="page-enter">
      <div className="detail-toolbar">
        <button type="button" className="link-button back-link" onClick={onBack}>
          <ChevronLeftIcon />
          All properties
        </button>
        <button
          type="button"
          className="button-secondary button-sm button-danger-quiet"
          onClick={handleDeleteProperty}
          disabled={deleting}
        >
          <TrashIcon size={14} />
          {deleting ? "Deleting…" : "Delete property"}
        </button>
      </div>

      <PropertyCover propertyId={property.property_id} tall>
        <div className="detail-hero">
          <div className="detail-hero-main">
            <span className="detail-hero-eyebrow">
              <MapPinIcon size={13} />
              {cityLine || property.county || "Location not on file"}
            </span>
            <h1>{property.street || property.address}</h1>
            <div className="detail-hero-tags">
              <span className={`cover-pill${activeTenants.length ? " cover-pill-occupied" : ""}`}>
                <span className="status-dot" />
                {activeTenants.length ? "Occupied" : "Vacant"}
              </span>
              {leaseState ? (
                <StatusBadge status={leaseState.status} />
              ) : (
                <span className="status-badge">
                  <span className="status-dot" />
                  No lease
                </span>
              )}
              {property.county && <span className="hero-tag">{property.county} County</span>}
              <span className="hero-tag">{plural(property.unit_count, "unit")}</span>
            </div>
          </div>
        </div>
      </PropertyCover>

      {reminders.length > 0 && (
        <section className="property-reminders">
          <ReminderList
            reminders={reminders}
            properties={[property]}
            onChanged={loadAll}
            onRequestChat={onRequestChat}
            compact
          />
        </section>
      )}

      <div className="stat-grid stat-grid-tight">
        <div className="stat-card">
          <span className="stat-icon stat-icon-amber">
            <DollarIcon />
          </span>
          <div className="stat-body">
            <div className="stat-label">Monthly rent</div>
            <div className="stat-value">{activeTenants.length ? money(monthlyRent) : "—"}</div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon stat-icon-indigo">
            <UsersIcon />
          </span>
          <div className="stat-body">
            <div className="stat-label">Tenants</div>
            <div className="stat-value">{activeTenants.length}</div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon stat-icon-violet">
            <CalendarIcon />
          </span>
          <div className="stat-body">
            <div className="stat-label">Lease ends</div>
            <div className="stat-value stat-value-sm">
              {leaseState?.leaseEnd ? formatDate(leaseState.leaseEnd) : "—"}
            </div>
            {leaseEndsIn !== null && (
              <div className="stat-sub">
                {leaseEndsIn >= 0 ? `in ${plural(leaseEndsIn, "day")}` : `${plural(-leaseEndsIn, "day")} ago`}
              </div>
            )}
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon stat-icon-green">
            <ShieldIcon />
          </span>
          <div className="stat-body">
            <div className="stat-label">Deposits held</div>
            <div className="stat-value">{depositsHeld ? money(depositsHeld) : "—"}</div>
          </div>
        </div>
      </div>

      <div className="tabs" role="tablist">
        {TABS.map((t) => {
          const count =
            t.id === "tenants"
              ? tenants.length
              : t.id === "leases"
                ? leases.length
                : t.id === "insurance"
                  ? insurance.length
                  : t.id === "documents"
                    ? documents.length
                    : null;
          return (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              className={`tab${tab === t.id ? " tab-active" : ""}`}
              onClick={() => setTab(t.id)}
            >
              {t.label}
              {count !== null && count > 0 && <span className="tab-count">{count}</span>}
            </button>
          );
        })}
      </div>

      {tab === "overview" && (
        <div className="overview-grid">
          <section className="card panel">
            <div className="panel-head">
              <h2>Property details</h2>
            </div>
            <dl className="fact-grid">
              {facts.map((f) => (
                <div key={f.label} className="fact-tile">
                  <span className="fact-icon">{f.icon}</span>
                  <div>
                    <dt>{f.label}</dt>
                    <dd>{f.value}</dd>
                  </div>
                </div>
              ))}
            </dl>
            {property.notes && (
              <div className="detail-notes">
                <span className="detail-notes-label">Notes</span>
                {property.notes}
              </div>
            )}
          </section>

          <div className="overview-side">
            <section className="card panel">
              <div className="panel-head">
                <h2>Current lease</h2>
              </div>
              {leaseState ? (
                <div className="lease-summary">
                  <div className="lease-summary-top">
                    <StatusBadge status={leaseState.status} />
                    <span className="lease-summary-rent">{leaseState.rent ? money(leaseState.rent) : "—"}/mo</span>
                  </div>
                  <div className="lease-summary-names">{leaseState.tenantNames.join(" & ")}</div>
                  {leaseState.leaseStart && leaseState.leaseEnd ? (
                    <>
                      <div className="lease-summary-dates">
                        <span>{formatDate(leaseState.leaseStart)}</span>
                        <span>{formatDate(leaseState.leaseEnd)}</span>
                      </div>
                      <TermBar start={leaseState.leaseStart} end={leaseState.leaseEnd} />
                    </>
                  ) : (
                    <span className="term-empty">Term not set</span>
                  )}
                  <button type="button" className="button-secondary button-sm" onClick={() => setTab("leases")}>
                    <FileIcon size={14} />
                    Manage lease
                  </button>
                </div>
              ) : (
                <div className="panel-empty">No tenants yet, so there's no lease to show.</div>
              )}
            </section>

            <section className="card panel">
              <div className="panel-head">
                <h2>Insurance</h2>
              </div>
              {coverage ? (
                <div className="insurance-summary">
                  <span className="insurance-provider">{coverage.provider || "Policy on file"}</span>
                  <span className="insurance-amount">
                    {coverage.coverage_amount ? money(coverage.coverage_amount) : "—"}
                    <span> coverage</span>
                  </span>
                  <span className="cell-sub">
                    {coverage.expiration_date ? `Expires ${formatDate(coverage.expiration_date)}` : "No expiry on file"}
                  </span>
                </div>
              ) : (
                <div className="panel-empty">No policy on file.</div>
              )}
            </section>
          </div>
        </div>
      )}

      {tab === "tenants" &&
        (tenants.length === 0 ? (
          <div className="card">
            <div className="empty-state">
              <span className="empty-state-icon">
                <UsersIcon />
              </span>
              No tenants on this property yet — try “add a tenant” in the chat.
            </div>
          </div>
        ) : (
          <ul className="tenant-grid">
            {tenants.map((t) => (
              <li
                key={t.tenant_id}
                className={`card tenant-card${t.status === "past" ? " tenant-card-past" : ""}${
                  editingTenantId === t.tenant_id ? " tenant-card-editing" : ""
                }`}
              >
                <div className="tenant-list-head">
                  <span className="avatar avatar-lg" style={avatarTint(t.name)}>
                    {initials(t.name)}
                  </span>
                  <div className="tenant-list-main">
                    <div className="tenant-list-name">
                      {t.name}
                      {t.status === "past" && <span className="pill pill-muted">Past</span>}
                      {t.status === "pending" && <span className="pill">Pending</span>}
                    </div>
                    <div className="tenant-contact">
                      <span>
                        <MailIcon size={13} />
                        {t.email || "No email"}
                      </span>
                      <span>
                        <PhoneIcon size={13} />
                        {t.phone || "No phone"}
                      </span>
                    </div>
                  </div>
                  <button
                    type="button"
                    className="icon-button"
                    title={editingTenantId === t.tenant_id ? "Close editor" : "Edit tenant"}
                    aria-label={editingTenantId === t.tenant_id ? "Close editor" : "Edit tenant"}
                    onClick={() =>
                      setEditingTenantId(editingTenantId === t.tenant_id ? null : t.tenant_id)
                    }
                  >
                    <PencilIcon />
                  </button>
                  <button
                    type="button"
                    className="icon-button icon-button-danger"
                    title="Delete tenant"
                    aria-label="Delete tenant"
                    onClick={() => handleDeleteTenant(t)}
                  >
                    <TrashIcon />
                  </button>
                </div>
                {t.lease_start && t.lease_end && (
                  <div className="tenant-term">
                    <TermBar start={t.lease_start} end={t.lease_end} />
                  </div>
                )}
                <dl className="tenant-facts">
                  <div>
                    <dt>Rent</dt>
                    <dd>{t.rent ? money(t.rent) : "—"}</dd>
                  </div>
                  <div>
                    <dt>Deposit</dt>
                    <dd>{t.security_deposit ? money(t.security_deposit) : "—"}</dd>
                  </div>
                  <div>
                    <dt>Term</dt>
                    <dd>
                      {t.lease_start && t.lease_end
                        ? `${formatDate(t.lease_start)} – ${formatDate(t.lease_end)}`
                        : "Not set"}
                    </dd>
                  </div>
                  <div>
                    <dt>Occupants</dt>
                    <dd>{t.occupants || "—"}</dd>
                  </div>
                  <div>
                    <dt>Pets</dt>
                    <dd>{t.pet_policy || "—"}</dd>
                  </div>
                </dl>
                {editingTenantId === t.tenant_id && (
                  <TenantEditor
                    tenant={t}
                    onCancel={() => setEditingTenantId(null)}
                    onSaved={async () => {
                      await loadAll();
                      setEditingTenantId(null);
                    }}
                  />
                )}
              </li>
            ))}
          </ul>
        ))}

      {tab === "leases" && (
        <LeaseTable
          leases={leases}
          tenants={tenants}
          properties={[property]}
          showPropertyColumn={false}
          onOpenReview={onOpenReview}
          onRequestChat={onRequestChat}
          onChanged={loadAll}
          emptyMessage="No tenants on this property yet, so there's nothing to lease."
        />
      )}

      {tab === "insurance" && (
        <div className="card">
          {insurance.length === 0 ? (
            <div className="empty-state">
              <span className="empty-state-icon">
                <ShieldIcon />
              </span>
              No insurance on file for this property yet.
            </div>
          ) : (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Provider</th>
                    <th>Policy number</th>
                    <th>Coverage</th>
                    <th>Effective</th>
                    <th>Expires</th>
                  </tr>
                </thead>
                <tbody>
                  {insurance.map((r) => (
                    <tr key={r.insurance_id}>
                      <td className="cell-primary">{r.provider || "—"}</td>
                      <td>{r.policy_number || "—"}</td>
                      <td>
                        {r.coverage_amount ? money(r.coverage_amount) : "—"}
                      </td>
                      <td className="cell-muted">{r.effective_date ? formatDate(r.effective_date) : "—"}</td>
                      <td className="cell-muted">{r.expiration_date ? formatDate(r.expiration_date) : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {tab === "documents" && (
        <DocumentList
          documents={documents}
          emptyMessage="No documents for this property yet — attach one in the chat (📎) and the assistant will file it here."
        />
      )}

      {tab === "activity" && <ActivityLog propertyId={propertyId} />}
    </div>
  );
}
