// Display helpers shared by the dashboard pages. Dates arrive from the API as
// plain "YYYY-MM-DD" strings; they're parsed as local dates so a lease that
// ends on the 31st doesn't render as the 30th west of UTC.

const DAY_MS = 24 * 60 * 60 * 1000;

export function parseDate(value: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(value ?? "");
  if (!m) return null;
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
}

function startOfToday(): Date {
  const now = new Date();
  return new Date(now.getFullYear(), now.getMonth(), now.getDate());
}

export function formatDate(value: string, opts: { year?: boolean } = {}): string {
  const d = parseDate(value);
  if (!d) return value || "—";
  return d.toLocaleDateString(undefined, {
    month: "short",
    day: "numeric",
    ...(opts.year === false ? {} : { year: "numeric" }),
  });
}

export function money(amount: number): string {
  return `$${Math.round(amount).toLocaleString()}`;
}

export function daysUntil(value: string): number | null {
  const d = parseDate(value);
  if (!d) return null;
  return Math.round((d.getTime() - startOfToday().getTime()) / DAY_MS);
}

export interface TermProgress {
  // 0..1 share of the term already elapsed.
  fraction: number;
  phase: "upcoming" | "active" | "ended";
  // Human summary: "Starts in 12 days", "143 days left", "Ended Mar 1, 2025".
  label: string;
  // True inside the last 60 days - the window where renewal needs a decision.
  endingSoon: boolean;
}

export function termProgress(start: string, end: string): TermProgress | null {
  const s = parseDate(start);
  const e = parseDate(end);
  if (!s || !e || e <= s) return null;
  const today = startOfToday().getTime();
  const fraction = Math.min(1, Math.max(0, (today - s.getTime()) / (e.getTime() - s.getTime())));
  const toStart = Math.round((s.getTime() - today) / DAY_MS);
  const toEnd = Math.round((e.getTime() - today) / DAY_MS);
  if (toStart > 0) {
    return { fraction: 0, phase: "upcoming", label: `Starts in ${plural(toStart, "day")}`, endingSoon: false };
  }
  if (toEnd < 0) {
    return { fraction: 1, phase: "ended", label: `Ended ${formatDate(end)}`, endingSoon: false };
  }
  return {
    fraction,
    phase: "active",
    label: toEnd === 0 ? "Ends today" : `${plural(toEnd, "day")} left`,
    endingSoon: toEnd <= 60,
  };
}

export function plural(n: number, word: string): string {
  return `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
}

// A stable hue per property, so each one keeps the same cover colour across
// visits and pages without anyone having to pick one. The golden-angle step
// spreads near-identical ids (sequential ObjectIds) around the wheel instead
// of bunching them into one shade.
export function propertyHue(id: string): number {
  let h = 0;
  for (let i = 0; i < id.length; i++) h = (h * 31 + id.charCodeAt(i)) >>> 0;
  return Math.round((h * 137.508) % 360);
}

export function greeting(): string {
  const h = new Date().getHours();
  if (h < 12) return "Good morning";
  if (h < 18) return "Good afternoon";
  return "Good evening";
}
