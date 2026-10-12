import { FormEvent, useState } from "react";
import { api, OwnerProfile } from "../api/client";
import AuthShell from "../components/AuthShell";

interface Props {
  token: string;
  onReset: (owner: OwnerProfile) => void;
  onRequestNewLink: () => void;
}

export default function ResetPasswordPage({ token, onReset, onRequestNewLink }: Props) {
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (password !== confirm) {
      setError("The two passwords don't match.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      onReset(await api.resetPassword(token, password));
    } catch (err) {
      // The server's message says why (expired or used link, weak password).
      setError((err as Error).message || "Could not reset the password.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthShell>
      <div className="page-header">
        <h1>Choose a new password</h1>
        <p>Use at least 10 characters. You'll be logged in once it's saved.</p>
      </div>
      {error && <p className="error">{error}</p>}
      <form onSubmit={handleSubmit}>
        <label>
          New password
          <input
            type="password"
            required
            autoFocus
            minLength={10}
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <label>
          Confirm new password
          <input
            type="password"
            required
            minLength={10}
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
          />
        </label>
        <button type="submit" disabled={submitting}>
          {submitting ? "Saving…" : "Save new password"}
        </button>
      </form>
      <p className="auth-switch">
        Link expired?{" "}
        <button type="button" className="link-button" onClick={onRequestNewLink}>
          Send a new one
        </button>
      </p>
    </AuthShell>
  );
}
