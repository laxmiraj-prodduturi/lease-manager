import { Property, StoredDocument, api } from "../api/client";
import { DownloadIcon, FileIcon, InboxIcon } from "./icons";
import { formatDate } from "../lib/format";

export const DOCUMENT_TYPE_LABEL: Record<string, string> = {
  insurance: "Insurance",
  signed_lease: "Signed lease",
  lease_draft: "Lease draft",
  receipt: "Receipt",
  inspection: "Inspection",
  notice: "Notice",
  other: "Other",
};

const SOURCE_LABEL: Record<string, string> = {
  chat: "Chat upload",
  upload: "Upload button",
  signwell: "SignWell",
};

export const UNASSIGNED = "unassigned";

// Filing times are UTC instants; show them on the viewer's local date.
function formatFiled(ts: string): string {
  const d = new Date(ts);
  return Number.isNaN(d.getTime())
    ? ts
    : d.toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

// Who and until when, in one line: "Jane Doe & Raj Kumar · Ends Feb 28, 2027".
function keyFacts(d: StoredDocument): string {
  const f = d.key_facts ?? {};
  const parts =
    d.document_type === "insurance"
      ? [f.insurer, f.expires && `Expires ${formatDate(f.expires)}`]
      : [f.tenants?.length ? f.tenants.join(" & ") : "", f.lease_end && `Ends ${formatDate(f.lease_end)}`];
  return parts.filter(Boolean).join(" · ");
}

function formatSize(bytes: number): string {
  if (!bytes) return "—";
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

interface Props {
  documents: StoredDocument[];
  // When given, a Property column names each document's property.
  properties?: Property[];
  emptyMessage?: string;
}

// Filed documents as a table, newest first. Files open through the API,
// which redirects to a short-lived private S3 link - nothing is public.
export default function DocumentList({ documents, properties, emptyMessage }: Props) {
  const addressOf = new Map((properties ?? []).map((p) => [p.property_id, p.street || p.address]));

  if (documents.length === 0) {
    return (
      <div className="card">
        <div className="empty-state">
          <span className="empty-state-icon">
            <InboxIcon />
          </span>
          {emptyMessage ?? "No documents yet — attach one in the chat (📎) and the assistant will file it here."}
        </div>
      </div>
    );
  }

  return (
    <div className="card">
      <div className="table-scroll">
        <table className="document-table">
          <thead>
            <tr>
              <th>Document</th>
              <th>Type</th>
              {properties && <th>Property</th>}
              <th>Filed</th>
              <th>Size</th>
              <th className="th-actions">Open</th>
            </tr>
          </thead>
          <tbody>
            {documents.map((d) => (
              <tr key={d.document_id}>
                <td data-label="Document">
                  <div className="document-name">
                    <FileIcon size={15} />
                    <div className="cell-stack">
                      <a href={api.documentFileUrl(d.document_id)} target="_blank" rel="noreferrer" className="cell-primary">
                        {d.file_name}
                      </a>
                      {keyFacts(d) && <span className="cell-sub">{keyFacts(d)}</span>}
                    </div>
                  </div>
                </td>
                <td data-label="Type">
                  <span className={`pill document-type document-type-${d.document_type}`}>
                    {DOCUMENT_TYPE_LABEL[d.document_type] ?? d.document_type}
                  </span>
                </td>
                {properties && (
                  <td data-label="Property">
                    {d.property_id === UNASSIGNED ? (
                      <span className="pill pill-muted">Unassigned</span>
                    ) : (
                      addressOf.get(d.property_id) ?? d.property_id
                    )}
                  </td>
                )}
                <td data-label="Filed" className="cell-muted">
                  <div className="cell-stack">
                    <span>{d.filed_at ? formatFiled(d.filed_at) : "—"}</span>
                    {d.source && <span className="cell-sub">{SOURCE_LABEL[d.source] ?? d.source}</span>}
                  </div>
                </td>
                <td data-label="Size" className="cell-muted">
                  {formatSize(d.size)}
                </td>
                <td data-label="Open" className="td-actions">
                  <span className="icon-group">
                    <a
                      href={api.documentFileUrl(d.document_id)}
                      target="_blank"
                      rel="noreferrer"
                      className="icon-button"
                      title="View"
                      aria-label={`View ${d.file_name}`}
                    >
                      <FileIcon size={15} />
                    </a>
                    <a
                      href={api.documentFileUrl(d.document_id, true)}
                      className="icon-button"
                      title="Download"
                      aria-label={`Download ${d.file_name}`}
                    >
                      <DownloadIcon size={15} />
                    </a>
                  </span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
