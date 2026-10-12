import { FormEvent, useState } from "react";
import { api, OwnerProfile } from "../api/client";
import AuthShell from "../components/AuthShell";

interface Props {
  onLoggedIn: (owner: OwnerProfile) => void;
  onSwitchToSignup: () => void;
  onForgotPassword: () => void;
}

export default function LoginPage({ onLoggedIn, onSwitchToSignup, onForgotPassword }: Props) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const owner = await api.login(email, password);
      onLoggedIn(owner);
    } catch {
      setError("Invalid email or password.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthShell>
      <div className="page-header">
        <h1>Log in</h1>
        <p>Welcome back to Lease Manager.</p>
      </div>
      {error && <p className="error">{error}</p>}
      <form onSubmit={handleSubmit}>
        <label>
          Email
          <input
            type="email"
            required
            autoFocus
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <label>
          Password
          <input
            type="password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <button type="submit" disabled={submitting}>
          {submitting ? "Logging in…" : "Log in"}
        </button>
      </form>
      <p className="auth-switch">
        <button type="button" className="link-button" onClick={onForgotPassword}>
          Forgot password?
        </button>
      </p>
      <p className="auth-switch">
        Don't have an account?{" "}
        <button type="button" className="link-button" onClick={onSwitchToSignup}>
          Sign up
        </button>
      </p>
    </AuthShell>
  );
}
