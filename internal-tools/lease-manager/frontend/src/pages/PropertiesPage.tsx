import { useEffect, useState } from "react";
import { api, Lease, Property, Tenant } from "../api/client";
import LeaseTable from "../components/LeaseTable";
import { StatusBadge } from "../components/StatusBadge";
import { AvatarStack, PageSkeleton, PropertyCover, TermBar } from "../components/ui";
import { LeaseRow, LeaseRowStatus, STATUS_LABEL, STATUS_RANK, buildLeaseRows } from "../lib/leaseRows";
import { greeting, money, plural, termProgress } from "../lib/format";
import {
  AlertIcon,
  ArrowRightIcon,
  BoltIcon,
  BuildingIcon,
  CalendarIcon,
  CarIcon,
  CheckIcon,
  DollarIcon,
  DoorIcon,
  FileIcon,
  InboxIcon,
  KeyIcon,
  MapPinIcon,
  PlusIcon,
  SendIcon,
  ShieldIcon,
} from "../components/icons";

interface Props {
  onOpenReview: (leaseId: string) => void;
  // Hands a request to the chat assistant, opening its panel. Used when a
  // row can't be completed from the table alone (e.g. a tenant with no
  // lease dates) and the assistant needs to collect the missing facts.
  onRequestChat: (message: string) => void;
  onOpenProperty: (propertyId: string) => void;
  onAddProperty: () => void;
  ownerName: string;
}

// Pipeline order, left to right: where a lease starts and where it ends up.
const PIPELINE: LeaseRowStatus[] = ["none", "draft", "final", "out_for_signature", "signed"];

interface ActionItem {
  key: string;
  tone: "warning" | "accent" | "danger" | "muted";
  icon: JSX.Element;
  title: string;
  detail: string;
  cta: string;
  onClick: () => void;
}

export default function PropertiesPage({
  onOpenReview,
  onRequestChat,
  onOpenProperty,
  onAddProperty,
  ownerName,
}: Props) {
  const [properties, setProperties] = useState<Property[]>([]);
  const [tenants, setTenants] = useState<Tenant[]>([]);
  const [leases, setLeases] = useState<Lease[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  function loadAll() {
    return Promise.all([api.getProperties(), api.getTenants(), api.getLeases()]).then(
      ([properties, tenants, leases]) => {
        setProperties(properties);
        setTenants(tenants);
        setLeases(leases);
      }
    );
  }

  useEffect(() => {
    loadAll()
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  // There's no SignWell webhook, so a signature collected since the last
  // visit is invisible until something polls. Do it once after the first
  // load, and only when there's actually a lease waiting on a signature -
  // an owner with nothing outstanding shouldn't pay for an API round-trip.
  useEffect(() => {
    if (loading || leases.every((l) => l.status !== "out_for_signature")) return;
    let cancelled = false;
    api
      .refreshSignatures()
      .then((fresh) => {
        if (!cancelled) setLeases(fresh);
      })
      // A failed poll is not worth an error banner: the page is still
      // correct, just possibly a signature behind.
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
    // Deliberately keyed on `loading` only - this is a once-per-mount sync,
    // not something to re-run every time `leases` changes (which it does
    // when the poll itself lands).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading]);

  if (loading) return <PageSkeleton />;

  if (error) return <p className="error">{error}</p>;

  const occupiedCount = properties.filter((p) => p.current_tenants.length > 0).length;
  const monthlyRentTotal = properties.reduce((sum, p) => sum + p.rent, 0);
  const unitTotal = properties.reduce((sum, p) => sum + p.unit_count, 0);
  const propertyById = new Map(properties.map((p) => [p.property_id, p]));
  const leaseRows = buildLeaseRows(leases, tenants);
  const occupancyPct = properties.length ? Math.round((occupiedCount / properties.length) * 100) : 0;
  const signedCount = leaseRows.filter((r) => r.status === "signed").length;
  const coveragePct = leaseRows.length ? Math.round((signedCount / leaseRows.length) * 100) : 0;

  // The furthest-along row per property, so each card can say where its
  // paperwork stands without the owner scrolling to the table.
  const rowByProperty = new Map<string, LeaseRow>();
  for (const row of leaseRows) {
    const current = rowByProperty.get(row.propertyId);
    if (current === undefined || STATUS_RANK[row.status] > STATUS_RANK[current.status]) {
      rowByProperty.set(row.propertyId, row);
    }
  }

  const pipelineCounts = PIPELINE.map((status) => ({
    status,
    count: leaseRows.filter((r) => r.status === status).length,
  }));

  // Everything the owner should do next, most urgent first: a tenant with no
  // lease at all outranks a draft, which outranks a lease that's merely
  // waiting on someone else's signature.
  const actionItems: ActionItem[] = [];
  for (const row of leaseRows) {
    const address = propertyById.get(row.propertyId)?.street || propertyById.get(row.propertyId)?.address || "";
    const who = row.tenantNames.join(" & ");
    if (row.status === "none") {
      actionItems.push({
        key: row.key,
        tone: "warning",
        icon: <AlertIcon />,
        title: `No lease for ${who}`,
        detail: address,
        cta: "Open",
        onClick: () => onOpenProperty(row.propertyId),
      });
    } else if (row.status === "draft" && row.lease) {
      const leaseId = row.lease.lease_id;
      actionItems.push({
        key: row.key,
        tone: "accent",
        icon: <FileIcon />,
        title: `Finish the draft for ${who}`,
        detail: address,
        cta: "Review",
        onClick: () => onOpenReview(leaseId),
      });
    } else if (row.status === "final") {
      actionItems.push({
        key: row.key,
        tone: "accent",
        icon: <SendIcon />,
        title: `Send ${who}'s lease for signature`,
        detail: address,
        cta: "Open",
        onClick: () => onOpenProperty(row.propertyId),
      });
    } else if (row.status === "out_for_signature") {
      const waiting = (row.lease?.signature_recipients ?? []).filter((r) => r.status !== "signed").length;
      actionItems.push({
        key: row.key,
        tone: "muted",
        icon: <SendIcon />,
        title: waiting ? `Waiting on ${plural(waiting, "signature")}` : "Awaiting signatures",
        detail: `${who} · ${address}`,
        cta: "View",
        onClick: () => onOpenProperty(row.propertyId),
      });
    } else if (row.status === "signed") {
      const term = termProgress(row.leaseStart, row.leaseEnd);
      if (term?.endingSoon) {
        actionItems.push({
          key: row.key,
          tone: "danger",
          icon: <CalendarIcon />,
          title: `${who}'s lease: ${term.label}`,
          detail: `${address} · plan the renewal`,
          cta: "Open",
          onClick: () => onOpenProperty(row.propertyId),
        });
      }
    }
  }
  const toneRank = { warning: 0, danger: 1, accent: 2, muted: 3 };
  actionItems.sort((a, b) => toneRank[a.tone] - toneRank[b.tone]);
  const urgentCount = actionItems.filter((a) => a.tone !== "muted").length;

  const today = new Date().toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });

  return (
    <div className="page-enter">
      <header className="dash-header">
        <div>
          <span className="eyebrow">{today}</span>
          <h1>
            {greeting()}, {ownerName.split(" ")[0]}
          </h1>
          <p>
            {urgentCount
              ? `${plural(urgentCount, "item")} across your portfolio need${urgentCount === 1 ? "s" : ""} your attention.`
              : "Everything is in order across your portfolio."}
          </p>
        </div>
        <button type="button" className="button-primary" onClick={onAddProperty}>
          <PlusIcon size={16} />
          Add property
        </button>
      </header>

      <div className="stat-grid">
        <div className="stat-card">
          <span className="stat-icon stat-icon-indigo">
            <BuildingIcon />
          </span>
          <div className="stat-body">
            <div className="stat-label">Properties</div>
            <div className="stat-value">{properties.length}</div>
            <div className="stat-sub">{plural(unitTotal, "unit")} in total</div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon stat-icon-green">
            <DoorIcon />
          </span>
          <div className="stat-body">
            <div className="stat-label">Occupancy</div>
            <div className="stat-value">
              {occupancyPct}%
              <span className="stat-value-sub">
                {occupiedCount}/{properties.length}
              </span>
            </div>
            <div className="meter meter-green">
              <span style={{ width: `${occupancyPct}%` }} />
            </div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon stat-icon-amber">
            <DollarIcon />
          </span>
          <div className="stat-body">
            <div className="stat-label">Monthly rent</div>
            <div className="stat-value">{money(monthlyRentTotal)}</div>
            <div className="stat-sub">{money(monthlyRentTotal * 12)} a year</div>
          </div>
        </div>
        <div className="stat-card">
          <span className="stat-icon stat-icon-violet">
            <CheckIcon size={18} />
          </span>
          <div className="stat-body">
            <div className="stat-label">Leases signed</div>
            <div className="stat-value">
              {coveragePct}%
              <span className="stat-value-sub">
                {signedCount}/{leaseRows.length}
              </span>
            </div>
            <div className="meter meter-violet">
              <span style={{ width: `${coveragePct}%` }} />
            </div>
          </div>
        </div>
      </div>

      <div className="dash-panels">
        <section className="card panel">
          <div className="panel-head">
            <h2>Needs attention</h2>
            {actionItems.length > 0 && <span className="count-chip">{actionItems.length}</span>}
          </div>
          {actionItems.length === 0 ? (
            <div className="panel-empty">
              <span className="panel-empty-icon">
                <CheckIcon size={20} />
              </span>
              {leaseRows.length
                ? "All caught up — every tenant has a signed lease."
                : "Nothing to do yet — add a tenant to get started."}
            </div>
          ) : (
            <ul className="action-list">
              {actionItems.slice(0, 6).map((item) => (
                <li key={item.key}>
                  <button type="button" className="action-item" onClick={item.onClick}>
                    <span className={`action-icon action-icon-${item.tone}`}>{item.icon}</span>
                    <span className="action-text">
                      <span className="action-title">{item.title}</span>
                      <span className="action-detail">{item.detail}</span>
                    </span>
                    <span className="action-cta">
                      {item.cta}
                      <ArrowRightIcon size={14} />
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="card panel">
          <div className="panel-head">
            <h2>Lease pipeline</h2>
            <span className="panel-sub">{plural(leaseRows.length, "agreement")}</span>
          </div>
          <div className="pipeline-bar" role="img" aria-label="Lease status breakdown">
            {pipelineCounts
              .filter((c) => c.count > 0)
              .map((c) => (
                <span
                  key={c.status}
                  className={`pipeline-seg pipeline-${c.status}`}
                  style={{ flexGrow: c.count }}
                  title={`${STATUS_LABEL[c.status]}: ${c.count}`}
                />
              ))}
          </div>
          <ul className="pipeline-legend">
            {pipelineCounts.map((c) => (
              <li key={c.status} className={c.count === 0 ? "pipeline-zero" : undefined}>
                <span className={`pipeline-swatch pipeline-${c.status}`} />
                <span className="pipeline-name">{STATUS_LABEL[c.status]}</span>
                <span className="pipeline-count">{c.count}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>

      <div className="section-heading">
        <span className="section-icon">
          <BuildingIcon size={17} />
        </span>
        <h2>Properties</h2>
        <span className="count-chip">{properties.length}</span>
      </div>

      <div className="property-grid">
        {properties.map((p) => {
          const metaItems: { icon: JSX.Element; label: string; value: string }[] = [];
          if (p.hoa_name) metaItems.push({ icon: <ShieldIcon size={14} />, label: "HOA", value: p.hoa_name });
          if (p.parking_arrangement)
            metaItems.push({ icon: <CarIcon size={14} />, label: "Parking", value: p.parking_arrangement });
          if (p.utilities_split)
            metaItems.push({ icon: <BoltIcon size={14} />, label: "Utilities", value: p.utilities_split });
          if (p.keys_issued)
            metaItems.push({ icon: <KeyIcon size={14} />, label: "Keys", value: p.keys_issued });
          const occupied = p.current_tenants.length > 0;
          const row = rowByProperty.get(p.property_id);
          const cityLine = [p.city, p.state].filter(Boolean).join(", ");

          return (
            <div
              key={p.property_id}
              className={`property-card property-card-clickable${occupied ? "" : " property-card-vacant"}`}
              role="button"
              tabIndex={0}
              onClick={() => onOpenProperty(p.property_id)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onOpenProperty(p.property_id);
                }
              }}
            >
              <PropertyCover propertyId={p.property_id}>
                <span className={`cover-pill${occupied ? " cover-pill-occupied" : ""}`}>
                  <span className="status-dot" />
                  {occupied ? "Occupied" : "Vacant"}
                </span>
              </PropertyCover>

              <div className="property-card-body">
                <div>
                  <div className="property-address">{p.street || p.address}</div>
                  <div className="property-subline">
                    <MapPinIcon size={13} />
                    {cityLine || p.county || "Location not on file"}
                    {p.county && cityLine ? ` · ${p.county} County` : ""}
                    {` · ${plural(p.unit_count, "unit")}`}
                  </div>
                </div>

                <div className="property-card-rent">
                  {occupied ? (
                    <>
                      <span className="amount">{money(p.rent)}</span>
                      <span className="unit">/ month</span>
                    </>
                  ) : (
                    <span className="unit">No rent coming in — vacant</span>
                  )}
                </div>

                {occupied && (
                  <div className="tenant-row">
                    <AvatarStack names={p.current_tenants} size="sm" />
                    <span className="tenant-row-names">{p.current_tenants.join(", ")}</span>
                  </div>
                )}

                {row && (
                  <div className="property-lease-status">
                    <div className="property-lease-status-top">
                      <span>Lease</span>
                      <StatusBadge status={row.status} />
                    </div>
                    {row.leaseStart && row.leaseEnd && <TermBar start={row.leaseStart} end={row.leaseEnd} compact />}
                  </div>
                )}

                {metaItems.length > 0 && (
                  <div className="meta-chips">
                    {metaItems.map((item) => (
                      <span key={item.label} className="meta-chip" title={`${item.label}: ${item.value}`}>
                        {item.icon}
                        {item.value}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            </div>
          );
        })}
        <button type="button" className="property-card-add" onClick={onAddProperty}>
          <span className="property-card-add-icon">
            <PlusIcon size={20} />
          </span>
          Add a property
        </button>
      </div>

      <div className="section-heading">
        <span className="section-icon">
          <InboxIcon size={17} />
        </span>
        <h2>Leases</h2>
      </div>
      <p className="leases-subhead-text">Every lease generated so far, and where it stands.</p>

      <LeaseTable
        leases={leases}
        tenants={tenants}
        properties={properties}
        onOpenReview={onOpenReview}
        onRequestChat={onRequestChat}
        onChanged={loadAll}
      />
    </div>
  );
}
