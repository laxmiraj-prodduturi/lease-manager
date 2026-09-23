import { useEffect, useState } from "react";
import { api, OwnerProfile } from "./api/client";
import PropertiesPage from "./pages/PropertiesPage";
import PropertyDetailPage from "./pages/PropertyDetailPage";
import LeaseReviewPage from "./pages/LeaseReviewPage";
import SettingsPage from "./pages/SettingsPage";
import AddPropertyPage from "./pages/AddPropertyPage";
import LoginPage from "./pages/LoginPage";
import SignupPage from "./pages/SignupPage";
import ChatWidget, { ChatPrompt } from "./components/ChatWidget";

type Page =
  | { name: "properties" }
  | { name: "property"; propertyId: string }
  | { name: "lease-review"; leaseId: string }
  | { name: "settings" }
  | { name: "add-property" };
type AuthScreen = "login" | "signup";

export default function App() {
  const [owner, setOwner] = useState<OwnerProfile | null | "loading">("loading");
  const [authScreen, setAuthScreen] = useState<AuthScreen>("login");
  const [page, setPage] = useState<Page>({ name: "properties" });
  const [propertiesKey, setPropertiesKey] = useState(0);
  const [chatPrompt, setChatPrompt] = useState<ChatPrompt | null>(null);

  useEffect(() => {
    api.me().then(setOwner).catch(() => setOwner(null));
  }, []);

  const openReview = (leaseId: string) => setPage({ name: "lease-review", leaseId });
  const requestChat = (text: string) => setChatPrompt({ text, nonce: Date.now() });
  const openProperty = (propertyId: string) => setPage({ name: "property", propertyId });
  const goToProperties = () => setPage({ name: "properties" });

  async function handleLogout() {
    await api.logout();
    setOwner(null);
    setPage({ name: "properties" });
  }

  function handlePropertyAdded() {
    setPropertiesKey((k) => k + 1);
    goToProperties();
  }

  if (owner === "loading") {
    return <p className="loading-state">Loading…</p>;
  }

  if (owner === null) {
    return authScreen === "login" ? (
      <LoginPage onLoggedIn={setOwner} onSwitchToSignup={() => setAuthScreen("signup")} />
    ) : (
      <SignupPage onSignedUp={setOwner} onSwitchToLogin={() => setAuthScreen("login")} />
    );
  }

  return (
    <div className="app">
      <nav className="nav">
        <span className="brand">
          <span className="brand-mark">LM</span>
          <span className="brand-text">
            Lease Manager
            <span className="brand-tagline">Portfolio dashboard</span>
          </span>
        </span>
        <span className="nav-links">
          <button
            type="button"
            className={`nav-link${page.name === "properties" ? " nav-link-active" : ""}`}
            onClick={goToProperties}
          >
            Properties
          </button>
          <button
            type="button"
            className={`nav-link${page.name === "add-property" ? " nav-link-active" : ""}`}
            onClick={() => setPage({ name: "add-property" })}
          >
            Add Property
          </button>
          <button
            type="button"
            className={`nav-link${page.name === "settings" ? " nav-link-active" : ""}`}
            onClick={() => setPage({ name: "settings" })}
          >
            Settings
          </button>
        </span>
        <span className="nav-badge" style={{ marginLeft: "auto" }}>
          <span className="nav-badge-dot" />
          {owner.name}
          <button type="button" className="link-button" onClick={handleLogout} style={{ marginLeft: "0.5rem" }}>
            Log out
          </button>
        </span>
      </nav>
      <main className="content">
        {page.name === "properties" && (
          <PropertiesPage
            key={propertiesKey}
            onOpenReview={openReview}
            onRequestChat={requestChat}
            onOpenProperty={openProperty}
          />
        )}
        {page.name === "property" && (
          <PropertyDetailPage
            propertyId={page.propertyId}
            onBack={goToProperties}
            onOpenReview={openReview}
            onRequestChat={requestChat}
          />
        )}
        {page.name === "lease-review" && <LeaseReviewPage leaseId={page.leaseId} onDone={goToProperties} />}
        {page.name === "settings" && <SettingsPage />}
        {page.name === "add-property" && (
          <AddPropertyPage onAdded={handlePropertyAdded} onCancel={goToProperties} />
        )}
      </main>
      <ChatWidget onOpenReview={openReview} prompt={chatPrompt} />
    </div>
  );
}
