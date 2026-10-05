import { useEffect, useState } from "react";
import { AuditEntry, Property, api } from "../api/client";

const PAGE_SIZE = 50;

export const ACTOR_LABEL: Record<AuditEntry["actor"], string> = {
  owner: "You",
  assistant: "Assistant",
  signwell: "SignWell",
  import: "Imported",
};

// Entry timestamps are full UTC instants, unlike the date-only strings
// formatDate handles, so they're shown in the viewer's own time zone.
function formatWhen(ts: string): string {
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function show(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

// An update's details are {field: {from, to}}; anything else (a snapshot of
// a new record) is shown as plain field: value rows.
function detailRows(details: Record<string, any>): { field: string; text: string }[] {
  return Object.entries(details).map(([field, value]) => {
    const label = field.replace(/_/g, " ");
    const isChange = value && typeof value === "object" && "from" in value && "to" in value;
    return { field: label, text: isChange ? `${show(value.from)} → ${show(value.to)}` : show(value) };
  });
}

interface Props {
  // Filters; all optional - with none, it's every change in the portfolio.
  propertyId?: string;
  actor?: string;
  category?: string;
  // When given, each entry names the properties it touched.
  properties?: Property[];
  emptyMessage?: string;
}

export default function ActivityLog({ propertyId, actor, category, properties, emptyMessage }: Props) {
  const addressOf = new Map((properties ?? []).map((p) => [p.property_id, p.street || p.address]));
  const [entries, setEntries] = useState<AuditEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [hasMore, setHasMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function load(before?: string) {
    setLoading(true);
    setError(null);
    try {
      const page = await api.getAuditEntries({ propertyId, actor, category, before, limit: PAGE_SIZE });
      setEntries((prev) => (before ? [...prev, ...page] : page));
      setHasMore(page.length === PAGE_SIZE);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    setEntries([]);
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [propertyId, actor, category]);

  if (!loading && !error && entries.length === 0) {
    return (
      <div className="card">
        <div className="empty-state">{emptyMessage ?? "No activity recorded for this property yet."}</div>
      </div>
    );
  }

  return (
    <div className="card activity-card">
      <ol className="activity-list">
        {entries.map((e) => {
          const rows = detailRows(e.details);
          return (
            <li key={e.entry_id} className="activity-item">
              <span className={`activity-dot activity-dot-${e.actor}`} aria-hidden="true" />
              <div className="activity-body">
                <div className="activity-summary">{e.summary}</div>
                <div className="activity-meta">
                  <span className={`activity-actor activity-actor-${e.actor}`}>{ACTOR_LABEL[e.actor] ?? e.actor}</span>
                  <time dateTime={e.ts}>{formatWhen(e.ts)}</time>
                  {properties &&
                    e.property_ids.map((pid) => (
                      <span key={pid} className="activity-property">
                        {pid === "unassigned" ? "Unassigned" : addressOf.get(pid) ?? "Deleted property"}
                      </span>
                    ))}
                </div>
                {rows.length > 0 && (
                  <details className="activity-details">
                    <summary>Details</summary>
                    <dl>
                      {rows.map((r) => (
                        <div key={r.field}>
                          <dt>{r.field}</dt>
                          <dd>{r.text}</dd>
                        </div>
                      ))}
                    </dl>
                  </details>
                )}
              </div>
            </li>
          );
        })}
      </ol>
      {error && <p className="error">{error}</p>}
      {loading && <p className="activity-loading">Loading…</p>}
      {hasMore && !loading && (
        <button type="button" className="button-secondary button-sm activity-more" onClick={() => load(entries[entries.length - 1].cursor)}>
          Show older activity
        </button>
      )}
    </div>
  );
}
