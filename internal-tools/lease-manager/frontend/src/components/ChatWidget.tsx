import { FormEvent, useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import { api } from "../api/client";
import { SparkleIcon } from "./icons";

interface PendingAction {
  actionType: string;
  fields: Record<string, unknown>;
}

interface Message {
  role: "user" | "assistant";
  text: string;
  awaitingUploadLeaseId?: string | null;
  draftDownloadPath?: string | null;
  pendingAction?: PendingAction | null;
}

function formatFieldLabel(key: string): string {
  return key.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatFieldValue(value: unknown): string {
  if (Array.isArray(value)) return value.length ? value.join(", ") : "—";
  if (value === "" || value === null || value === undefined) return "—";
  return String(value);
}

function leaseIdFromDraftPath(path: string): string | null {
  const m = path.match(/\/leases\/([^/]+)\/draft/);
  return m ? m[1] : null;
}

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

export default function ChatWidget({ onOpenReview, prompt }: ChatWidgetProps) {
  const [open, setOpen] = useState(false);
  const [sessionId] = useState(() => crypto.randomUUID());
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploadingLeaseId, setUploadingLeaseId] = useState<string | null>(null);
  const [resolvedPendingIndices, setResolvedPendingIndices] = useState<Set<number>>(new Set());
  const messagesRef = useRef<HTMLDivElement>(null);
  // Nonce of the last prompt acted on, so a re-render (or a message arriving
  // from the agent) can't replay the same request.
  const handledPromptNonce = useRef<number | null>(null);

  useEffect(() => {
    const el = messagesRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, sending]);

  async function sendMessage(text: string, { showAsUserMessage = true } = {}) {
    if (!text || sending) return;

    if (showAsUserMessage) {
      setMessages((prev) => [...prev, { role: "user", text }]);
    }
    setSending(true);
    setError(null);

    try {
      const res = await api.chat(sessionId, text);
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          text: res.reply,
          awaitingUploadLeaseId: res.awaiting_upload_lease_id,
          draftDownloadPath: res.draft_download_path,
          pendingAction: res.pending_action
            ? { actionType: res.pending_action.action_type, fields: res.pending_action.fields }
            : null,
        },
      ]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSending(false);
    }
  }

  useEffect(() => {
    if (!prompt || handledPromptNonce.current === prompt.nonce) return;
    setOpen(true);
    // sendMessage is a no-op while a reply is in flight, so wait for that to
    // land and re-run rather than marking this prompt handled and losing it.
    if (sending) return;
    handledPromptNonce.current = prompt.nonce;
    void sendMessage(prompt.text);
  }, [prompt, sending]);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if (!text) return;
    setInput("");
    await sendMessage(text);
  }

  async function handleUpload(leaseId: string, file: File) {
    setUploadingLeaseId(leaseId);
    setError(null);
    try {
      await api.uploadSignedLease(leaseId, file);
      setMessages((prev) => [
        ...prev,
        { role: "assistant", text: `Signed lease uploaded for ${leaseId}.` },
      ]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploadingLeaseId(null);
    }
  }

  async function handlePendingActionChoice(index: number, confirmed: boolean) {
    setResolvedPendingIndices((prev) => new Set(prev).add(index));
    await sendMessage(
      confirmed
        ? "[User clicked Confirm on the proposed action]"
        : "[User clicked Cancel on the proposed action]",
      { showAsUserMessage: false }
    );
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
                Online
              </div>
            </div>
            <button type="button" onClick={() => setOpen(false)}>
              ×
            </button>
          </div>
          <div className="chat-messages" ref={messagesRef}>
            {messages.length === 0 && (
              <p className="chat-hint">
                Try "add a tenant", "generate a lease for...", or "list my leases".
              </p>
            )}
            {messages.map((m, i) => (
              <div key={i} className={`chat-message chat-message-${m.role}`}>
                <div className="chat-bubble">
                  <ReactMarkdown>{m.text}</ReactMarkdown>
                </div>
                {m.draftDownloadPath && (
                  <div className="chat-draft-actions">
                    {(() => {
                      const draftPath = m.draftDownloadPath!;
                      const leaseId = leaseIdFromDraftPath(draftPath);
                      return (
                        <>
                          {leaseId && (
                            <button
                              type="button"
                              className="chat-review-button"
                              onClick={() => onOpenReview(leaseId)}
                            >
                              Review &amp; finish lease
                            </button>
                          )}
                          <a className="chat-download" href={draftPath}>
                            Download draft as-is
                          </a>
                        </>
                      );
                    })()}
                  </div>
                )}
                {m.awaitingUploadLeaseId && (
                  <label className="chat-upload">
                    Upload signed PDF
                    <input
                      type="file"
                      accept="application/pdf"
                      disabled={uploadingLeaseId === m.awaitingUploadLeaseId}
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (file) handleUpload(m.awaitingUploadLeaseId!, file);
                      }}
                    />
                  </label>
                )}
                {m.pendingAction && (
                  <div className="chat-confirm-card">
                    <div className="chat-confirm-title">
                      Confirm: {formatFieldLabel(m.pendingAction.actionType)}
                    </div>
                    <dl className="chat-confirm-fields">
                      {Object.entries(m.pendingAction.fields).map(([key, value]) => (
                        <div key={key} className="chat-confirm-row">
                          <dt>{formatFieldLabel(key)}</dt>
                          <dd>{formatFieldValue(value)}</dd>
                        </div>
                      ))}
                    </dl>
                    {resolvedPendingIndices.has(i) ? (
                      <p className="chat-hint">Sent.</p>
                    ) : (
                      <div className="chat-confirm-actions">
                        <button
                          type="button"
                          disabled={sending}
                          onClick={() => handlePendingActionChoice(i, true)}
                        >
                          Confirm
                        </button>
                        <button
                          type="button"
                          className="chat-confirm-cancel"
                          disabled={sending}
                          onClick={() => handlePendingActionChoice(i, false)}
                        >
                          Cancel
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}
            {sending && (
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
              placeholder="Message the lease assistant…"
              disabled={sending}
            />
            <button type="submit" disabled={sending || !input.trim()}>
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
        </button>
      )}
    </div>
  );
}
