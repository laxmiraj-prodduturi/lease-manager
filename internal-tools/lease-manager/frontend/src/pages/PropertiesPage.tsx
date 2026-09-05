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

  if (loading) return <p>Loading properties…</p>;
  if (error) return <p className="error">{error}</p>;

  return (
    <div>
      <h1>Properties</h1>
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
              <td>{p.current_tenants.length ? p.current_tenants.join(", ") : "—"}</td>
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
  );
}
