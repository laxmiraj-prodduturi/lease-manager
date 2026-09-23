import { useEffect, useState } from "react";
import { api, Lease, Property, Tenant } from "../api/client";
import LeaseTable from "../components/LeaseTable";
import { StatusBadge } from "../components/StatusBadge";
import { LeaseRowStatus, STATUS_RANK, buildLeaseRows } from "../lib/leaseRows";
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
  // Hands a request to the chat assistant, opening its panel. Used when a
  // row can't be completed from the table alone (e.g. a tenant with no
  // lease dates) and the assistant needs to collect the missing facts.
  onRequestChat: (message: string) => void;
  onOpenProperty: (propertyId: string) => void;
}

export default function PropertiesPage({
  onOpenReview,
  onRequestChat,
  onOpenProperty,
}: Props) {
  const [properties, setProperties] = useState<Property[]>([]);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [leases, setLeases] = useState<Lease[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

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

  // There's no SignWell webhook, so a signature collected since the last
  // visit is invisible until something polls. Do it once after the first
  // load, and only when there's actually a lease waiting on a signature -
  // an owner with nothing outstanding shouldn't pay for an API round-trip.
  useEffect(() => {
    if (loading || leases.every((l) => l.status !== "out_for_signature")) return;
    let cancelled = false;
    api
      .refreshSignatures()
      .then((fresh) => {
        if (!cancelled) setLeases(fresh);
      })
      // A failed poll is not worth an error banner: the page is still
      // correct, just possibly a signature behind.
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
    // Deliberately keyed on `loading` only - this is a once-per-mount sync,
    // not something to re-run every time `leases` changes (which it does
    // when the poll itself lands).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading]);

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
  const leaseRows = buildLeaseRows(leases, tenants);

  // The furthest-along row per property, so each card can say where its
  // paperwork stands without the owner scrolling to the table.
  const statusByProperty = new Map<string, LeaseRowStatus>();
  for (const row of leaseRows) {
    const current = statusByProperty.get(row.propertyId);
    if (current === undefined || STATUS_RANK[row.status] > STATUS_RANK[current]) {
      statusByProperty.set(row.propertyId, row.status);
    }
  }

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
            <div
              key={p.property_id}
              className="property-card property-card-clickable"
              role="button"
              tabIndex={0}
              onClick={() => onOpenProperty(p.property_id)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onOpenProperty(p.property_id);
                }
              }}
            >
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

              {statusByProperty.has(p.property_id) && (
                <div className="property-lease-status">
                  Lease
                  <StatusBadge status={statusByProperty.get(p.property_id)!} />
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
      <p className="leases-subhead-text">Every lease generated so far, and where it stands.</p>

      <LeaseTable
        leases={leases}
        tenants={tenants}
        properties={properties}
        onOpenReview={onOpenReview}
        onRequestChat={onRequestChat}
        onChanged={loadAll}
      />
    </div>
  );
}
