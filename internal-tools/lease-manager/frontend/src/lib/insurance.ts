import { InsuranceRecord, PolicyType } from "../api/client";

export const POLICY_TYPE_LABELS: Record<PolicyType, string> = {
  landlord: "Landlord",
  renters: "Renter's",
  umbrella: "Umbrella",
  flood: "Flood",
  earthquake: "Earthquake",
  other: "Other",
};

function today(): string {
  return new Date().toISOString().slice(0, 10);
}

export function isExpired(record: InsuranceRecord): boolean {
  return Boolean(record.expiration_date) && record.expiration_date < today();
}

/**
 * The owner's own policy on the property right now: not replaced, a
 * landlord policy (records from before types were read count as one), and
 * the one that runs latest - never simply whichever was filed first.
 */
export function currentPolicy(records: InsuranceRecord[]): InsuranceRecord | undefined {
  const owners = records.filter((r) => r.status !== "replaced" && (r.policy_type ?? "landlord") === "landlord");
  return [...owners].sort((a, b) => (b.expiration_date || "").localeCompare(a.expiration_date || ""))[0];
}

/** In force first (latest expiry first), then expired, then replaced. */
export function sortPolicies(records: InsuranceRecord[]): InsuranceRecord[] {
  const rank = (r: InsuranceRecord) => (r.status === "replaced" ? 2 : isExpired(r) ? 1 : 0);
  return [...records].sort(
    (a, b) => rank(a) - rank(b) || (b.expiration_date || "").localeCompare(a.expiration_date || "")
  );
}
