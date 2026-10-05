// Folds an assistant conversation's event log (see backend app/agents) into
// what the panel renders. Pure, so the same function rebuilds the transcript
// from history after a reload and applies live events as they stream in.
import type { AgentEvent } from "../api/client";

export type StepStatus = "running" | "done" | "failed";

export interface Step {
  key: string;
  label: string;
  detail?: string;
  status: StepStatus;
  nested: boolean; // a tool call made by a specialist, shown indented under it
}

export interface Artifact {
  kind: string;
  lease_id?: string;
  draft_download_path?: string;
  property_id?: string;
  address?: string;
  file_name?: string;
  document_type?: string;
  title?: string;
  due_date?: string;
  to?: string;
  subject?: string;
}

// A file the owner attached to a message.
export interface AttachedFile {
  document_id: string;
  filename: string;
  size: number;
  content_type: string;
}

export type Item =
  | { kind: "user"; id: string; text: string; files: AttachedFile[] }
  | { kind: "assistant"; id: string; runId: string; text: string; streaming: boolean }
  | { kind: "activity"; id: string; runId: string; steps: Step[]; done: boolean }
  | {
      kind: "approval";
      id: string;
      title: string;
      effect: string;
      summary: Record<string, unknown>;
      status: "pending" | "executed" | "rejected" | "failed";
      error?: string;
    }
  | { kind: "artifact"; id: string; artifact: Artifact }
  | { kind: "error"; id: string; text: string };

export interface Transcript {
  items: Item[];
  // Last event seq seen per run, and which runs have ended - used to dedupe
  // history against the live stream and to resume a stream mid-run.
  lastSeq: Record<string, number>;
  ended: Record<string, boolean>;
}

export const emptyTranscript: Transcript = { items: [], lastSeq: {}, ended: {} };

const AGENT_LABELS: Record<string, string> = {
  portfolio_agent: "Properties specialist",
  tenants_agent: "Tenant specialist",
  leases_agent: "Lease specialist",
  signing_agent: "Signing specialist",
  documents_agent: "Documents specialist",
  reminders_agent: "Reminders specialist",
};

function humanize(name: string): string {
  const s = name.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function updateItem<T extends Item>(items: Item[], id: string, fn: (item: T) => T): Item[] {
  return items.map((item) => (item.id === id ? fn(item as T) : item));
}

function withActivity(t: Transcript, runId: string, fn: (steps: Step[]) => Step[]): Item[] {
  const id = `activity-${runId}`;
  if (!t.items.some((i) => i.id === id)) {
    return [...t.items, { kind: "activity", id, runId, steps: fn([]), done: false }];
  }
  return updateItem<Extract<Item, { kind: "activity" }>>(t.items, id, (item) => ({
    ...item,
    steps: fn(item.steps),
  }));
}

function setStep(steps: Step[], key: string, patch: Partial<Step>): Step[] {
  return steps.map((s) => (s.key === key ? { ...s, ...patch } : s));
}

export function applyEvent(t: Transcript, e: AgentEvent): Transcript {
  if ((t.lastSeq[e.run_id] ?? 0) >= e.seq) return t; // already applied
  const next: Transcript = { ...t, lastSeq: { ...t.lastSeq, [e.run_id]: e.seq } };
  const d = e.data;
  const streamId = `assistant-${e.run_id}-live`;

  switch (e.type) {
    case "run.started":
      if (d.kind === "user") {
        next.items = [...t.items, { kind: "user", id: `user-${e.run_id}`, text: d.message, files: d.files ?? [] }];
      }
      return next;

    case "message.delta": {
      const live = t.items.find((i) => i.id === streamId);
      next.items = live
        ? updateItem<Extract<Item, { kind: "assistant" }>>(t.items, streamId, (i) => ({ ...i, text: i.text + d.text }))
        : [...t.items, { kind: "assistant", id: streamId, runId: e.run_id, text: d.text, streaming: true }];
      return next;
    }

    case "message.done": {
      // The final text replaces the streamed preview, in the preview's place.
      const final: Item = {
        kind: "assistant",
        id: `assistant-${e.run_id}-${e.seq}`,
        runId: e.run_id,
        text: d.text,
        streaming: false,
      };
      const live = t.items.findIndex((i) => i.id === streamId);
      next.items = live >= 0 ? t.items.map((i, idx) => (idx === live ? final : i)) : [...t.items, final];
      return next;
    }

    case "agent.started":
      next.items = withActivity(t, e.run_id, (steps) => [
        ...steps,
        { key: d.call_id, label: AGENT_LABELS[d.agent] ?? humanize(d.agent), detail: d.task, status: "running", nested: false },
      ]);
      return next;

    case "agent.finished":
      next.items = withActivity(t, e.run_id, (steps) => setStep(steps, d.call_id, { status: "done" }));
      return next;

    case "tool.started":
      next.items = withActivity(t, e.run_id, (steps) => [
        ...steps,
        {
          key: d.call_id,
          label: humanize(d.tool),
          status: "running",
          nested: d.agent !== "lease_assistant",
        },
      ]);
      return next;

    case "tool.finished":
    case "tool.failed":
      next.items = withActivity(t, e.run_id, (steps) =>
        steps.some((s) => s.key === d.call_id)
          ? setStep(steps, d.call_id, {
              status: e.type === "tool.finished" ? "done" : "failed",
              ...(d.error ? { detail: d.error } : {}),
            })
          : [...steps, { key: d.call_id, label: humanize(d.tool), status: "failed", detail: d.error, nested: true }]
      );
      return next;

    case "approval.required":
      next.items = [
        ...t.items,
        { kind: "approval", id: d.action_id, title: d.title, effect: d.effect, summary: d.summary, status: "pending" },
      ];
      return next;

    case "approval.resolved":
      next.items = updateItem<Extract<Item, { kind: "approval" }>>(t.items, d.action_id, (i) => ({
        ...i,
        status: d.status,
        error: d.error,
      }));
      return next;

    case "ui.artifact":
      next.items = [...t.items, { kind: "artifact", id: `artifact-${e.run_id}-${e.seq}`, artifact: d as Artifact }];
      return next;

    case "run.completed":
    case "run.failed": {
      next.ended = { ...t.ended, [e.run_id]: true };
      let items = updateItem<Extract<Item, { kind: "activity" }>>(t.items, `activity-${e.run_id}`, (i) => ({
        ...i,
        done: true,
        steps: i.steps.map((s) => (s.status === "running" ? { ...s, status: e.type === "run.failed" ? "failed" : "done" } : s)),
      }));
      // A preview that never got its final text (the run died mid-reply).
      items = items.map((i) => (i.id === streamId ? { ...i, streaming: false } : i));
      if (e.type === "run.failed") items = [...items, { kind: "error", id: `error-${e.run_id}`, text: d.error }];
      next.items = items;
      return next;
    }

    default:
      return next;
  }
}

export function applyEvents(t: Transcript, events: AgentEvent[]): Transcript {
  return events.reduce(applyEvent, t);
}

// Runs that have started but not ended - their streams need (re)attaching.
export function openRuns(t: Transcript): string[] {
  return Object.keys(t.lastSeq).filter((runId) => !t.ended[runId]);
}
