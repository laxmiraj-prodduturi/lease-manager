import { useEffect, useState } from "react";
import { api, Property } from "../api/client";

export default function PropertiesPage() {
  const [properties, setProperties] = useState<Property[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api
      .getProperties()
      .then(setProperties)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  if (loading) {
    return (
      <div>
        <div className="page-header">
          <h1>Properties</h1>
          <p>Your rental portfolio at a glance.</p>
        </div>
        <p className="loading-state">Loading properties…</p>
      </div>
    );
  }

  if (error) return <p className="error">{error}</p>;

  const occupiedCount = properties.filter((p) => p.current_tenants.length > 0).length;
  const monthlyRentTotal = properties.reduce((sum, p) => sum + p.rent, 0);

  return (
    <div>
      <div className="page-header">
        <h1>Properties</h1>
        <p>Your rental portfolio at a glance.</p>
      </div>

      <div className="stat-grid">
        <div className="stat-card">
          <div className="stat-label">Properties</div>
          <div className="stat-value">{properties.length}</div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Occupied</div>
          <div className="stat-value">
            {occupiedCount} / {properties.length}
          </div>
        </div>
        <div className="stat-card">
          <div className="stat-label">Monthly Rent Total</div>
          <div className="stat-value">${monthlyRentTotal.toLocaleString()}</div>
        </div>
      </div>

      <div className="card">
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Address</th>
                <th>Units</th>
                <th>Rent</th>
                <th>Current Tenant(s)</th>
                <th>County</th>
                <th>HOA</th>
                <th>Parking</th>
                <th>Utilities Split</th>
                <th>Keys Issued</th>
                <th>Key Replacement Fee</th>
              </tr>
            </thead>
            <tbody>
              {properties.map((p) => (
                <tr key={p.property_id}>
                  <td>{p.address}</td>
                  <td>{p.unit_count}</td>
                  <td>${p.rent.toLocaleString()}</td>
                  <td>
                    {p.current_tenants.length ? (
                      p.current_tenants.map((name) => (
                        <span key={name} className="pill" style={{ marginRight: "0.35rem" }}>
                          {name}
                        </span>
                      ))
                    ) : (
                      <span className="status-badge">Vacant</span>
                    )}
                  </td>
                  <td>{p.county || "—"}</td>
                  <td>{p.hoa_name || "—"}</td>
                  <td>{p.parking_arrangement || "—"}</td>
                  <td>{p.utilities_split || "—"}</td>
                  <td>{p.keys_issued || "—"}</td>
                  <td>{p.key_replacement_fee || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
