import { FormEvent, useEffect, useState } from "react";
import { api, Property } from "../api/client";

const emptyForm = {
  property_id: "",
  name: "",
  email: "",
  phone: "",
  lease_start: "",
  lease_end: "",
  occupants: "",
  pet_policy: "",
  security_deposit: "",
  move_in_charges_note: "",
};

export default function AddTenantPage() {
  const [properties, setProperties] = useState<Property[]>([]);
  const [form, setForm] = useState(emptyForm);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);

  useEffect(() => {
    api.getProperties().then(setProperties).catch((e) => setError(e.message));
  }, []);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    setSuccess(false);
    try {
      await api.addTenant({
        ...form,
        security_deposit: Number(form.security_deposit) || 0,
      });
      setForm(emptyForm);
      setSuccess(true);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div>
      <h1>Add Tenant</h1>
      <form onSubmit={handleSubmit}>
        <label>
          Property
          <select
            required
            value={form.property_id}
            onChange={(e) => setForm({ ...form, property_id: e.target.value })}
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
        <label>
          Name
          <input
            required
            value={form.name}
            onChange={(e) => setForm({ ...form, name: e.target.value })}
          />
        </label>
        <label>
          Email
          <input
            type="email"
            required
            value={form.email}
            onChange={(e) => setForm({ ...form, email: e.target.value })}
          />
        </label>
        <label>
          Phone
          <input
            required
            value={form.phone}
            onChange={(e) => setForm({ ...form, phone: e.target.value })}
          />
        </label>
        <label>
          Lease Start
          <input
            type="date"
            required
            value={form.lease_start}
            onChange={(e) => setForm({ ...form, lease_start: e.target.value })}
          />
        </label>
        <label>
          Lease End
          <input
            type="date"
            required
            value={form.lease_end}
            onChange={(e) => setForm({ ...form, lease_end: e.target.value })}
          />
        </label>
        <label>
          Occupants
          <input
            placeholder="All household members living in the unit"
            value={form.occupants}
            onChange={(e) => setForm({ ...form, occupants: e.target.value })}
          />
        </label>
        <label>
          Pet Policy
          <input
            placeholder="e.g. No pets allowed, or breed/deposit terms"
            value={form.pet_policy}
            onChange={(e) => setForm({ ...form, pet_policy: e.target.value })}
          />
        </label>
        <label>
          Security Deposit
          <input
            type="number"
            value={form.security_deposit}
            onChange={(e) => setForm({ ...form, security_deposit: e.target.value })}
          />
        </label>
        <label>
          Move-in Charges Note
          <input
            placeholder="e.g. prorated rent, next month's rent, total due"
            value={form.move_in_charges_note}
            onChange={(e) => setForm({ ...form, move_in_charges_note: e.target.value })}
          />
        </label>
        <button type="submit" disabled={submitting}>
          {submitting ? "Adding…" : "Add Tenant"}
        </button>
        {error && <p className="error">{error}</p>}
        {success && <p>Tenant added.</p>}
      </form>
    </div>
  );
}
