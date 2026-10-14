import { ReactNode } from "react";
import { ArrowRightIcon, BellIcon, CheckIcon, FileIcon, HomeIcon, PaperclipIcon, ShieldIcon, SparkleIcon } from "../components/icons";
import "./LandingPage.css";

// Sign-up is invite-only, so the calls to action open the request-access
// form (RequestAccessPage) rather than a sign-up most visitors can't finish.

// Every example on this page uses these three made-up homes, so the
// screens agree with each other the way a real account would.
const MAPLE = "1820 Maple Court";
const HARBOR = "77 Harbor View Dr";
const OLIVE = "5310 Olive Lane";

interface Props {
  onLogIn: () => void;
  onRequestAccess: () => void;
}

export default function LandingPage({ onLogIn, onRequestAccess }: Props) {
  return (
    <div className="landing">
      <a className="landing-skip" href="#main-content">Skip to content</a>
      <header className="landing-nav">
        <a className="brand landing-brand" href="/">
          <span className="brand-mark">PZ</span>
          <span className="brand-text">PropZenIQ</span>
        </a>
        <nav className="landing-links" aria-label="Page sections">
          <a href="#documents">Documents</a>
          <a href="#insurance">Insurance</a>
          <a href="#reminders">Reminders</a>
          <a href="#faq">FAQ</a>
        </nav>
        <div className="landing-nav-actions">
          <button type="button" className="landing-login" onClick={onLogIn}>
            Log in
          </button>
          <button type="button" className="landing-cta landing-cta-sm" onClick={onRequestAccess}>
            Request access
          </button>
        </div>
      </header>

      <main id="main-content" tabIndex={-1}>
        <section className="landing-hero">
          <div className="landing-hero-copy">
            <p className="landing-eyebrow"><span /> A little more zen for your rentals</p>
            <h1>A few homes.<br />A lot less <em>on your mind.</em></h1>
            <p className="landing-lede">
              Your homes, paperwork, and next steps. Finally together.
              A calmer way to manage the details of being a California landlord.
            </p>
            <div className="landing-hero-actions">
              <button type="button" className="landing-cta" onClick={onRequestAccess}>
                Request early access <ArrowRightIcon />
              </button>
              <a className="landing-secondary" href="#documents">Take a look inside <span aria-hidden>↘</span></a>
            </div>
            <p className="landing-note">Built for a handful of homes. Open by invitation.</p>
          </div>
          <PortfolioPreview />
        </section>

        <section className="landing-tracks" aria-label="What it keeps track of">
          <span className="landing-tracks-label">A place for every detail</span>
          <ul>
            {[
              "Properties",
              "Tenants & deposits",
              "Leases & documents",
              "Insurance",
              "Reminders",
            ].map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </section>

        <div className="landing-intro">
          <p className="landing-kicker">Less admin. More breathing room.</p>
          <h2>The details, handled.<br />The big picture, clear.</h2>
          <p>From the first signed lease to the next renewal, everything has a home.</p>
        </div>

        <Feature
          id="documents"
          kicker="01 / Documents"
          title="Less filing. More finding."
          visual={<DocumentsMock />}
        >
          <p>
            PropZenIQ reads what you upload and works out what it is: an insurance policy, a signed lease, a receipt,
            an inspection report, a notice. It matches it to the right home and tenant, then shows you before anything
            is filed.
          </p>
          <ul className="landing-points">
            <li>Scanned pages and photos from your phone work too.</li>
            <li>Upload the same file twice and it tells you it already has it.</li>
            <li>Every home has its own documents, one tap from the property.</li>
          </ul>
        </Feature>

        <Feature
          id="insurance"
          kicker="02 / Insurance"
          title="Know which homes are covered, and until when."
          visual={<InsuranceMock />}
          flip
        >
          <p>
            Upload the policy's declarations page and the carrier, policy number, coverage and dates are pulled out for
            you. When a renewal arrives, file it the same way and the old reminder goes away.
          </p>
          <ul className="landing-points">
            <li>Reminders 60, 30 and 7 days before a policy lapses.</li>
            <li>A flag if a home with tenants in it has no policy on file at all.</li>
          </ul>
        </Feature>

        <Feature
          id="money"
          kicker="03 / Tenants and money"
          title="Every home. Every tenant. Every detail."
          visual={<HomeMock />}
        >
          <p>
            Each home shows who lives there, the rent, and the deposit you're holding. Three roommates on one lease
            share one rent and one deposit, so the totals are never counted three times.
          </p>
          <ul className="landing-points">
            <li>Move-in money is tracked as it comes in, until the balance is zero.</li>
            <li>Deposits held, per home, for the day someone moves out.</li>
            <li>Email a tenant from the app, after you've read the draft.</li>
          </ul>
        </Feature>

        <section id="reminders" className="landing-section">
          <div className="landing-section-head">
            <p className="landing-kicker">04 / A little ahead of schedule</p>
            <h2>It notices the dates, so you don't have to.</h2>
            <p>
              You don't set most of these up. They come from the leases, policies and payments already in your account,
              and they clear themselves when the thing gets done.
            </p>
          </div>
          <div className="landing-table" role="table" aria-label="Reminders PropZenIQ sends">
            {[
              ["A lease is ending", "90, 60 and 30 days before"],
              ["Insurance is expiring", "60, 30 and 7 days before"],
              ["A home has tenants but no insurance on file", "Right away"],
              ["A lease is still waiting on signatures", "After 7 days"],
              ["A draft lease was never finished", "After 14 days"],
              ["Move-in money is still owed", "7 days before move-in"],
              ["A tenant has no email address", "Before it blocks a lease from being sent"],
              ["Anything else", "On whatever date you choose"],
            ].map(([what, when]) => (
              <div key={what} className="landing-row" role="row">
                <span role="cell">{what}</span>
                <span role="cell">{when}</span>
              </div>
            ))}
          </div>
        </section>

        <Feature
          id="leases"
          kicker="05 / California leases"
          title="From your terms to their signatures."
          visual={<AssistantMock />}
          flip
        >
          <p>
            Set your standard terms once: late fees, payment methods, who waters the yard. Each new lease starts from
            them, with the addenda and disclosures California expects attached and filled in. If a required detail is
            missing, you hear about it before a tenant does.
          </p>
          <ul className="landing-points">
            <li>Rent cap, mold, bed bug and flood disclosures, plus the state's mold booklet.</li>
            <li>Every tenant and co-owner signs online with their own invite.</li>
            <li>Or ask the assistant to draft it, the way you'd ask a property manager.</li>
          </ul>
        </Feature>

        <section className="landing-section landing-honest">
          <div>
            <p className="landing-kicker">Being straight with you</p>
            <h2>What it doesn't do (yet)</h2>
          </div>
          <dl>
            <div>
              <dt>Collect rent</dt>
              <dd>You record what you received. The money itself still moves however it does today.</dd>
            </div>
            <div>
              <dt>Tenant logins or maintenance requests</dt>
              <dd>Tenants get emails and signing links, not an account of their own.</dd>
            </div>
            <div>
              <dt>Leases outside California</dt>
              <dd>Documents, insurance and reminders work anywhere. The lease package is California-only.</dd>
            </div>
            <div>
              <dt>Bookkeeping and taxes</dt>
              <dd>Keep your receipts here, but your accountant still does the numbers.</dd>
            </div>
          </dl>
        </section>

        <section className="landing-section landing-story">
          <p className="landing-kicker">Why we built it</p>
          <p className="landing-story-text">
            PropZenIQ started as a tool for our own rentals in California. Past a couple of homes, the details scatter:
            policies in one inbox, leases in another, deposits in a spreadsheet, renewal dates in someone's head. We
            wanted one place that keeps all of it and says what's due. It's in early access now, and we're adding
            landlords a few at a time.
          </p>
        </section>

        <section id="faq" className="landing-section landing-faq">
          <h2>Questions</h2>
          <Faq q="Is it only for California?">
            The lease package is. It's written around California law and disclosures. Everything else, from documents
            and insurance to tenants and reminders, works for a home anywhere.
          </Faq>
          <Faq q="Where are my documents kept?">
            In private cloud storage on AWS, tied to your account. Nobody else using PropZenIQ can see your homes,
            tenants or files.
          </Faq>
          <Faq q="My spouse and I own the house together. Can we both sign?">
            Yes. Each owner gets their own signing invite, and the lease isn't complete until everyone has signed.
          </Faq>
          <Faq q="Do my tenants need an account?">
            No. They get an email with a link to sign, and that's it.
          </Faq>
          <Faq q="Is the lease legal advice?">
            No. PropZenIQ is software, not a law firm. It fills in a lease from your terms; have an attorney look over
            those terms once.
          </Faq>
          <Faq q="How do I get in?">
            Fill in the{" "}
            <button type="button" className="link-button landing-inline-link" onClick={onRequestAccess}>
              early access form
            </button>{" "}
            with a few details about your homes, and we'll set you up.
          </Faq>
        </section>

        <section className="landing-final">
          <p className="landing-final-eyebrow">A smaller to-do list starts here</p>
          <h2>Make room for a little more zen.</h2>
          <p>Send us a line about how many homes you have and where they are.</p>
          <button type="button" className="landing-cta landing-cta-light" onClick={onRequestAccess}>
            Request early access <ArrowRightIcon />
          </button>
        </section>
      </main>

      <footer className="landing-footer">
        <span className="brand landing-brand">
          <span className="brand-mark">PZ</span>
          <span className="brand-text">PropZenIQ</span>
        </span>
        <p>PropZenIQ is software, not a law firm, and doesn't give legal advice.</p>
        <p className="landing-footer-meta">
          © {new Date().getFullYear()} PropZenIQ ·{" "}
          <button type="button" className="link-button" onClick={onRequestAccess}>
            Request access
          </button>{" "}
          ·{" "}
          <button type="button" className="link-button" onClick={onLogIn}>
            Log in
          </button>
        </p>
      </footer>
    </div>
  );
}

function Feature({
  id,
  kicker,
  title,
  visual,
  flip = false,
  children,
}: {
  id: string;
  kicker: string;
  title: string;
  visual: ReactNode;
  flip?: boolean;
  children: ReactNode;
}) {
  return (
    <section id={id} className={`landing-section landing-feature-row${flip ? " landing-flip" : ""}`}>
      <div className="landing-feature-copy">
        <p className="landing-kicker">{kicker}</p>
        <h2>{title}</h2>
        {children}
      </div>
      <div className="landing-feature-visual" aria-hidden>
        {visual}
      </div>
    </section>
  );
}

function Faq({ q, children }: { q: string; children: ReactNode }) {
  return (
    <details className="landing-faq-item">
      <summary>{q}</summary>
      <p>{children}</p>
    </details>
  );
}

// --- Drawn screens: the app's real shapes, with made-up homes ------------

function PortfolioPreview() {
  return (
    <div className="landing-preview">
      <div className="landing-preview-top"><span><HomeIcon size={15} /> Your portfolio</span><span className="landing-preview-label">Illustrative preview</span></div>
      <div className="landing-preview-heading"><span>Everything in its place.</span><small>Three homes. One clear view.</small></div>
      <div className="landing-preview-homes" aria-hidden="true">
        {[{ name: "Maple Court", type: "maple" }, { name: "Harbor View", type: "harbor" }, { name: "Olive Lane", type: "olive" }].map((home) => (
          <div className="landing-preview-home" key={home.type}>
            <div className={`landing-house-art landing-house-${home.type}`}><span className="landing-house-sun" /><span className="landing-house-building"><i /><i /><i /></span><span className="landing-house-tree" /></div>
            <b>{home.name}</b><small><span /> Occupied</small>
          </div>
        ))}
      </div>
      <ThisWeek />
      <p className="landing-preview-caption"><ShieldIcon size={13} /> Your details, thoughtfully organized.</p>
    </div>
  );
}

function ThisWeek() {
  const items: { tone: string; title: string; detail: string }[] = [
    { tone: "warn", title: "An insurance renewal is coming up", detail: `${MAPLE} · in 30 days` },
    { tone: "info", title: "Time to think about the next lease", detail: `${OLIVE} · ends in 60 days` },
    { tone: "wait", title: "Just one more signature", detail: `${HARBOR} · 2 of 3 signed` },
  ];
  return (
    <div className="landing-panel landing-week" aria-hidden>
      <div className="landing-panel-head">
        <BellIcon size={16} />
        <span>This week</span>
        <em>3 open</em>
      </div>
      {items.map((item) => (
        <div key={item.title} className="landing-week-item">
          <span className={`landing-dot landing-dot-${item.tone}`} />
          <span>
            <b>{item.title}</b>
            <small>{item.detail}</small>
          </span>
        </div>
      ))}
      <div className="landing-toast">
        <span className="landing-toast-icon">
          <CheckIcon size={13} />
        </span>
        <span>
          Filed a <b>receipt</b> to {MAPLE}
          <small>Water heater replacement · $640</small>
        </span>
      </div>
    </div>
  );
}

function DocumentsMock() {
  const docs = [
    ["Signed lease", OLIVE, "Oct 28"],
    ["Insurance policy", HARBOR, "Sep 3"],
    ["Inspection", MAPLE, "Aug 19"],
  ];
  return (
    <div className="landing-stack">
      <div className="landing-panel landing-approve">
        <div className="landing-file">
          <PaperclipIcon size={15} />
          <span>IMG_4402.jpg</span>
          <small>Photo · 2 MB</small>
        </div>
        <p className="landing-approve-title">This looks like a receipt.</p>
        <dl className="landing-fields">
          <div>
            <dt>Home</dt>
            <dd>{MAPLE}</dd>
          </div>
          <div>
            <dt>Type</dt>
            <dd>Receipt</dd>
          </div>
          <div>
            <dt>Summary</dt>
            <dd>Water heater replacement by Valley Plumbing, $640.00</dd>
          </div>
        </dl>
        <div className="landing-approve-actions">
          <span className="landing-btn">File it</span>
          <span className="landing-btn landing-btn-ghost">Change</span>
        </div>
      </div>
      <div className="landing-panel landing-doclist">
        {docs.map(([type, home, when]) => (
          <div key={type} className="landing-doc">
            <FileIcon size={15} />
            <span>
              <b>{type}</b>
              <small>{home}</small>
            </span>
            <em>{when}</em>
          </div>
        ))}
      </div>
    </div>
  );
}

function InsuranceMock() {
  const policies = [
    { home: MAPLE, carrier: "Coastline Mutual · DP-48812", cover: "$450,000", left: 30, label: "Renews Nov 14", tone: "warn" },
    { home: HARBOR, carrier: "Bayside Insurance · LP-20931", cover: "$620,000", left: 290, label: "Renews Jul 2", tone: "ok" },
  ];
  return (
    <div className="landing-panel landing-policies">
      <div className="landing-panel-head">
        <ShieldIcon size={16} />
        <span>Insurance</span>
      </div>
      {policies.map((p) => (
        <div key={p.home} className="landing-policy">
          <div className="landing-policy-top">
            <b>{p.home}</b>
            <span className={`landing-tag landing-tag-${p.tone}`}>{p.label}</span>
          </div>
          <small>
            {p.carrier} · {p.cover} dwelling
          </small>
          <span className="landing-meter">
            <span className={`landing-meter-fill landing-meter-${p.tone}`} style={{ width: `${Math.min(100, (p.left / 365) * 100)}%` }} />
          </span>
        </div>
      ))}
      <div className="landing-policy landing-policy-missing">
        <div className="landing-policy-top">
          <b>{OLIVE}</b>
          <span className="landing-tag landing-tag-bad">No policy on file</span>
        </div>
        <small>3 tenants live here. Attach the landlord policy to start tracking it.</small>
      </div>
    </div>
  );
}

function HomeMock() {
  return (
    <div className="landing-panel landing-home">
      <div className="landing-home-head">
        <span>
          <b>{OLIVE}</b>
          <small>Fresno, CA</small>
        </span>
        <span className="landing-tag landing-tag-ok">Occupied</span>
      </div>
      <div className="landing-people">
        {["Maria Lopez", "Dev Patel", "Sam Chen"].map((name, i) => (
          <span key={name} className="landing-person">
            <span className={`landing-avatar landing-avatar-${i}`}>
              {name
                .split(" ")
                .map((w) => w[0])
                .join("")}
            </span>
            {name}
          </span>
        ))}
      </div>
      <div className="landing-numbers">
        <div>
          <small>Rent</small>
          <b>$2,100</b>
        </div>
        <div>
          <small>Deposit held</small>
          <b>$2,100</b>
        </div>
        <div>
          <small>Lease</small>
          <b>Jan 1 – Dec 31</b>
        </div>
      </div>
      <div className="landing-movein">
        <div className="landing-movein-top">
          <span>Move-in money</span>
          <b>$3,150 of $4,200 received</b>
        </div>
        <span className="landing-meter">
          <span className="landing-meter-fill landing-meter-info" style={{ width: "75%" }} />
        </span>
        <small>$1,050 still due before Jan 1</small>
      </div>
    </div>
  );
}

function AssistantMock() {
  return (
    <div className="landing-panel landing-chat">
      <div className="landing-panel-head">
        <SparkleIcon size={15} />
        <span>Assistant</span>
      </div>
      <div className="landing-bubble landing-bubble-me">
        <span className="landing-attach">
          <PaperclipIcon size={13} /> Maple_policy_2026.pdf
        </span>
        Here's the renewal for Maple Court.
      </div>
      <p className="landing-bubble">
        That's a Coastline Mutual landlord policy, DP-48812, with $450,000 dwelling coverage through Nov 14, 2027. File
        it under {MAPLE}? That will clear the expiring reminder.
      </p>
      <p className="landing-bubble landing-bubble-me">Yes. Then draft a renewal lease for Olive Lane at $2,175.</p>
      <p className="landing-bubble">
        Filed. The Olive Lane draft is ready to review: Jan 1 to Dec 31, $2,175 a month, same three tenants.
      </p>
    </div>
  );
}
