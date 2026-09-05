import { FormEvent, useEffect, useState } from "react";
import { api, Lease, Property, Tenant } from "../api/client";

export default function GenerateLeasePage() {
  const [properties, setProperties] = useState<Property[]>([]);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [propertyId, setPropertyId] = useState("");
  const [selectedTenantIds, setSelectedTenantIds] = useState<string[]>([]);
  const [rent, setRent] = useState("");
  const [leaseStart, setLeaseStart] = useState("");
  const [leaseEnd, setLeaseEnd] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [generatedLease, setGeneratedLease] = useState<Lease | null>(null);

  useEffect(() => {
    api.getProperties().then(setProperties).catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    setSelectedTenantIds([]);
    setGeneratedLease(null);
    if (!propertyId) {
      setTenants([]);
      return;
    }
    api.getTenants(propertyId).then(setTenants).catch((e) => setError(e.message));
    const property = properties.find((p) => p.property_id === propertyId);
    if (property) setRent(String(property.rent));
  }, [propertyId, properties]);

  function toggleTenant(id: string) {
    setSelectedTenantIds((prev) =>
      prev.includes(id) ? prev.filter((t) => t !== id) : [...prev, id]
    );
  }

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    setGeneratedLease(null);
    try {
      const lease = await api.generateLease({
        property_id: propertyId,
        tenant_ids: selectedTenantIds,
        rent: Number(rent),
        lease_start: leaseStart,
        lease_end: leaseEnd,
      });
      setGeneratedLease(lease);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div>
      <h1>Generate Lease Draft</h1>
      <form onSubmit={handleSubmit}>
        <label>
          Property
          <select
            required
            value={propertyId}
            onChange={(e) => setPropertyId(e.target.value)}
          >
            <option value="" disabled>
              Select a property
            </option>
            {properties.map((p) => (
              <option key={p.property_id} value={p.property_id}>
                {p.address}
              </option>
            ))}
          </select>
        </label>

        {tenants.length > 0 && (
          <fieldset>
            <legend>Tenant(s)</legend>
            {tenants.map((t) => (
              <label key={t.tenant_id} style={{ flexDirection: "row", alignItems: "center", gap: "0.5rem" }}>
                <input
                  type="checkbox"
                  checked={selectedTenantIds.includes(t.tenant_id)}
                  onChange={() => toggleTenant(t.tenant_id)}
                />
                {t.name}
              </label>
            ))}
          </fieldset>
        )}

        <label>
          Rent
          <input
            type="number"
            required
            value={rent}
            onChange={(e) => setRent(e.target.value)}
          />
        </label>
        <label>
          Lease Start
          <input
            type="date"
            required
            value={leaseStart}
            onChange={(e) => setLeaseStart(e.target.value)}
          />
        </label>
        <label>
          Lease End
          <input
            type="date"
            required
            value={leaseEnd}
            onChange={(e) => setLeaseEnd(e.target.value)}
          />
        </label>
        <button type="submit" disabled={submitting || selectedTenantIds.length === 0}>
          {submitting ? "Generating…" : "Generate Draft"}
        </button>
        {error && <p className="error">{error}</p>}
      </form>

      {generatedLease && (
        <p>
          Draft created.{" "}
          <a href={api.draftDownloadUrl(generatedLease.lease_id)}>Download lease draft</a>
        </p>
      )}
    </div>
  );
}
