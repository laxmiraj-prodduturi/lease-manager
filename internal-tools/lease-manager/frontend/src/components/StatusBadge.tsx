import { LeaseRowStatus, STATUS_LABEL } from "../lib/leaseRows";

export function StatusBadge({ status }: { status: LeaseRowStatus }) {
  return (
    <span className={`status-badge status-badge-${status}`}>
      <span className="status-dot" />
      {STATUS_LABEL[status]}
    </span>
  );
}
