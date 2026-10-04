import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import { AgentEvent, api } from "../api/client";
import {
  Artifact,
  Item,
  Step,
  Transcript,
  applyEvent,
  applyEvents,
  emptyTranscript,
  openRuns,
} from "../lib/agentTranscript";
import { CheckIcon, SparkleIcon } from "./icons";

// A message another page wants the assistant to pick up (e.g. the Properties
// table asking it to collect a tenant's missing lease dates). The nonce makes
// two identical requests distinct, so clicking the same button twice opens
// the chat twice instead of being swallowed as "no state change".
export interface ChatPrompt {
  text: string;
  nonce: number;
}

interface ChatWidgetProps {
  onOpenReview: (leaseId: string) => void;
  // Set when another page wants the assistant to take something over - the
  // panel opens and the message is sent as if the owner had typed it.
  prompt?: ChatPrompt | null;
}

const SESSION_KEY = "lease-assistant-session";

// The conversation id survives a reload, so the panel can rebuild the
// transcript from the server. Storage can be unavailable (private mode);
// then each load is simply a fresh conversation.
function loadSessionId(): string {
  try {
    const saved = localStorage.getItem(SESSION_KEY);
    if (saved) return saved;
  } catch {
    /* storage unavailable */
  }
  return newSessionId();
}

function newSessionId(): string {
  const id = crypto.randomUUID();
  try {
    localStorage.setItem(SESSION_KEY, id);
  } catch {
    /* storage unavailable */
  }
  return id;
}

function errorMessage(e: unknown): string {
  const text = (e as Error).message ?? String(e);
  const json = text.indexOf("{");
  if (json >= 0) {
    try {
      return JSON.parse(text.slice(json)).detail ?? text;
    } catch {
      /* not JSON */
    }
  }
  return text;
}

function formatValue(value: unknown): string {
  if (Array.isArray(value)) return value.length ? value.join(", ") : "—";
  if (value === "" || value === null || value === undefined) return "—";
  return String(value);
}

export default function ChatWidget({ onOpenReview, prompt }: ChatWidgetProps) {
  const [open, setOpen] = useState(false);
  const [sessionId, setSessionId] = useState(loadSessionId);
  const [transcript, setTranscript] = useState<Transcript>(emptyTranscript);
  const [input, setInput] = useState("");
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resolving, setResolving] = useState<Set<string>>(new Set());
  const [uploadingLeaseId, setUploadingLeaseId] = useState<string | null>(null);
  const [uploaded, setUploaded] = useState<Set<string>>(new Set());
  const [pendingCount, setPendingCount] = useState(0);
  const messagesRef = useRef<HTMLDivElement>(null);
  const streams = useRef<Map<string, EventSource>>(new Map());
  const handledPromptNonce = useRef<number | null>(null);

  const busy = starting || openRuns(transcript).length > 0;

  const refreshPending = useCallback(() => {
    api
      .pendingAgentActions(sessionId)
      .then((actions) => setPendingCount(actions.length))
      .catch(() => {
        /* the badge is a convenience; the cards are the source of truth */
      });
  }, [sessionId]);

  // Attach to one run's event stream. EventSource reconnects by itself on a
  // dropped connection (sending Last-Event-ID), so the only close we do is
  // after the run's terminal event - otherwise it would reconnect forever.
  const attach = useCallback(
    (runId: string, after = 0) => {
      if (streams.current.has(runId)) return;
      const source = new EventSource(api.agentEventsUrl(runId, after), { withCredentials: true });
      streams.current.set(runId, source);
      source.onmessage = (msg) => {
        const event = JSON.parse(msg.data) as AgentEvent;
        setTranscript((t) => applyEvent(t, event));
        if (event.type === "approval.required" || event.type === "approval.resolved") refreshPending();
        if (event.type === "run.completed" || event.type === "run.failed") {
          source.close();
          streams.current.delete(runId);
        }
      };
    },
    [refreshPending]
  );

  // Rebuild the conversation from the server, then resume any run still going.
  useEffect(() => {
    let cancelled = false;
    setTranscript(emptyTranscript);
    api
      .agentSessionEvents(sessionId)
      .then((events) => {
        if (cancelled) return;
        const rebuilt = applyEvents(emptyTranscript, events);
        setTranscript(rebuilt);
        for (const runId of openRuns(rebuilt)) attach(runId, rebuilt.lastSeq[runId]);
      })
      .catch(() => {
        /* a brand-new conversation has no history yet */
      });
    refreshPending();
    return () => {
      cancelled = true;
      streams.current.forEach((s) => s.close());
      streams.current.clear();
    };
  }, [sessionId, attach, refreshPending]);

  useEffect(() => {
    const el = messagesRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [transcript, open]);

  async function sendMessage(text: string) {
    if (!text || busy) return;
    setStarting(true);
    setError(null);
    try {
      const { run_id } = await api.startAgentRun(sessionId, text);
      attach(run_id);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setStarting(false);
    }
  }

  useEffect(() => {
    if (!prompt || handledPromptNonce.current === prompt.nonce) return;
    setOpen(true);
    // Wait for any run in flight to finish rather than dropping the request.
    if (busy) return;
    handledPromptNonce.current = prompt.nonce;
    void sendMessage(prompt.text);
  }, [prompt, busy]);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if (!text) return;
    setInput("");
    await sendMessage(text);
  }

  async function resolve(actionId: string, approve: boolean) {
    setResolving((prev) => new Set(prev).add(actionId));
    setError(null);
    try {
      const { run_id } = await api.resolveAgentAction(actionId, approve);
      attach(run_id);
    } catch (e) {
      // Most likely already resolved in another tab: reload the truth.
      setError(errorMessage(e));
      const events = await api.agentSessionEvents(sessionId).catch(() => []);
      setTranscript((t) => applyEvents(t, events));
    } finally {
      setResolving((prev) => {
        const next = new Set(prev);
        next.delete(actionId);
        return next;
      });
      refreshPending();
    }
  }

  async function handleUpload(leaseId: string, file: File) {
    setUploadingLeaseId(leaseId);
    setError(null);
    try {
      await api.uploadSignedLease(leaseId, file);
      setUploaded((prev) => new Set(prev).add(leaseId));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setUploadingLeaseId(null);
    }
  }

  // A new chat gets a fresh session id, which is a fresh model session on the
  // server: nothing said in the old conversation is carried over. Approvals
  // still waiting in the old one would vanish from view, so they're cancelled
  // (after asking) rather than stranded until they expire.
  async function startNewConversation() {
    if (busy) return;
    if (
      pendingCount > 0 &&
      !window.confirm(
        `${pendingCount} change${pendingCount === 1 ? " is" : "s are"} still waiting for your approval. ` +
          "Starting a new chat will cancel " +
          (pendingCount === 1 ? "it" : "them") +
          ". Continue?"
      )
    ) {
      return;
    }
    setError(null);
    try {
      await api.closeAgentSession(sessionId);
    } catch (e) {
      setError(errorMessage(e));
      return;
    }
    setInput("");
    setUploaded(new Set());
    setPendingCount(0);
    setSessionId(newSessionId());
  }

  function renderArtifact(artifact: Artifact) {
    switch (artifact.kind) {
      case "lease_draft":
        return (
          <div className="chat-draft-actions">
            {artifact.lease_id && (
              <button type="button" className="chat-review-button" onClick={() => onOpenReview(artifact.lease_id!)}>
                Review &amp; finish lease
              </button>
            )}
            {artifact.draft_download_path && (
              <a className="chat-download" href={artifact.draft_download_path}>
                Download draft as-is
              </a>
            )}
          </div>
        );
      case "upload_signed_lease":
        return uploaded.has(artifact.lease_id!) ? (
          <div className="agent-chip agent-chip-ok">
            <CheckIcon size={13} /> Signed lease uploaded
          </div>
        ) : (
          <label className="chat-upload">
            {uploadingLeaseId === artifact.lease_id ? "Uploading…" : "Upload signed PDF"}
            <input
              type="file"
              accept="application/pdf"
              disabled={uploadingLeaseId === artifact.lease_id}
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) handleUpload(artifact.lease_id!, file);
              }}
            />
          </label>
        );
      case "property_added":
        return (
          <div className="agent-chip agent-chip-ok">
            <CheckIcon size={13} /> Property added: {artifact.address}
          </div>
        );
      case "signature_sent":
        return (
          <div className="agent-chip agent-chip-ok">
            <CheckIcon size={13} /> Signing invites sent
          </div>
        );
      default:
        return null;
    }
  }

  function renderSteps(steps: Step[]) {
    return (
      <ol className="agent-steps">
        {steps.map((step) => (
          <li key={step.key} className={`agent-step agent-step-${step.status}${step.nested ? " agent-step-nested" : ""}`}>
            <span className="agent-step-dot" aria-hidden="true" />
            <span className="agent-step-label">{step.label}</span>
            {step.detail && <span className="agent-step-detail">{step.detail}</span>}
          </li>
        ))}
      </ol>
    );
  }

  function renderItem(item: Item) {
    switch (item.kind) {
      case "user":
        return (
          <div key={item.id} className="chat-message chat-message-user">
            <div className="chat-bubble">
              <ReactMarkdown>{item.text}</ReactMarkdown>
            </div>
          </div>
        );
      case "assistant":
        return (
          <div key={item.id} className="chat-message chat-message-assistant">
            <div className={`chat-bubble${item.streaming ? " chat-bubble-streaming" : ""}`}>
              <ReactMarkdown>{item.text}</ReactMarkdown>
            </div>
          </div>
        );
      case "activity": {
        const count = item.steps.length;
        return item.done ? (
          <details key={item.id} className="agent-activity">
            <summary>
              {count} step{count === 1 ? "" : "s"}
              {item.steps.some((s) => s.status === "failed") ? " · some failed" : ""}
            </summary>
            {renderSteps(item.steps)}
          </details>
        ) : (
          <div key={item.id} className="agent-activity agent-activity-live">
            <div className="agent-activity-title">Working…</div>
            {renderSteps(item.steps)}
          </div>
        );
      }
      case "approval":
        return (
          <div key={item.id} className={`chat-confirm-card agent-approval-${item.status}`}>
            <div className="chat-confirm-title">
              {item.status === "pending" ? "Approve: " : ""}
              {item.title}
            </div>
            <dl className="chat-confirm-fields">
              {Object.entries(item.summary).map(([key, value]) => (
                <div key={key} className="chat-confirm-row">
                  <dt>{key}</dt>
                  <dd>{formatValue(value)}</dd>
                </div>
              ))}
            </dl>
            {item.status === "pending" ? (
              <div className="chat-confirm-actions">
                <button type="button" disabled={resolving.has(item.id)} onClick={() => resolve(item.id, true)}>
                  {item.effect === "external" ? "Approve & send" : "Approve"}
                </button>
                <button
                  type="button"
                  className="chat-confirm-cancel"
                  disabled={resolving.has(item.id)}
                  onClick={() => resolve(item.id, false)}
                >
                  Reject
                </button>
              </div>
            ) : (
              <p className={`agent-approval-outcome agent-approval-outcome-${item.status}`}>
                {item.status === "executed" && "Approved — done."}
                {item.status === "rejected" && "Rejected — nothing was changed."}
                {item.status === "failed" && `Approved, but it failed: ${item.error ?? "unknown error"}`}
              </p>
            )}
          </div>
        );
      case "artifact":
        return (
          <div key={item.id} className="chat-message chat-message-assistant">
            {renderArtifact(item.artifact)}
          </div>
        );
      case "error":
        return (
          <p key={item.id} className="error">
            {item.text}
          </p>
        );
    }
  }

  return (
    <div className="chat-widget">
      {open ? (
        <div className="chat-panel">
          <div className="chat-header">
            <div>
              <div className="chat-header-title">
                <SparkleIcon size={15} />
                Lease Assistant
              </div>
              <div className="chat-header-status">
                <span className="status-dot" />
                {busy ? "Working…" : "Online"}
              </div>
            </div>
            <div className="agent-header-actions">
              <button
                type="button"
                className="agent-new-chat"
                onClick={startNewConversation}
                disabled={busy || transcript.items.length === 0}
                title="Start a new chat - the assistant won't see this conversation"
              >
                New chat
              </button>
              <button type="button" onClick={() => setOpen(false)} aria-label="Close">
                ×
              </button>
            </div>
          </div>
          <div className="chat-messages" ref={messagesRef}>
            {transcript.items.length === 0 && (
              <p className="chat-hint">
                Try "Jane Doe is moving into the Fresno house Nov 1 at $2,400 — set her up and draft her lease",
                or "which leases are waiting on signatures?"
              </p>
            )}
            {transcript.items.map(renderItem)}
            {starting && (
              <div className="chat-typing">
                <span />
                <span />
                <span />
              </div>
            )}
            {error && <p className="error">{error}</p>}
          </div>
          <form className="chat-input" onSubmit={handleSubmit}>
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder={busy ? "The assistant is working…" : "Message the lease assistant…"}
              disabled={busy}
            />
            <button type="submit" disabled={busy || !input.trim()}>
              Send
            </button>
          </form>
        </div>
      ) : (
        <button type="button" className="chat-toggle" onClick={() => setOpen(true)}>
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
            <path
              d="M4 4h16v11H8l-4 4V4z"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
          Chat
          {pendingCount > 0 && (
            <span className="agent-pending-badge" title={`${pendingCount} waiting for your approval`}>
              {pendingCount}
            </span>
          )}
        </button>
      )}
    </div>
  );
}
