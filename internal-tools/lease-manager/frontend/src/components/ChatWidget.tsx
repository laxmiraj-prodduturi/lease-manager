import { FormEvent, useState } from "react";
import { api } from "../api/client";

interface Message {
  role: "user" | "assistant";
  text: string;
  awaitingUploadLeaseId?: string | null;
  draftDownloadPath?: string | null;
}

export default function ChatWidget() {
  const [open, setOpen] = useState(false);
  const [sessionId] = useState(() => crypto.randomUUID());
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploadingLeaseId, setUploadingLeaseId] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    const text = input.trim();
    if (!text || sending) return;

    setMessages((prev) => [...prev, { role: "user", text }]);
    setInput("");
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
        },
      ]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setSending(false);
    }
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

  return (
    <div className="chat-widget">
      {open ? (
        <div className="chat-panel">
          <div className="chat-header">
            <span>Lease Assistant</span>
            <button type="button" onClick={() => setOpen(false)}>
              ×
            </button>
          </div>
          <div className="chat-messages">
            {messages.length === 0 && (
              <p className="chat-hint">
                Try "add a tenant", "generate a lease for...", or "list my leases".
              </p>
            )}
            {messages.map((m, i) => (
              <div key={i} className={`chat-message chat-message-${m.role}`}>
                <p>{m.text}</p>
                {m.draftDownloadPath && (
                  <a href={m.draftDownloadPath}>Download lease draft</a>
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
              </div>
            ))}
            {sending && <p className="chat-hint">Thinking…</p>}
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
