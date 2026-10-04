import { Lease, Tenant } from "../api/client";

// "none" is not a stored lease status - it's a tenant who exists but has no
// lease document yet. Showing that as a real row (rather than nothing at
// all) is the point: adding a tenant should immediately be visible as an
// open item, and the row turns into "Draft" once a lease is generated for
// them.
export type LeaseRowStatus = Lease["status"] | "none";

export const STATUS_LABEL: Record<LeaseRowStatus, string> = {
  none: "No lease",
  draft: "Draft",
  final: "Final",
  out_for_signature: "Out for signature",
  signed: "Signed",
};

// One line in the Leases table: either a real lease, or a placeholder for
// co-tenants who have no lease yet (lease === null).
export interface LeaseRow {
  key: string;
  lease: Lease | null;
  status: LeaseRowStatus;
  propertyId: string;
  tenantIds: string[];
  tenantNames: string[];
  rent: number;
  leaseStart: string;
  leaseEnd: string;
}

// Ranked so a property card can show its furthest-along lease - a signed
// lease is the property's real state even if an older draft still exists.
export const STATUS_RANK: Record<LeaseRowStatus, number> = {
  none: 0,
  draft: 1,
  final: 2,
  out_for_signature: 3,
  signed: 4,
};

export function buildLeaseRows(leases: Lease[], tenants: Tenant[]): LeaseRow[] {
  const tenantById = new Map(tenants.map((t) => [t.tenant_id, t]));
  const rows: LeaseRow[] = leases.map((l) => ({
    key: l.lease_id,
    lease: l,
    status: l.status,
    propertyId: l.property_id,
    tenantIds: l.tenant_ids,
    tenantNames: l.tenant_ids.map((id) => tenantById.get(id)?.name ?? id),
    rent: l.rent,
    leaseStart: l.lease_start,
    leaseEnd: l.lease_end,
  }));

  const onALease = new Set(leases.flatMap((l) => l.tenant_ids));
  // Co-tenants sharing a property *and* an identical term are one
  // agreement, so they group into a single placeholder row - the same
  // shape the generated lease will have. Differing dates stay separate
  // rather than inventing a term that covers both.
  const groups = new Map<string, Tenant[]>();
  for (const t of tenants) {
    if (onALease.has(t.tenant_id) || t.status === "past") continue;
    const key = `${t.property_id}|${t.lease_start}|${t.lease_end}`;
    groups.set(key, [...(groups.get(key) ?? []), t]);
  }

  for (const [key, group] of groups) {
    rows.push({
      key: `pending-${key}`,
      lease: null,
      status: "none",
      propertyId: group[0].property_id,
      tenantIds: group.map((t) => t.tenant_id),
      tenantNames: group.map((t) => t.name),
      // Co-tenants share one rent for the home and each records it in
      // full, so it's not added up - matching how Property.rent is computed.
      rent: Math.max(...group.map((t) => t.rent)),
      leaseStart: group[0].lease_start,
      leaseEnd: group[0].lease_end,
    });
  }

  // Unleased tenants first - they're the rows that need action.
  return rows.sort((a, b) => STATUS_RANK[a.status] - STATUS_RANK[b.status]);
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}
