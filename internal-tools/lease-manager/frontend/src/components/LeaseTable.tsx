import { useState } from "react";
import { api, Lease, Property, Tenant } from "../api/client";
import { InboxIcon } from "./icons";
import { StatusBadge } from "./StatusBadge";
import { LeaseRow, buildLeaseRows, initials } from "../lib/leaseRows";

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
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const propertyById = new Map(properties.map((p) => [p.property_id, p]));
  const rows = buildLeaseRows(leases, tenants);
  const anyOutForSignature = rows.some((r) => r.status === "out_for_signature");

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
      {(anyOutForSignature || error) && (
        <div className="lease-table-bar">
          {error ? <span className="error">{error}</span> : <span />}
          {anyOutForSignature && (
            <button
              type="button"
              className="link-button"
              disabled={refreshing}
              onClick={handleRefreshSignatures}
            >
              {refreshing ? "Checking…" : "Refresh signature status"}
            </button>
          )}
        </div>
      )}
      <div className="card">
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                {showPropertyColumn && <th>Property</th>}
                <th>Tenant</th>
                <th>Rent</th>
                <th>Term</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr>
                  <td colSpan={showPropertyColumn ? 6 : 5}>
                    <div className="empty-state">
                      <span className="empty-state-icon">
                        <InboxIcon />
                      </span>
                      {emptyMessage}
                    </div>
                  </td>
                </tr>
              )}
              {rows.map((row) => {
                const property = propertyById.get(row.propertyId);
                const tenantName = row.tenantNames.join(" & ") || "—";
                const hasTerm = Boolean(row.leaseStart && row.leaseEnd);
                const lease = row.lease;
                return (
                  <tr key={row.key}>
                    {showPropertyColumn && (
                      <td className="cell-primary">{property?.address ?? row.propertyId}</td>
                    )}
                    <td>
                      <div className="entity-cell">
                        <span className="avatar">{initials(tenantName)}</span>
                        {tenantName}
                      </div>
                    </td>
                    <td>{row.rent ? `$${row.rent.toLocaleString()}` : "—"}</td>
                    <td className="cell-muted">
                      {hasTerm ? `${row.leaseStart} – ${row.leaseEnd}` : "Term not set"}
                    </td>
                    <td>
                      <StatusBadge status={row.status} />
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
                    <td>
                      <div className="lease-actions">
                        {lease === null ? (
                          <>
                            <button
                              type="button"
                              disabled={generatingKey === row.key}
                              onClick={() => handleGenerate(row)}
                            >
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
                            <button type="button" onClick={() => onOpenReview(lease.lease_id)}>
                              Review &amp; Finish
                            </button>
                            {/* Sending is offered once the lease is marked
                                ready; a draft still has open questions, and
                                an already-sent one must be voided in
                                SignWell before it can go out again. */}
                            {row.status === "final" && (
                              <button
                                type="button"
                                className="lease-send-button"
                                disabled={sendingLeaseId === lease.lease_id}
                                onClick={() =>
                                  run(setSendingLeaseId, lease.lease_id, () =>
                                    api.sendForSignature(lease.lease_id)
                                  )
                                }
                              >
                                {sendingLeaseId === lease.lease_id
                                  ? "Sending…"
                                  : "Send for signature"}
                              </button>
                            )}
                            <a
                              href={api.draftDownloadUrl(lease.lease_id)}
                              className="lease-download-link"
                            >
                              Download
                            </a>
                            {row.status !== "signed" && (
                              <label className="lease-upload-label">
                                {uploadingLeaseId === lease.lease_id
                                  ? "Uploading…"
                                  : "Upload signed PDF"}
                                <input
                                  type="file"
                                  accept="application/pdf"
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
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
