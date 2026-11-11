import { useState } from "react";
import { api, Lease, TermChoice } from "../api/client";
import { AlertIcon } from "./icons";

/**
 * Where an uploaded signed lease disagrees with the lease on record. The
 * record was left as it was; the owner picks, per term, which value is
 * right. Tenant names can only be acknowledged - renaming or adding a person
 * is done on the tenant, where who they are can be checked.
 */
export default function TermConflicts({ lease, onResolved }: { lease: Lease; onResolved: (lease: Lease) => void }) {
  const [choices, setChoices] = useState<Record<string, TermChoice>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const conflicts = lease.term_conflicts ?? [];
  if (conflicts.length === 0) return null;

  const chosen = Object.keys(choices).length;

  async function save() {
    setSaving(true);
    setError(null);
    try {
      const updated = await api.resolveTermConflicts(lease.lease_id, choices);
      setChoices({});
      onResolved(updated);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  function pick(field: string, choice: TermChoice) {
    setChoices((prev) => ({ ...prev, [field]: choice }));
  }

  return (
    <div className="term-conflicts" role="group" aria-label="Signed lease differs from your records">
      <div className="term-conflicts-head">
        <AlertIcon size={15} />
        <div>
          <strong>The signed lease differs from your records</strong>
          <span>Nothing was changed where they differ. Choose which is right.</span>
        </div>
      </div>
      <ul className="term-conflicts-list">
        {conflicts.map((c) => (
          <li key={c.field}>
            <span className="term-conflicts-label">{c.label}</span>
            {c.can_apply ? (
              <div className="term-conflicts-options" role="radiogroup" aria-label={c.label}>
                <TermOption
                  selected={choices[c.field] === "record"}
                  onClick={() => pick(c.field, "record")}
                  caption="Keep record"
                  value={c.on_file}
                />
                <TermOption
                  selected={choices[c.field] === "document"}
                  onClick={() => pick(c.field, "document")}
                  caption="Use signed lease"
                  value={c.in_document}
                />
              </div>
            ) : (
              <div className="term-conflicts-note">
                <p>
                  On file: <b>{c.on_file}</b>. Signed lease names: <b>{c.in_document}</b>. Fix names or add co-tenants
                  from the tenant records.
                </p>
                <TermOption
                  selected={choices[c.field] === "record"}
                  onClick={() => pick(c.field, "record")}
                  caption="Got it"
                  value="Mark as reviewed"
                />
              </div>
            )}
          </li>
        ))}
      </ul>
      {error && <p className="error">{error}</p>}
      <div className="term-conflicts-actions">
        <button type="button" className="button-sm" disabled={saving || chosen === 0} onClick={save}>
          {saving ? "Saving…" : chosen < conflicts.length && chosen > 0 ? `Save ${chosen} of ${conflicts.length}` : "Save"}
        </button>
      </div>
    </div>
  );
}

function TermOption({
  selected,
  onClick,
  caption,
  value,
}: {
  selected: boolean;
  onClick: () => void;
  caption: string;
  value: string;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      className={`term-option${selected ? " term-option-selected" : ""}`}
      onClick={onClick}
    >
      <span className="term-option-caption">{caption}</span>
      <span className="term-option-value">{value}</span>
    </button>
  );
}
