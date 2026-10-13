import { ReactNode } from "react";
import {
  ArrowRightIcon,
  BellIcon,
  BuildingIcon,
  CheckIcon,
  ClockIcon,
  FileIcon,
  SendIcon,
  ShieldIcon,
  SparkleIcon,
} from "../components/icons";

// Sign-up is invite-only, so the main call to action asks for access by
// email rather than opening a sign-up form most visitors can't complete.
const ACCESS_EMAIL = "hello@propzeniq.com";
const ACCESS_HREF = `mailto:${ACCESS_EMAIL}?subject=${encodeURIComponent("PropZenIQ early access")}`;

interface Props {
  onLogIn: () => void;
}

const FEATURES: { icon: ReactNode; title: string; body: string }[] = [
  {
    icon: <BuildingIcon size={20} />,
    title: "Your whole portfolio, one screen",
    body: "Every property, tenant, lease and balance together, with what needs attention at the top.",
  },
  {
    icon: <FileIcon size={20} />,
    title: "California lease packages",
    body: "A complete residential lease with the disclosures California expects, drafted from your standing terms.",
  },
  {
    icon: <SendIcon size={20} />,
    title: "Sent for e-signature",
    body: "Every tenant and co-owner gets their own invite, and you can see who has signed and who hasn't.",
  },
  {
    icon: <SparkleIcon size={20} />,
    title: "An assistant that does the work",
    body: "Ask in plain English: add a property, draft a lease, file a receipt. It checks with you before acting.",
  },
  {
    icon: <BellIcon size={20} />,
    title: "Reminders before things slip",
    body: "Lease ends, renewals and insurance dates surface weeks ahead, with an email to you or your tenants.",
  },
  {
    icon: <ClockIcon size={20} />,
    title: "Documents and a full history",
    body: "Upload anything and it's filed to the right property. Every change is recorded in an activity log.",
  },
];

const STEPS = [
  { title: "Add your homes", body: "Enter an address and your tenants. Rent, deposits and dates come along." },
  { title: "Review the lease", body: "Your standing terms fill it in. Change anything for this tenant before it goes out." },
  { title: "Send and relax", body: "Everyone signs online. The signed copy is filed and the reminders start." },
];

const PACKAGE = [
  "Residential lease agreement",
  "Rent cap and just cause addendum",
  "Mold and ventilation addendum",
  "Bed bug and flood hazard disclosures",
  "Positive rent reporting offer",
  "Fair housing advisory",
  "CDPH mold booklet, attached",
];

export default function LandingPage({ onLogIn }: Props) {
  return (
    <div className="landing">
      <header className="landing-nav">
        <a className="brand landing-brand" href="/">
          <span className="brand-mark">PZ</span>
          <span className="brand-text">PropZenIQ</span>
        </a>
        <nav className="landing-links" aria-label="Page sections">
          <a href="#features">Features</a>
          <a href="#how">How it works</a>
          <a href="#leases">Leases</a>
        </nav>
        <div className="landing-nav-actions">
          <button type="button" className="landing-login" onClick={onLogIn}>
            Log in
          </button>
          <a className="landing-cta landing-cta-sm" href={ACCESS_HREF}>
            Request access
          </a>
        </div>
      </header>

      <main>
        <section className="landing-hero">
          <div className="landing-hero-copy">
            <span className="landing-eyebrow">
              <SparkleIcon size={14} /> Built for California landlords
            </span>
            <h1>
              Your rentals, <span className="landing-gradient-text">calmly handled.</span>
            </h1>
            <p className="landing-lede">
              PropZenIQ keeps every property, tenant and lease in one place, drafts complete California lease
              packages, and reminds you before anything slips.
            </p>
            <div className="landing-hero-actions">
              <a className="landing-cta" href={ACCESS_HREF}>
                Request early access <ArrowRightIcon />
              </a>
              <button type="button" className="landing-secondary" onClick={onLogIn}>
                Log in
              </button>
            </div>
            <p className="landing-note">Invite-only while in early access.</p>
          </div>

          <HeroPreview />
        </section>

        <section className="landing-strip" aria-label="Highlights">
          <div>
            <strong>25-page</strong>
            <span>lease package, disclosures included</span>
          </div>
          <div>
            <strong>Every signer</strong>
            <span>invited and tracked separately</span>
          </div>
          <div>
            <strong>Weeks ahead</strong>
            <span>reminders for renewals and dates</span>
          </div>
        </section>

        <section id="features" className="landing-section">
          <div className="landing-section-head">
            <h2>Everything a small landlord juggles, in one calm place</h2>
            <p>No spreadsheets, no folders of PDFs, no remembering which tenant's lease ends when.</p>
          </div>
          <div className="landing-features">
            {FEATURES.map((f) => (
              <article key={f.title} className="landing-feature">
                <span className="landing-feature-icon">{f.icon}</span>
                <h3>{f.title}</h3>
                <p>{f.body}</p>
              </article>
            ))}
          </div>
        </section>

        <section id="how" className="landing-section">
          <div className="landing-section-head">
            <h2>From new tenant to signed lease in three steps</h2>
          </div>
          <ol className="landing-steps">
            {STEPS.map((s, i) => (
              <li key={s.title}>
                <span className="landing-step-num">{i + 1}</span>
                <h3>{s.title}</h3>
                <p>{s.body}</p>
              </li>
            ))}
          </ol>
        </section>

        <section id="leases" className="landing-section landing-split">
          <div>
            <h2>A lease package that's complete before you send it</h2>
            <p>
              Each lease comes with the addenda and disclosures that go with it, filled in with your names, dates and
              amounts. If something is missing, PropZenIQ tells you before a tenant ever sees it.
            </p>
            <ul className="landing-checklist">
              {PACKAGE.map((item) => (
                <li key={item}>
                  <span className="landing-check">
                    <CheckIcon size={13} />
                  </span>
                  {item}
                </li>
              ))}
            </ul>
          </div>
          <AssistantPreview />
        </section>

        <section className="landing-final">
          <ShieldIcon size={28} />
          <h2>Ready to run your rentals with less effort?</h2>
          <p>PropZenIQ is invite-only for now. Tell us a little about your properties and we'll get you set up.</p>
          <a className="landing-cta landing-cta-light" href={ACCESS_HREF}>
            Request early access <ArrowRightIcon />
          </a>
        </section>
      </main>

      <footer className="landing-footer">
        <span className="brand landing-brand">
          <span className="brand-mark">PZ</span>
          <span className="brand-text">PropZenIQ</span>
        </span>
        <p>
          PropZenIQ is software, not a law firm, and doesn't give legal advice. Have an attorney review your lease
          terms.
        </p>
        <p className="landing-footer-meta">
          © {new Date().getFullYear()} PropZenIQ ·{" "}
          <a href={ACCESS_HREF}>{ACCESS_EMAIL}</a> ·{" "}
          <button type="button" className="link-button" onClick={onLogIn}>
            Log in
          </button>
        </p>
      </footer>
    </div>
  );
}

// A drawn-in-HTML glimpse of the dashboard: real UI shapes, made-up homes.
function HeroPreview() {
  const homes = [
    { street: "1820 Maple Court", city: "Sacramento", rent: "$2,450", status: "Signed", tone: "ok" },
    { street: "77 Harbor View Dr", city: "Fremont", rent: "$3,900", status: "Out for signature", tone: "wait" },
    { street: "5310 Olive Lane", city: "Fresno", rent: "$2,100", status: "Renews in 30 days", tone: "warn" },
  ];
  return (
    <div className="landing-preview" aria-hidden>
      <div className="landing-window">
        <div className="landing-window-bar">
          <span />
          <span />
          <span />
          <em>propzeniq.com</em>
        </div>
        <div className="landing-window-body">
          <div className="landing-stats">
            <div>
              <small>Monthly rent</small>
              <b>$8,450</b>
            </div>
            <div>
              <small>Occupied</small>
              <b>3 of 3</b>
            </div>
            <div>
              <small>Open reminders</small>
              <b>2</b>
            </div>
          </div>
          {homes.map((h) => (
            <div key={h.street} className="landing-home">
              <span className="landing-home-icon">
                <BuildingIcon size={16} />
              </span>
              <span className="landing-home-text">
                <b>{h.street}</b>
                <small>
                  {h.city} · {h.rent}/mo
                </small>
              </span>
              <span className={`landing-pill landing-pill-${h.tone}`}>{h.status}</span>
            </div>
          ))}
        </div>
      </div>
      <div className="landing-float">
        <span className="landing-float-icon">
          <BellIcon size={15} />
        </span>
        <span>
          <b>Lease ends Dec 31</b>
          <small>5310 Olive Lane · send a renewal?</small>
        </span>
      </div>
    </div>
  );
}

function AssistantPreview() {
  return (
    <div className="landing-chat" aria-hidden>
      <div className="landing-chat-head">
        <SparkleIcon size={15} /> Assistant
      </div>
      <p className="landing-bubble landing-bubble-me">Draft a 12-month lease for the new tenants at Olive Lane, starting Jan 1.</p>
      <p className="landing-bubble">
        Done. The lease is $2,100 a month with a $2,100 deposit, using your standard terms. One thing to check: the
        tenants haven't given a phone number yet. Want me to open the review?
      </p>
      <p className="landing-bubble landing-bubble-me">Yes, and remind me if it isn't signed by Friday.</p>
      <p className="landing-bubble">Opening the review. Reminder set for Friday.</p>
    </div>
  );
}
