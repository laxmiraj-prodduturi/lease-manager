import { FormEvent, useState } from "react";
import { api } from "../api/client";
import AuthShell from "../components/AuthShell";
import { trackPublicEvent } from "../lib/analytics";

const HOME_COUNTS = ["1", "2-4", "5-10", "11+"] as const;

interface Props {
  onBackHome: () => void;
  onLogIn: () => void;
}

export default function RequestAccessPage({ onBackHome, onLogIn }: Props) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [homes, setHomes] = useState<string>("");
  const [location, setLocation] = useState("");
  const [phone, setPhone] = useState("");
  const [note, setNote] = useState("");
  // Hidden from people; bots that fill every field fill this one too.
  const [website, setWebsite] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!homes) {
      setError("Pick how many homes you have.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await api.requestAccess({ name, email, homes, location, phone, note, website });
      setSent(true);
      // Counted as a lead, with the size bucket only: no name or email.
      trackPublicEvent("generate_lead", { homes });
    } catch (err) {
      setError((err as Error).message || "That didn't go through. Please try again.");
    } finally {
      setSubmitting(false);
    }
  }

  if (sent) {
    return (
      <AuthShell>
        <div className="page-header">
          <h1>Thanks, {name.trim().split(/\s+/)[0]}.</h1>
          <p>
            We've got your request. A confirmation is on its way to <strong>{email}</strong>, and we'll be in touch
            once there's a spot for you.
          </p>
        </div>
        <button type="button" className="access-done" onClick={onBackHome}>
          Back to the home page
        </button>
      </AuthShell>
    );
  }

  return (
    <AuthShell>
      <div className="page-header">
        <h1>Request early access</h1>
        <p>A few details about your homes, and we'll get back to you.</p>
      </div>
      {error && <p className="error">{error}</p>}
      <form onSubmit={handleSubmit} className="access-form">
        <label>
          Your name
          <input type="text" required autoFocus maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label>
          Email
          <input type="email" required maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <fieldset className="access-homes">
          <legend>How many homes do you rent out?</legend>
          <div>
            {HOME_COUNTS.map((count) => (
              <label key={count} className={homes === count ? "access-home-picked" : ""}>
                <input
                  type="radio"
                  name="homes"
                  value={count}
                  checked={homes === count}
                  onChange={() => setHomes(count)}
                />
                {count.replace("-", "–")}
              </label>
            ))}
          </div>
        </fieldset>
        <label>
          Where are they?
          <input
            type="text"
            maxLength={200}
            placeholder="e.g. Fresno and Sacramento"
            value={location}
            onChange={(e) => setLocation(e.target.value)}
          />
        </label>
        <label>
          <span>
            Phone <span className="access-optional">optional</span>
          </span>
          <input type="tel" maxLength={40} value={phone} onChange={(e) => setPhone(e.target.value)} />
        </label>
        <label>
          <span>
            Anything we should know? <span className="access-optional">optional</span>
          </span>
          <textarea rows={3} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
        </label>
        <label className="access-trap" aria-hidden="true">
          Website
          <input type="text" tabIndex={-1} autoComplete="off" value={website} onChange={(e) => setWebsite(e.target.value)} />
        </label>
        <button type="submit" disabled={submitting}>
          {submitting ? "Sending…" : "Request access"}
        </button>
      </form>
      <p className="auth-switch">
        Already have an account?{" "}
        <button type="button" className="link-button" onClick={onLogIn}>
          Log in
        </button>
      </p>
    </AuthShell>
  );
}
