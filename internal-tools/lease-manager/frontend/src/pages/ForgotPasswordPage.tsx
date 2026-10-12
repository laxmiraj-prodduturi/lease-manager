import { FormEvent, useState } from "react";
import { api } from "../api/client";
import AuthShell from "../components/AuthShell";

interface Props {
  onBackToLogin: () => void;
}

export default function ForgotPasswordPage({ onBackToLogin }: Props) {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      await api.forgotPassword(email);
      setSent(true);
    } catch (err) {
      setError((err as Error).message || "Could not send the reset link.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthShell>
      <div className="page-header">
        <h1>Reset your password</h1>
        {sent ? (
          // The server answers the same either way, so this can't say
          // whether the account exists.
          <p>
            If there's an account for <strong>{email}</strong>, we've emailed it a link to choose a new password.
            The link works for one hour.
          </p>
        ) : (
          <p>Enter your account's email and we'll send you a link to choose a new password.</p>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      {!sent && (
        <form onSubmit={handleSubmit}>
          <label>
            Email
            <input type="email" required autoFocus value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <button type="submit" disabled={submitting}>
            {submitting ? "Sending…" : "Send reset link"}
          </button>
        </form>
      )}
      <p className="auth-switch">
        <button type="button" className="link-button" onClick={onBackToLogin}>
          Back to log in
        </button>
      </p>
    </AuthShell>
  );
}
