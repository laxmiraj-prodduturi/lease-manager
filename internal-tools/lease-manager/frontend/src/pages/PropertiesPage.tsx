import { useEffect, useState } from "react";
import { api, Lease, Property, Tenant } from "../api/client";
import {
  BoltIcon,
  BuildingIcon,
  CarIcon,
  DollarIcon,
  DoorIcon,
  InboxIcon,
  KeyIcon,
  MapPinIcon,
  ShieldIcon,
} from "../components/icons";

interface Props {
  onOpenReview: (leaseId: string) => void;
}

const STATUS_LABEL: Record<Lease["status"], string> = {
  draft: "Draft",
  final: "Final",
  signed: "Signed",
};

function StatusBadge({ status }: { status: Lease["status"] }) {
  return (
    <span className={`status-badge status-badge-${status}`}>
      <span className="status-dot" />
      {STATUS_LABEL[status]}
    </span>
  );
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}

export default function PropertiesPage({ onOpenReview }: Props) {
  const [properties, setProperties] = useState<Property[]>([]);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [leases, setLeases] = useState<Lease[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [uploadingLeaseId, setUploadingLeaseId] = useState<string | null>(null);

  function loadAll() {
    return Promise.all([api.getProperties(), api.getTenants(), api.getLeases()]).then(
      ([properties, tenants, leases]) => {
        setProperties(properties);
        setTenants(tenants);
        setLeases(leases);
      }
    );
  }

  useEffect(() => {
    loadAll()
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  async function handleUpload(leaseId: string, file: File) {
    setUploadingLeaseId(leaseId);
    try {
      await api.uploadSignedLease(leaseId, file);
      await loadAll();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploadingLeaseId(null);
    }
  }

  if (loading) {
    return (
      <div>
        <div className="page-header">
          <div>
            <h1>Properties</h1>
            <p>Your rental portfolio at a glance.</p>
          </div>
        </div>
        <p className="loading-state">Loading properties…</p>
      </div>
    );
  }

  if (error) return <p className="error">{error}</p>;

  const occupiedCount = properties.filter((p) => p.current_tenants.length > 0).length;
  const monthlyRentTotal = properties.reduce((sum, p) => sum + p.rent, 0);
  const propertyById = new Map(properties.map((p) => [p.property_id, p]));
  const tenantById = new Map(tenants.map((t) => [t.tenant_id, t]));

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Properties</h1>
          <p>Your rental portfolio at a glance.</p>
        </div>
      </div>

      <div className="stat-grid">
        <div className="stat-card">
          <span className="stat-icon stat-icon-indigo">
            <BuildingIcon />
          </span>
          <div>
            <div className="stat-label">Properties</div>
            <div className="stat-value">{properties.length}</div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon stat-icon-green">
            <DoorIcon />
          </span>
          <div>
            <div className="stat-label">Occupied</div>
            <div className="stat-value">
              {occupiedCount} / {properties.length}
            </div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon stat-icon-amber">
            <DollarIcon />
          </span>
          <div>
            <div className="stat-label">Monthly Rent Total</div>
            <div className="stat-value">${monthlyRentTotal.toLocaleString()}</div>
          </div>
        </div>
      </div>

      <div className="property-grid">
        {properties.map((p) => {
          const metaItems: { icon: JSX.Element; label: string; value: string }[] = [];
          if (p.hoa_name) metaItems.push({ icon: <ShieldIcon size={15} />, label: "HOA", value: p.hoa_name });
          if (p.parking_arrangement)
            metaItems.push({ icon: <CarIcon size={15} />, label: "Parking", value: p.parking_arrangement });
          if (p.utilities_split)
            metaItems.push({ icon: <BoltIcon size={15} />, label: "Utilities", value: p.utilities_split });
          if (p.keys_issued)
            metaItems.push({ icon: <KeyIcon size={15} />, label: "Keys", value: p.keys_issued });

          return (
            <div key={p.property_id} className="property-card">
              <div className="property-card-top">
                <div>
                  <div className="property-address">{p.address}</div>
                  <div className="property-subline">
                    <MapPinIcon size={13} />
                    {p.county || "County not on file"} · {p.unit_count} unit
                    {p.unit_count === 1 ? "" : "s"}
                  </div>
                </div>
                {p.current_tenants.length ? (
                  <span className="status-badge status-badge-signed">
                    <span className="status-dot" />
                    Occupied
                  </span>
                ) : (
                  <span className="status-badge">
                    <span className="status-dot" />
                    Vacant
                  </span>
                )}
              </div>

              <div className="property-card-rent">
                {p.current_tenants.length > 0 ? (
                  <>
                    <span className="amount">${p.rent.toLocaleString()}</span>
                    <span className="unit">/ month</span>
                  </>
                ) : (
                  <span className="unit">No rent set — vacant</span>
                )}
              </div>

              {p.current_tenants.length > 0 && (
                <div className="tenant-chip-row">
                  {p.current_tenants.map((name) => (
                    <span key={name} className="pill">
                      {name}
                    </span>
                  ))}
                </div>
              )}

              {metaItems.length > 0 && (
                <>
                  <div className="property-card-divider" />
                  <div className="property-meta-grid">
                    {metaItems.map((item) => (
                      <div key={item.label} className="property-meta-item">
                        {item.icon}
                        {item.label}: <strong>{item.value}</strong>
                      </div>
                    ))}
                  </div>
                </>
              )}
            </div>
          );
        })}
      </div>

      <div className="section-heading">
        <span className="section-icon">
          <InboxIcon size={17} />
        </span>
        <h2>Leases</h2>
      </div>
      <p style={{ margin: "0 0 1rem", color: "var(--text-muted)", fontSize: "0.95rem" }}>
        Every lease generated so far, and where it stands.
      </p>

      <div className="card">
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Property</th>
                <th>Tenant</th>
                <th>Rent</th>
                <th>Term</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {leases.length === 0 && (
                <tr>
                  <td colSpan={6}>
                    <div className="empty-state">
                      <span className="empty-state-icon">
                        <InboxIcon />
                      </span>
                      No leases generated yet — try "generate a lease for..." in the chat.
                    </div>
                  </td>
                </tr>
              )}
              {leases.map((l) => {
                const property = propertyById.get(l.property_id);
                const leaseTenants = l.tenant_ids.map((id) => tenantById.get(id)?.name ?? id);
                const tenantName = leaseTenants.join(" & ") || "—";
                return (
                  <tr key={l.lease_id}>
                    <td className="cell-primary">{property?.address ?? l.property_id}</td>
                    <td>
                      <div className="entity-cell">
                        <span className="avatar">{initials(tenantName)}</span>
                        {tenantName}
                      </div>
                    </td>
                    <td>${l.rent.toLocaleString()}</td>
                    <td className="cell-muted">
                      {l.lease_start} – {l.lease_end}
                    </td>
                    <td>
                      <StatusBadge status={l.status} />
                    </td>
                    <td>
                      <div className="lease-actions">
                        <button type="button" onClick={() => onOpenReview(l.lease_id)}>
                          Review &amp; Finish
                        </button>
                        <a href={api.draftDownloadUrl(l.lease_id)} className="lease-download-link">
                          Download
                        </a>
                        {l.status !== "signed" && (
                          <label className="lease-upload-label">
                            {uploadingLeaseId === l.lease_id ? "Uploading…" : "Upload signed PDF"}
                            <input
                              type="file"
                              accept="application/pdf"
                              disabled={uploadingLeaseId === l.lease_id}
                              onChange={(e) => {
                                const file = e.target.files?.[0];
                                if (file) handleUpload(l.lease_id, file);
                              }}
                            />
                          </label>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
