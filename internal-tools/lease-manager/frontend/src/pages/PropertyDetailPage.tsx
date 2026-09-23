import { useEffect, useMemo, useState } from "react";
import { InsuranceRecord, Lease, Property, Tenant, api } from "../api/client";
import LeaseTable from "../components/LeaseTable";
import { StatusBadge } from "../components/StatusBadge";
import { STATUS_RANK, buildLeaseRows, initials } from "../lib/leaseRows";
import {
  BoltIcon,
  BuildingIcon,
  CarIcon,
  DollarIcon,
  KeyIcon,
  MapPinIcon,
  ShieldIcon,
} from "../components/icons";

type Tab = "overview" | "tenants" | "leases" | "insurance";

const TABS: { id: Tab; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "tenants", label: "Tenants" },
  { id: "leases", label: "Leases" },
  { id: "insurance", label: "Insurance" },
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
  { id: "rent", label: "Monthly rent ($)", type: "number" },
  { id: "lease_start", label: "Lease start", type: "date" },
  { id: "lease_end", label: "Lease end", type: "date" },
  { id: "security_deposit", label: "Security deposit ($)", type: "number" },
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
  const [tab, setTab] = useState<Tab>("overview");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [editingTenantId, setEditingTenantId] = useState<string | null>(null);

  async function loadAll() {
    const [property, tenants, allLeases, insurance] = await Promise.all([
      api.getProperty(propertyId),
      api.getTenants(propertyId),
      api.getLeases(),
      // Insurance is the newest endpoint and the least essential; a failure
      // here shouldn't blank the whole page.
      api.getPropertyInsurance(propertyId).catch(() => [] as InsuranceRecord[]),
    ]);
    setProperty(property);
    setTenants(tenants);
    setLeases(allLeases.filter((l) => l.property_id === propertyId));
    setInsurance(insurance);
  }

  useEffect(() => {
    setLoading(true);
    loadAll()
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [propertyId]);

  if (loading) return <p className="loading-state">Loading property…</p>;
  if (error) return <p className="error">{error}</p>;
  if (!property) return <p className="error">Property not found.</p>;

  const rows = buildLeaseRows(leases, tenants);
  // The property's headline paperwork state: its furthest-along lease.
  const leaseState = rows.reduce<(typeof rows)[number] | null>(
    (best, r) => (best === null || STATUS_RANK[r.status] > STATUS_RANK[best.status] ? r : best),
    null
  );
  const activeTenants = tenants.filter((t) => t.status !== "past");
  const monthlyRent = activeTenants.reduce((sum, t) => sum + t.rent, 0);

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
    <div>
      <button type="button" className="link-button back-link" onClick={onBack}>
        ← All properties
      </button>

      <div className="page-header detail-header">
        <div>
          <h1>{property.address}</h1>
          <p>
            {activeTenants.length
              ? `${activeTenants.length} tenant${activeTenants.length === 1 ? "" : "s"} · $${monthlyRent.toLocaleString()}/month`
              : "Vacant — no active tenants"}
          </p>
        </div>
        {leaseState ? (
          <StatusBadge status={leaseState.status} />
        ) : (
          <span className="status-badge">
            <span className="status-dot" />
            No lease
          </span>
        )}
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
        <div className="card detail-card">
          <div className="property-meta-grid">
            {facts.map((f) => (
              <div key={f.label} className="property-meta-item">
                {f.icon}
                {f.label}: <strong>{f.value}</strong>
              </div>
            ))}
          </div>
          {property.notes && (
            <>
              <div className="property-card-divider" />
              <p className="detail-notes">{property.notes}</p>
            </>
          )}
        </div>
      )}

      {tab === "tenants" && (
        <div className="card detail-card">
          {tenants.length === 0 ? (
            <div className="empty-state">
              No tenants on this property yet — try “add a tenant” in the chat.
            </div>
          ) : (
            <ul className="tenant-list">
              {tenants.map((t) => (
                <li key={t.tenant_id} className="tenant-list-item">
                  <div className="tenant-list-head">
                    <span className="avatar">{initials(t.name)}</span>
                    <div className="tenant-list-main">
                      <div className="tenant-list-name">
                        {t.name}
                        {t.status === "past" && <span className="pill pill-muted">Past</span>}
                      </div>
                      <div className="tenant-list-sub">
                        {t.email || "no email"} · {t.phone || "no phone"}
                      </div>
                    </div>
                    <button
                      type="button"
                      className="link-button"
                      onClick={() =>
                        setEditingTenantId(editingTenantId === t.tenant_id ? null : t.tenant_id)
                      }
                    >
                      {editingTenantId === t.tenant_id ? "Close" : "Edit"}
                    </button>
                  </div>
                  <dl className="tenant-facts">
                    <div>
                      <dt>Rent</dt>
                      <dd>{t.rent ? `$${t.rent.toLocaleString()}` : "—"}</dd>
                    </div>
                    <div>
                      <dt>Term</dt>
                      <dd>
                        {t.lease_start && t.lease_end
                          ? `${t.lease_start} – ${t.lease_end}`
                          : "Not set"}
                      </dd>
                    </div>
                    <div>
                      <dt>Deposit</dt>
                      <dd>
                        {t.security_deposit ? `$${t.security_deposit.toLocaleString()}` : "—"}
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
          )}
        </div>
      )}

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
        <div className="card detail-card">
          {insurance.length === 0 ? (
            <div className="empty-state">
              No insurance on file. Upload a policy document in the chat and it will be filed here.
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
                        {r.coverage_amount ? `$${r.coverage_amount.toLocaleString()}` : "—"}
                      </td>
                      <td className="cell-muted">{r.effective_date || "—"}</td>
                      <td className="cell-muted">{r.expiration_date || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
