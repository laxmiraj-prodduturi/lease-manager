import { FormEvent, useState } from "react";
import { api, OwnerProfile } from "../api/client";

interface Props {
  onSignedUp: (owner: OwnerProfile) => void;
  onSwitchToLogin: () => void;
}

export default function SignupPage({ onSignedUp, onSwitchToLogin }: Props) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const owner = await api.signup(email, password, name);
      onSignedUp(owner);
    } catch (err) {
      const message = (err as Error).message;
      setError(message.includes("409") ? "An account with this email already exists." : "Could not create account.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth-screen">
      <div className="card auth-card">
        <div className="page-header">
          <h1>Create your account</h1>
          <p>Set up your own Lease Manager portfolio.</p>
        </div>
        {error && <p className="error">{error}</p>}
        <form onSubmit={handleSubmit}>
          <label>
            Your name
            <input type="text" required autoFocus value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label>
            Email
            <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label>
            Password
            <input
              type="password"
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <button type="submit" disabled={submitting}>
            {submitting ? "Creating account…" : "Create account"}
          </button>
        </form>
        <p className="auth-switch">
          Already have an account?{" "}
          <button type="button" className="link-button" onClick={onSwitchToLogin}>
            Log in
          </button>
        </p>
      </div>
    </div>
  );
}
