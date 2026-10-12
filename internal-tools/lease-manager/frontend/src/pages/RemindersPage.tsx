import { FormEvent, useEffect, useState } from "react";
import { Property, Reminder, api } from "../api/client";
import ReminderList from "../components/ReminderList";
import { CheckIcon } from "../components/icons";
import { PageSkeleton } from "../components/ui";

interface Props {
  onRequestChat: (text: string) => void;
  onOpenProperty: (propertyId: string) => void;
  onChanged: () => void;
}

const GROUPS: { id: string; title: string; hint: string; match: (r: Reminder) => boolean }[] = [
  {
    id: "overdue",
    title: "Overdue",
    hint: "Past their date",
    match: (r) => r.status === "open" && r.severity === "overdue",
  },
  {
    id: "todo",
    title: "To do",
    hint: "Missing information - no deadline, but worth sorting out",
    match: (r) => r.status === "open" && r.severity === "todo",
  },
  {
    id: "soon",
    title: "Next two weeks",
    hint: "Due within 14 days",
    match: (r) => r.status === "open" && r.severity === "soon",
  },
  {
    id: "upcoming",
    title: "Coming up",
    hint: "Further out",
    match: (r) => r.status === "open" && r.severity === "upcoming",
  },
  { id: "snoozed", title: "Snoozed", hint: "Back on their own", match: (r) => r.status === "snoozed" },
];

const EXAMPLES = [
  "What needs attention?",
  "Remind me Nov 1 to check the HOA bill",
  "Send the Fremont tenants a reminder that their lease starts Nov 1",
];

// Everything that needs the owner's attention. Reminders come from the
// records (lease end dates, insurance expirations, ...) and clear
// themselves once dealt with; the owner can add their own too - here, or by
// asking the assistant ("remind me Nov 1 to ...").
export default function RemindersPage({ onRequestChat, onOpenProperty, onChanged }: Props) {
  const [reminders, setReminders] = useState<Reminder[]>([]);
  const [properties, setProperties] = useState<Property[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [propertyId, setPropertyId] = useState("");
  const [adding, setAdding] = useState(false);

  async function load() {
    try {
      const [rs, ps] = await Promise.all([api.listReminders(), api.getProperties()]);
      setReminders(rs);
      setProperties(ps);
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleAdd(e: FormEvent) {
    e.preventDefault();
    if (!title.trim() || !dueDate) return;
    setAdding(true);
    setError(null);
    try {
      await api.createReminder({ title: title.trim(), due_date: dueDate, property_id: propertyId || undefined });
      setTitle("");
      setDueDate("");
      setPropertyId("");
      await load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setAdding(false);
    }
  }

  if (loading) return <PageSkeleton cards={3} />;

  return (
    <div className="page-enter">
      <div className="page-header reminders-header">
        <h1>Reminders</h1>
        <p>
          Worked out from your records — leases ending, insurance expiring, signatures and move-in money outstanding —
          and cleared on their own once handled.
        </p>
        <div className="reminder-examples">
          <span>Ask the assistant</span>
          {EXAMPLES.map((text) => (
            <button key={text} type="button" className="reminder-example" onClick={() => onRequestChat(text)}>
              “{text}”
            </button>
          ))}
        </div>
      </div>
      {error && <p className="error">{error}</p>}

      {reminders.length === 0 ? (
        <div className="card">
          <div className="empty-state">
            <CheckIcon />
            Nothing needs attention right now.
          </div>
        </div>
      ) : (
        GROUPS.map((g) => {
          const items = reminders.filter(g.match);
          if (items.length === 0) return null;
          return (
            <section key={g.id} className="reminder-group">
              <div className="reminder-group-head">
                <h2>
                  {g.title} <span className="tab-count">{items.length}</span>
                </h2>
                <span className="reminder-group-hint">{g.hint}</span>
              </div>
              <ReminderList
                reminders={items}
                properties={properties}
                onChanged={load}
                onRequestChat={onRequestChat}
                onOpenProperty={onOpenProperty}
              />
            </section>
          );
        })
      )}

      <section className="card panel reminder-add">
        <div className="panel-head">
          <h2>Add a reminder</h2>
          <span className="panel-sub">It shows up here from the date you pick</span>
        </div>
        <form onSubmit={handleAdd} className="reminder-add-form">
          <label>
            What
            <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Check the HOA bill" maxLength={140} />
          </label>
          <label>
            When
            <input type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} />
          </label>
          <label>
            Property (optional)
            <select value={propertyId} onChange={(e) => setPropertyId(e.target.value)}>
              <option value="">Not about one property</option>
              {properties.map((p) => (
                <option key={p.property_id} value={p.property_id}>
                  {p.street || p.address}
                </option>
              ))}
            </select>
          </label>
          <button type="submit" disabled={adding || !title.trim() || !dueDate}>
            {adding ? "Adding…" : "Add reminder"}
          </button>
        </form>
      </section>
    </div>
  );
}
