import { useState } from "react";
import { api, InsuranceRecord, PolicyAction, Tenant } from "../api/client";
import { formatDate, money } from "../lib/format";
import { isExpired, POLICY_TYPE_LABELS, sortPolicies } from "../lib/insurance";
import { AlertIcon, ShieldIcon, UploadIcon } from "./icons";

const ACTION_MESSAGES: Record<PolicyAction, string> = {
  add: "Policy added.",
  renew: "Policy renewed - the previous term is kept in its history.",
  refresh: "That's the policy and term already on record; anything missing was filled in.",
  older: "That's an earlier term than the one on record. Choose below which to keep.",
};

const COVERAGES: { field: keyof InsuranceRecord; label: string }[] = [
  { field: "dwelling_coverage", label: "Dwelling" },
  { field: "liability_coverage", label: "Liability" },
  { field: "personal_property_coverage", label: "Personal property" },
  { field: "loss_of_rent_coverage", label: "Loss of rent" },
  { field: "deductible", label: "Deductible" },
  { field: "premium", label: "Annual premium" },
];

/**
 * The property's policies - the owner's and tenants' renter's - read from
 * the documents they came from. An upload is read before it's stored, and
 * anything questionable about a policy waits here for the owner's choice.
 */
export default function InsurancePanel({
  propertyId,
  records,
  tenants,
  onChanged,
}: {
  propertyId: string;
  records: InsuranceRecord[];
  tenants: Tenant[];
  onChanged: () => void | Promise<void>;
}) {
  const [uploading, setUploading] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const tenantName = new Map(tenants.map((t) => [t.tenant_id, t.name]));

  async function handleUpload(file: File) {
    setUploading(true);
    setNotice(null);
    setError(null);
    try {
      const { action, record } = await api.uploadInsurance(propertyId, file);
      const issues = record.issues.length;
      setNotice(ACTION_MESSAGES[action] + (issues && action !== "older" ? " It needs your decision below." : ""));
      await onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploading(false);
    }
  }

  return (
    <div className="insurance-panel">
      <div className="insurance-panel-bar">
        <p className="cell-sub">Your policy on the property, and tenants' renter's insurance.</p>
        <label className={`button-sm insurance-upload${uploading ? " is-busy" : ""}`}>
          <UploadIcon size={14} />
          {uploading ? "Reading policy…" : "Upload policy"}
          <input
            type="file"
            accept="application/pdf,image/png,image/jpeg"
            hidden
            disabled={uploading}
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file) void handleUpload(file);
            }}
          />
        </label>
      </div>
      {notice && <p className="insurance-notice">{notice}</p>}
      {error && <p className="error">{error}</p>}

      {records.length === 0 ? (
        <div className="card">
          <div className="empty-state">
            <span className="empty-state-icon">
              <ShieldIcon />
            </span>
            No insurance on file for this property yet. Upload the declarations page and it's read for you.
          </div>
        </div>
      ) : (
        <div className="policy-list">
          {sortPolicies(records).map((r) => (
            <PolicyCard
              key={r.insurance_id}
              record={r}
              tenantName={r.tenant_id ? tenantName.get(r.tenant_id) : undefined}
              propertyId={propertyId}
              onChanged={onChanged}
            />
          ))}
        </div>
      )}
    </div>
  );
}

function PolicyCard({
  record: r,
  tenantName,
  propertyId,
  onChanged,
}: {
  record: InsuranceRecord;
  tenantName?: string;
  propertyId: string;
  onChanged: () => void | Promise<void>;
}) {
  const [showHistory, setShowHistory] = useState(false);
  const replaced = r.status === "replaced";
  const expired = isExpired(r);
  const state = replaced ? "Replaced" : expired ? "Expired" : "Active";
  const coverages = COVERAGES.filter((c) => r[c.field]);
  const history = r.history ?? [];

  return (
    <article className={`card policy-card${replaced || expired ? " policy-card-past" : ""}`}>
      <header className="policy-card-head">
        <div className="cell-stack">
          <span className="policy-type">{POLICY_TYPE_LABELS[r.policy_type ?? "landlord"]}</span>
          <strong className="policy-provider">{r.provider || "Policy on file"}</strong>
          <span className="cell-sub">
            {r.policy_number ? `Policy ${r.policy_number}` : "No policy number"}
            {r.policy_type === "renters" && ` · ${tenantName ? `${tenantName}'s` : "No tenant linked"}`}
          </span>
        </div>
        <div className="policy-card-term">
          <span className={`policy-state policy-state-${state.toLowerCase()}`}>{state}</span>
          <span className="cell-sub">
            {r.effective_date ? formatDate(r.effective_date) : "?"} → {r.expiration_date ? formatDate(r.expiration_date) : "?"}
          </span>
        </div>
      </header>

      {coverages.length > 0 ? (
        <dl className="policy-coverages">
          {coverages.map((c) => (
            <div key={c.field}>
              <dt>{c.label}</dt>
              <dd>{money(r[c.field] as number)}</dd>
            </div>
          ))}
        </dl>
      ) : (
        r.coverage_amount > 0 && <p className="policy-headline">{money(r.coverage_amount)} coverage</p>
      )}

      {(r.named_insured?.length > 0 || r.additional_insured?.length > 0 || r.insured_address) && (
        <dl className="policy-parties">
          {r.named_insured?.length > 0 && (
            <div>
              <dt>Named insured</dt>
              <dd>{r.named_insured.join(", ")}</dd>
            </div>
          )}
          {r.additional_insured?.length > 0 && (
            <div>
              <dt>Additional insured</dt>
              <dd>{r.additional_insured.join(", ")}</dd>
            </div>
          )}
          {r.insured_address && (
            <div>
              <dt>Insured location</dt>
              <dd>{r.insured_address}</dd>
            </div>
          )}
        </dl>
      )}

      {r.issues?.length > 0 && <PolicyIssues record={r} propertyId={propertyId} onChanged={onChanged} />}

      {history.length > 0 && (
        <div className="policy-history">
          <button type="button" className="button-ghost button-sm" onClick={() => setShowHistory((v) => !v)}>
            {showHistory ? "Hide" : "Show"} {history.length} earlier term{history.length === 1 ? "" : "s"}
          </button>
          {showHistory && (
            <ul>
              {history.map((h, i) => (
                <li key={i}>
                  {h.effective_date ? formatDate(h.effective_date) : "?"} → {h.expiration_date ? formatDate(h.expiration_date) : "?"}
                  {h.coverage_amount ? ` · ${money(h.coverage_amount)}` : ""}
                  {h.premium ? ` · ${money(h.premium)} premium` : ""}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </article>
  );
}

/** Each open issue on a policy, with the choices it offers. */
function PolicyIssues({
  record,
  propertyId,
  onChanged,
}: {
  record: InsuranceRecord;
  propertyId: string;
  onChanged: () => void | Promise<void>;
}) {
  const [choices, setChoices] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const chosen = Object.keys(choices).length;

  async function save() {
    setSaving(true);
    setError(null);
    try {
      await api.resolveInsurance(propertyId, record.insurance_id, choices);
      setChoices({});
      await onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="term-conflicts" role="group" aria-label="Needs your decision">
      <div className="term-conflicts-head">
        <AlertIcon size={15} />
        <div>
          <strong>Needs your decision</strong>
          <span>Nothing was changed for these. Choose what's right.</span>
        </div>
      </div>
      <ul className="term-conflicts-list policy-issues">
        {record.issues.map((issue) => (
          <li key={issue.kind}>
            <div className="cell-stack">
              <span className="term-conflicts-label">{issue.label}</span>
              <span className="cell-sub">{issue.detail}</span>
            </div>
            <div className="term-conflicts-options" role="radiogroup" aria-label={issue.label}>
              {issue.options.map((o) => (
                <button
                  key={o.id}
                  type="button"
                  role="radio"
                  aria-checked={choices[issue.kind] === o.id}
                  className={`term-option${choices[issue.kind] === o.id ? " term-option-selected" : ""}`}
                  onClick={() => setChoices((prev) => ({ ...prev, [issue.kind]: o.id }))}
                >
                  <span className="term-option-value">{o.label}</span>
                </button>
              ))}
            </div>
          </li>
        ))}
      </ul>
      {error && <p className="error">{error}</p>}
      <div className="term-conflicts-actions">
        <button type="button" className="button-sm" disabled={saving || chosen === 0} onClick={save}>
          {saving ? "Saving…" : "Save"}
        </button>
      </div>
    </div>
  );
}
