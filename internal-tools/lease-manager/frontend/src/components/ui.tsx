import { CSSProperties, ReactNode } from "react";
import { initials } from "../lib/leaseRows";
import { propertyHue, termProgress } from "../lib/format";
import { HomeIcon } from "./icons";

// Overlapping initials, for co-tenants who share one lease. Past a handful
// the rest collapse into a "+N" chip rather than running off the card.
export function AvatarStack({ names, max = 3, size = "md" }: { names: string[]; max?: number; size?: "sm" | "md" }) {
  const shown = names.slice(0, max);
  const extra = names.length - shown.length;
  return (
    <span className={`avatar-stack avatar-stack-${size}`}>
      {shown.map((n) => (
        <span key={n} className="avatar" title={n} style={avatarTint(n)}>
          {initials(n)}
        </span>
      ))}
      {extra > 0 && <span className="avatar avatar-more">+{extra}</span>}
    </span>
  );
}

// Each person keeps the same avatar colour everywhere they appear.
export function avatarTint(name: string): CSSProperties {
  return { "--hue": propertyHue(name) } as CSSProperties;
}

// Where a lease term stands today, as a thin bar plus a one-line summary.
export function TermBar({ start, end, compact = false }: { start: string; end: string; compact?: boolean }) {
  const p = termProgress(start, end);
  if (!p) return <span className="term-empty">Term not set</span>;
  const tone = p.phase === "ended" ? "ended" : p.endingSoon ? "soon" : p.phase;
  return (
    <div className={`term-bar term-bar-${tone}${compact ? " term-bar-compact" : ""}`}>
      <div className="term-track">
        <div className="term-fill" style={{ width: `${Math.max(p.fraction * 100, 3)}%` }} />
      </div>
      <span className="term-label">{p.label}</span>
    </div>
  );
}

// A generated cover for a property: no photos on file, so each one gets a
// muted tint from a hue derived from its id plus a line-drawn house mark.
export function PropertyCover({
  propertyId,
  children,
  tall = false,
}: {
  propertyId: string;
  children?: ReactNode;
  tall?: boolean;
}) {
  return (
    <div
      className={`property-cover${tall ? " property-cover-tall" : ""}`}
      style={{ "--hue": propertyHue(propertyId) } as CSSProperties}
    >
      <svg className="property-cover-art" viewBox="0 0 200 80" preserveAspectRatio="xMaxYMax slice" aria-hidden>
        <path d="M110 80V46l28-22 28 22v34" />
        <path d="M150 80V58l22-17 22 17v22" />
        <path d="M130 80V62h16v18" />
        <path d="M0 80h200" />
      </svg>
      <span className="property-cover-mark">
        <HomeIcon size={18} />
      </span>
      {children}
    </div>
  );
}

export function Skeleton({ width, height = 14, radius }: { width?: number | string; height?: number; radius?: number }) {
  return <span className="skeleton" style={{ width, height, borderRadius: radius }} />;
}

export function PageSkeleton({ cards = 3 }: { cards?: number }) {
  return (
    <div className="page-skeleton" aria-busy="true" aria-label="Loading">
      <Skeleton width={220} height={30} />
      <Skeleton width={320} height={14} />
      <div className="stat-grid" style={{ marginTop: "1.75rem" }}>
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="stat-card">
            <Skeleton width="60%" height={46} radius={12} />
          </div>
        ))}
      </div>
      <div className="property-grid">
        {Array.from({ length: cards }, (_, i) => (
          <div key={i} className="property-card">
            <Skeleton width="100%" height={92} radius={12} />
            <Skeleton width="70%" height={16} />
            <Skeleton width="40%" height={22} />
          </div>
        ))}
      </div>
    </div>
  );
}
