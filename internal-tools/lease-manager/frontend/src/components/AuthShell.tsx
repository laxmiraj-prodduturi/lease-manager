import { ReactNode } from "react";
import { CheckIcon } from "./icons";

const POINTS = [
  "Every property, tenant and lease in one place",
  "California lease packages drafted from your standing settings",
  "Sent for e-signature and tracked until it's signed",
];

// Shared frame for login and signup: a brand panel beside the form on wide
// screens, collapsing to just the form on a phone.
export default function AuthShell({ children }: { children: ReactNode }) {
  return (
    <div className="auth-screen">
      <aside className="auth-brand">
        <a className="brand auth-home-link" href="/">
          <span className="brand-mark">PZ</span>
          <span className="brand-text">PropZenIQ</span>
        </a>
        <div className="auth-brand-copy">
          <h2>Run your rentals without the paperwork pile.</h2>
          <ul>
            {POINTS.map((p) => (
              <li key={p}>
                <span className="auth-check">
                  <CheckIcon size={14} />
                </span>
                {p}
              </li>
            ))}
          </ul>
        </div>
        <svg className="auth-brand-art" viewBox="0 0 400 160" aria-hidden>
          <path d="M20 160V90l60-48 60 48v70" />
          <path d="M150 160V70l80-62 80 62v90" />
          <path d="M300 160v-50l45-36 45 36v50" />
          <path d="M60 160v-34h40v34M205 160v-44h50v44" />
        </svg>
      </aside>
      <main className="auth-main">
        <div className="card auth-card">{children}</div>
      </main>
    </div>
  );
}
