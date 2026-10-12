import { useEffect, useState } from "react";
import { Property, api } from "../api/client";
import ActivityLog, { ACTOR_LABEL } from "../components/ActivityLog";

// What was changed - the audit log's action categories (property.added,
// lease.signed, ... share "property", "lease", ...).
const CATEGORIES: { id: string; label: string }[] = [
  { id: "property", label: "Properties" },
  { id: "tenant", label: "Tenants" },
  { id: "lease", label: "Leases" },
  { id: "document", label: "Documents" },
  { id: "insurance", label: "Insurance" },
  { id: "settings", label: "Settings" },
];

// Every change across the portfolio, newest first: who made it (you, the
// assistant on your approval, SignWell) and what changed, before and after.
export default function ActivityPage() {
  const [properties, setProperties] = useState<Property[]>([]);
  const [propertyId, setPropertyId] = useState("");
  const [actor, setActor] = useState("");
  const [category, setCategory] = useState("");

  useEffect(() => {
    api
      .getProperties()
      .then(setProperties)
      .catch(() => {
        /* the log still shows; entries just aren't labelled with addresses */
      });
  }, []);

  const filtered = Boolean(propertyId || actor || category);

  return (
    <div className="page-enter">
      <div className="page-header">
        <h1>Activity</h1>
        <p>
          Every change across your portfolio — who made it, and what it was before and after. This history is kept
          permanently, even for records you've since deleted.
        </p>
      </div>

      <div className="document-filters">
        <label>
          Property
          <select value={propertyId} onChange={(e) => setPropertyId(e.target.value)}>
            <option value="">All properties</option>
            {properties.map((p) => (
              <option key={p.property_id} value={p.property_id}>
                {p.street || p.address}
              </option>
            ))}
            <option value="unassigned">Unassigned documents</option>
          </select>
        </label>
        <label>
          Changed by
          <select value={actor} onChange={(e) => setActor(e.target.value)}>
            <option value="">Anyone</option>
            {Object.entries(ACTOR_LABEL).map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label>
          What changed
          <select value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">Everything</option>
            {CATEGORIES.map((c) => (
              <option key={c.id} value={c.id}>
                {c.label}
              </option>
            ))}
          </select>
        </label>
        {filtered && (
          <button
            type="button"
            className="link-button document-count"
            onClick={() => {
              setPropertyId("");
              setActor("");
              setCategory("");
            }}
          >
            Clear filters
          </button>
        )}
      </div>

      <ActivityLog
        propertyId={propertyId || undefined}
        actor={actor || undefined}
        category={category || undefined}
        properties={properties}
        emptyMessage={filtered ? "No activity matches these filters." : "No activity recorded yet."}
      />
    </div>
  );
}
