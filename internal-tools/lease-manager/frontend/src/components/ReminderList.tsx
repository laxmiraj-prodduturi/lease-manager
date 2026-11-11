import { ReactNode, useState } from "react";
import { Property, Reminder, api } from "../api/client";
import { BellIcon, CheckIcon, DollarIcon, FileIcon, ShieldIcon, SparkleIcon, UsersIcon } from "./icons";

// Per rule: its topic, icon, what its date means, and the one follow-up the
// assistant can do about it (the card's main button).
interface RuleView {
  label: string;
  icon: ReactNode;
  dateLabel: string;
  action: string;
  prompt: (r: Reminder, where: string) => string;
}

const RULES: Record<string, RuleView> = {
  lease_ending: {
    label: "Lease",
    icon: <FileIcon size={16} />,
    dateLabel: "Lease ends",
    action: "Plan renewal",
    prompt: (r, where) =>
      `The lease at ${where} ends ${r.event_date}. What are my options - draft a renewal, or send the tenants a reminder?`,
  },
  insurance_expiring: {
    label: "Insurance",
    icon: <ShieldIcon size={16} />,
    dateLabel: "Policy expires",
    action: "File renewal",
    prompt: (r) => `${r.title}. I'll attach the renewed policy here - file it when I do.`,
  },
  insurance_missing: {
    label: "Insurance",
    icon: <ShieldIcon size={16} />,
    dateLabel: "",
    action: "Add policy",
    prompt: (r) => `${r.title}. I'll attach the policy here - please file it.`,
  },
  renters_insurance_missing: {
    label: "Renter's insurance",
    icon: <ShieldIcon size={16} />,
    dateLabel: "",
    action: "Remind tenants",
    prompt: (r) =>
      `${r.title}. Send the tenants a reminder that their lease requires renter's liability insurance naming me, and to send a copy.`,
  },
  renters_insurance_expiring: {
    label: "Renter's insurance",
    icon: <ShieldIcon size={16} />,
    dateLabel: "Policy expires",
    action: "Ask for renewal",
    prompt: (r) => `${r.title}. Send the tenant a reminder to send me their renewed renter's policy.`,
  },
  signature_pending: {
    label: "Signatures",
    icon: <FileIcon size={16} />,
    dateLabel: "Sent",
    action: "Check status",
    prompt: (r) => `${r.title}. Check who still needs to sign and refresh the status.`,
  },
  draft_stale: {
    label: "Draft lease",
    icon: <FileIcon size={16} />,
    dateLabel: "Drafted",
    action: "Finish draft",
    prompt: (r) => `${r.title}. What's left before it can be sent for signature?`,
  },
  move_in_balance: {
    label: "Move-in money",
    icon: <DollarIcon size={16} />,
    dateLabel: "Move-in",
    action: "Remind tenants",
    prompt: (r) => `${r.title}. Send the tenants a reminder about the move-in balance.`,
  },
  tenant_email_missing: {
    label: "Tenant details",
    icon: <UsersIcon size={16} />,
    dateLabel: "Lease starts",
    action: "Add emails",
    prompt: (r) => `${r.title}. ${r.detail} Help me add them.`,
  },
  custom: {
    label: "Your reminder",
    icon: <BellIcon size={16} />,
    dateLabel: "Due",
    action: "Ask assistant",
    prompt: (r) => `Help me with this reminder: ${r.title}. ${r.detail}`,
  },
};

const FALLBACK = RULES.custom;

function shortDate(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
}

function relative(days: number): string {
  if (days < 0) return `${-days} day${days === -1 ? "" : "s"} ago`;
  if (days === 0) return "today";
  if (days === 1) return "tomorrow";
  return `in ${days} days`;
}

// "Lease starts Nov 1, 2026 · in 28 days" - what the date is, not just how far.
function whenLine(r: Reminder, view: RuleView): { date: string; rel: string } | null {
  if (r.status === "snoozed" && r.snoozed_until) return { date: `Snoozed until ${shortDate(r.snoozed_until)}`, rel: "" };
  if (!r.event_date || r.days_left === null) return null;
  return { date: `${view.dateLabel} ${shortDate(r.event_date)}`.trim(), rel: relative(r.days_left) };
}

export function reminderPrompt(r: Reminder, where: string): string {
  return (RULES[r.rule] ?? FALLBACK).prompt(r, where);
}

interface Props {
  reminders: Reminder[];
  properties?: Property[];
  onChanged: () => void;
  onRequestChat?: (text: string) => void;
  onOpenProperty?: (propertyId: string) => void;
  compact?: boolean;
}

export default function ReminderList({ reminders, properties, onChanged, onRequestChat, onOpenProperty, compact }: Props) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const addressOf = new Map((properties ?? []).map((p) => [p.property_id, p.street || p.address]));

  async function act(id: string, work: () => Promise<unknown>) {
    setBusy(id);
    setError(null);
    try {
      await work();
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <>
      {error && <p className="error">{error}</p>}
      <ul className={`reminder-list${compact ? " reminder-list-compact" : ""}`}>
        {reminders.map((r) => {
          const view = RULES[r.rule] ?? FALLBACK;
          const pid = r.property_ids[0];
          const where = pid ? addressOf.get(pid) ?? "" : "";
          const when = whenLine(r, view);
          const tone = r.status === "snoozed" ? "snoozed" : r.severity;
          return (
            <li key={r.reminder_id} className={`reminder reminder-${tone}`}>
              <span className="reminder-icon" aria-hidden="true">
                {view.icon}
              </span>
              <div className="reminder-body">
                <div className="reminder-head">
                  <div className="reminder-heading">
                    <span className="reminder-rule">{view.label}</span>
                    <span className="reminder-title">{r.title}</span>
                  </div>
                  {when && (
                    <div className="reminder-when">
                      <span className="reminder-when-date">{when.date}</span>
                      {when.rel && <span className="reminder-when-rel">{when.rel}</span>}
                    </div>
                  )}
                </div>
                {!compact && r.detail && <p className="reminder-detail">{r.detail}</p>}
                <div className="reminder-actions">
                  {onRequestChat && (
                    <button type="button" className="button-sm" onClick={() => onRequestChat(reminderPrompt(r, where))}>
                      <SparkleIcon size={13} />
                      {view.action}
                    </button>
                  )}
                  {pid && onOpenProperty && !compact && (
                    <button type="button" className="button-secondary button-sm" onClick={() => onOpenProperty(pid)}>
                      Open property
                    </button>
                  )}
                  <span className="reminder-actions-quiet">
                    <button
                      type="button"
                      className="link-button"
                      disabled={busy === r.reminder_id}
                      onClick={() => act(r.reminder_id, () => api.snoozeReminder(r.reminder_id, 7))}
                    >
                      Snooze a week
                    </button>
                    <button
                      type="button"
                      className="link-button"
                      disabled={busy === r.reminder_id}
                      onClick={() => act(r.reminder_id, () => api.dismissReminder(r.reminder_id))}
                    >
                      <CheckIcon size={13} />
                      Dismiss
                    </button>
                  </span>
                </div>
              </div>
            </li>
          );
        })}
      </ul>
    </>
  );
}
