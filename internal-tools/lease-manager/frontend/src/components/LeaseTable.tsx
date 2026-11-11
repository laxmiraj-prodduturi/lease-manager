import { Fragment, useState } from "react";
import { api, Lease, Property, Tenant } from "../api/client";
import { DownloadIcon, FileIcon, InboxIcon, RefreshIcon, SendIcon, SparkleIcon, TrashIcon, UploadIcon } from "./icons";
import { StatusBadge } from "./StatusBadge";
import TermConflicts from "./TermConflicts";
import { AvatarStack, TermBar } from "./ui";
import { LeaseRow, buildLeaseRows } from "../lib/leaseRows";
import { formatDate, money } from "../lib/format";

type Filter = "all" | "action" | "signing" | "signed";

const FILTERS: { id: Filter; label: string; match: (r: LeaseRow) => boolean }[] = [
  { id: "all", label: "All", match: () => true },
  // Rows the owner has to move forward themselves.
  { id: "action", label: "Needs action", match: (r) => r.status === "none" || r.status === "draft" || r.status === "final" },
  { id: "signing", label: "Out for signature", match: (r) => r.status === "out_for_signature" },
  { id: "signed", label: "Signed", match: (r) => r.status === "signed" },
];

interface LeaseTableProps {
  leases: Lease[];
  tenants: Tenant[];
  properties: Property[];
  // Hidden when the table is already scoped to one property (the drill-down),
  // where repeating the same address on every row says nothing.
  showPropertyColumn?: boolean;
  onOpenReview: (leaseId: string) => void;
  onRequestChat: (message: string) => void;
  // Called after any mutation so the owning page refetches. The table
  // deliberately holds no lease state of its own - two views of the same
  // leases drifting apart is worse than one extra request.
  onChanged: () => void | Promise<void>;
  emptyMessage?: string;
}

/**
 * The leases table, with every action a lease supports: generate a draft for
 * a tenant who has none, send for signature, review, download, and upload a
 * countersigned PDF. Shared by the portfolio list and the per-property
 * drill-down so those two can never disagree about what a lease can do.
 */
export default function LeaseTable({
  leases,
  tenants,
  properties,
  showPropertyColumn = true,
  onOpenReview,
  onRequestChat,
  onChanged,
  emptyMessage = "No tenants yet — add one and its lease will appear here.",
}: LeaseTableProps) {
  const [generatingKey, setGeneratingKey] = useState<string | null>(null);
  const [sendingLeaseId, setSendingLeaseId] = useState<string | null>(null);
  const [uploadingLeaseId, setUploadingLeaseId] = useState<string | null>(null);
  const [deletingLeaseId, setDeletingLeaseId] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<Filter>("all");

  const propertyById = new Map(properties.map((p) => [p.property_id, p]));
  const rows = buildLeaseRows(leases, tenants);
  const anyOutForSignature = rows.some((r) => r.status === "out_for_signature");
  const activeFilter = FILTERS.find((f) => f.id === filter)!;
  const visibleRows = rows.filter(activeFilter.match);

  // Turns a placeholder row into a real draft lease. When the tenant record
  // has no term to generate from, this hands off to the chat assistant
  // instead of failing - it can ask for the dates and generate the lease
  // itself, which is less of a dead end than a disabled button.
  async function handleGenerate(row: LeaseRow) {
    if (!row.leaseStart || !row.leaseEnd) {
      const tenantName = row.tenantNames.join(" & ");
      const address = propertyById.get(row.propertyId)?.address ?? row.propertyId;
      const missing = row.rent ? "lease dates" : "lease dates and rent";
      onRequestChat(
        `Generate a draft lease for ${tenantName} at ${address} ` +
          `(property_id ${row.propertyId}, tenant_ids ${row.tenantIds.join(", ")}). ` +
          `I haven't set the ${missing} for this tenant yet - please ask me for ` +
          `them, save them onto the tenant record, then propose the lease.`
      );
      return;
    }
    setGeneratingKey(row.key);
    setError(null);
    try {
      const lease = await api.generateLease({
        property_id: row.propertyId,
        tenant_ids: row.tenantIds,
        rent: row.rent,
        lease_start: row.leaseStart,
        lease_end: row.leaseEnd,
      });
      await onChanged();
      onOpenReview(lease.lease_id);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setGeneratingKey(null);
    }
  }

  async function run(busy: (v: string | null) => void, id: string, work: () => Promise<unknown>) {
    busy(id);
    setError(null);
    try {
      await work();
      await onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      busy(null);
    }
  }

  function handleDelete(lease: Lease) {
    const warning =
      lease.status === "out_for_signature"
        ? "\n\nIt's out for signature: deleting it here doesn't cancel the SignWell invites - void it in SignWell too."
        : "";
    if (!window.confirm(`Delete this ${lease.status.replace(/_/g, " ")} lease? The tenants stay.${warning}`)) return;
    void run(setDeletingLeaseId, lease.lease_id, () => api.deleteLease(lease.lease_id));
  }

  async function handleRefreshSignatures() {
    setRefreshing(true);
    setError(null);
    try {
      await api.refreshSignatures();
      await onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setRefreshing(false);
    }
  }

  return (
    <>
      {rows.length > 0 && (
        <div className="lease-table-bar">
          <div className="filter-chips" role="tablist" aria-label="Filter leases">
            {FILTERS.map((f) => {
              const count = rows.filter(f.match).length;
              return (
                <button
                  key={f.id}
                  type="button"
                  role="tab"
                  aria-selected={filter === f.id}
                  className={`filter-chip${filter === f.id ? " filter-chip-active" : ""}`}
                  onClick={() => setFilter(f.id)}
                >
                  {f.label}
                  <span className="filter-chip-count">{count}</span>
                </button>
              );
            })}
          </div>
          {anyOutForSignature && (
            <button
              type="button"
              className="button-ghost button-sm"
              disabled={refreshing}
              onClick={handleRefreshSignatures}
            >
              <RefreshIcon size={14} />
              {refreshing ? "Checking…" : "Refresh signatures"}
            </button>
          )}
        </div>
      )}
      {error && <p className="error lease-table-error">{error}</p>}
      <div className="card">
        <div className="table-scroll">
          <table className="lease-table">
            <thead>
              <tr>
                {showPropertyColumn && <th>Property</th>}
                <th>Tenant</th>
                <th>Rent</th>
                <th>Term</th>
                <th>Status</th>
                <th className="th-actions">Actions</th>
              </tr>
            </thead>
            <tbody>
              {visibleRows.length === 0 && (
                <tr className="row-empty">
                  <td colSpan={showPropertyColumn ? 6 : 5}>
                    <div className="empty-state">
                      <span className="empty-state-icon">
                        <InboxIcon />
                      </span>
                      {rows.length === 0 ? emptyMessage : `No leases match “${activeFilter.label}”.`}
                    </div>
                  </td>
                </tr>
              )}
              {visibleRows.map((row) => {
                const property = propertyById.get(row.propertyId);
                const tenantName = row.tenantNames.join(" & ") || "—";
                const hasTerm = Boolean(row.leaseStart && row.leaseEnd);
                const lease = row.lease;
                const conflicts = lease?.term_conflicts ?? [];
                return (
                  <Fragment key={row.key}>
                    <tr className={conflicts.length ? "row-has-conflicts" : undefined}>
                      {showPropertyColumn && (
                        <td data-label="Property">
                          <div className="cell-stack">
                            <span className="cell-primary">{property?.street || property?.address || row.propertyId}</span>
                            {property?.city && (
                              <span className="cell-sub">
                                {property.city}, {property.state}
                              </span>
                            )}
                          </div>
                        </td>
                      )}
                      <td data-label="Tenant">
                        <div className="entity-cell">
                          <AvatarStack names={row.tenantNames.length ? row.tenantNames : ["?"]} size="sm" />
                          <span className="entity-name">{tenantName}</span>
                        </div>
                      </td>
                      <td data-label="Rent" className="cell-money">
                        {row.rent ? money(row.rent) : "—"}
                      </td>
                      <td data-label="Term">
                        {hasTerm ? (
                          <div className="cell-stack cell-term">
                            <span className="cell-sub">
                              {formatDate(row.leaseStart)} → {formatDate(row.leaseEnd)}
                            </span>
                            <TermBar start={row.leaseStart} end={row.leaseEnd} compact />
                          </div>
                        ) : (
                          <span className="term-empty">Term not set</span>
                        )}
                      </td>
                      <td data-label="Status">
                        <StatusBadge status={row.status} />
                        {conflicts.length > 0 && (
                          <span className="term-conflicts-flag">
                            {conflicts.length} difference{conflicts.length === 1 ? "" : "s"} to check
                          </span>
                        )}
                        {row.status === "out_for_signature" &&
                          (lease?.signature_recipients ?? []).length > 0 && (
                            <ul className="signature-progress">
                              {lease!.signature_recipients.map((r) => (
                                <li key={`${r.email}-${r.signing_order}`}>
                                  <span
                                    className={`signature-dot${
                                      r.status === "signed" ? " signature-dot-done" : ""
                                    }`}
                                  />
                                  {r.name}
                                  <em>{r.status || "waiting"}</em>
                                </li>
                              ))}
                            </ul>
                          )}
                      </td>
                      <td data-label="Actions" className="td-actions">
                        <div className={`lease-actions${lease === null ? " lease-actions-stack" : ""}`}>
                          {lease === null ? (
                            <>
                              <button
                                type="button"
                                className="button-sm"
                                disabled={generatingKey === row.key}
                                onClick={() => handleGenerate(row)}
                              >
                                <SparkleIcon size={14} />
                                {generatingKey === row.key ? "Generating…" : "Generate draft"}
                              </button>
                              {!hasTerm && (
                                <span className="lease-action-hint">
                                  No lease dates yet — the assistant will ask
                                </span>
                              )}
                            </>
                          ) : (
                            <>
                              {/* Sending is offered once the lease is marked
                                  ready; a draft still has open questions, and
                                  an already-sent one must be voided in
                                  SignWell before it can go out again. */}
                              {row.status === "final" ? (
                                <button
                                  type="button"
                                  className="button-sm"
                                  disabled={sendingLeaseId === lease.lease_id}
                                  onClick={() =>
                                    run(setSendingLeaseId, lease.lease_id, () =>
                                      api.sendForSignature(lease.lease_id)
                                    )
                                  }
                                >
                                  <SendIcon size={14} />
                                  {sendingLeaseId === lease.lease_id ? "Sending…" : "Send to sign"}
                                </button>
                              ) : (
                                <button
                                  type="button"
                                  className={`button-sm${row.status === "draft" ? "" : " button-secondary"}`}
                                  onClick={() => onOpenReview(lease.lease_id)}
                                >
                                  <FileIcon size={14} />
                                  {row.status === "draft" ? "Review & finish" : "Open"}
                                </button>
                              )}
                              <span className="icon-group">
                                {row.status === "final" && (
                                  <button
                                    type="button"
                                    className="icon-button"
                                    title="Review & finish"
                                    aria-label="Review & finish"
                                    onClick={() => onOpenReview(lease.lease_id)}
                                  >
                                    <FileIcon size={15} />
                                  </button>
                                )}
                                <a
                                  href={api.draftDownloadUrl(lease.lease_id)}
                                  className="icon-button"
                                  title="Download PDF"
                                  aria-label="Download PDF"
                                >
                                  <DownloadIcon size={15} />
                                </a>
                                {row.status !== "signed" && (
                                  <label
                                    className={`icon-button${uploadingLeaseId === lease.lease_id ? " icon-button-busy" : ""}`}
                                    title="Upload signed PDF"
                                    aria-label="Upload signed PDF"
                                  >
                                    <UploadIcon size={15} />
                                    <input
                                      type="file"
                                      accept="application/pdf"
                                      hidden
                                      disabled={uploadingLeaseId === lease.lease_id}
                                      onChange={(e) => {
                                        const file = e.target.files?.[0];
                                        if (file)
                                          run(setUploadingLeaseId, lease.lease_id, () =>
                                            api.uploadSignedLease(lease.lease_id, file)
                                          );
                                      }}
                                    />
                                  </label>
                                )}
                                <button
                                  type="button"
                                  className="icon-button icon-button-danger"
                                  title="Delete lease"
                                  aria-label="Delete lease"
                                  disabled={deletingLeaseId === lease.lease_id}
                                  onClick={() => handleDelete(lease)}
                                >
                                  <TrashIcon />
                                </button>
                              </span>
                            </>
                          )}
                        </div>
                      </td>
                    </tr>
                    {lease && conflicts.length > 0 && (
                      <tr className="row-conflicts">
                        <td colSpan={showPropertyColumn ? 6 : 5}>
                          <TermConflicts lease={lease} onResolved={() => onChanged()} />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
