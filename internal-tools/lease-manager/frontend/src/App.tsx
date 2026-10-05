import { useEffect, useState } from "react";
import { api, OwnerProfile } from "./api/client";
import PropertiesPage from "./pages/PropertiesPage";
import PropertyDetailPage from "./pages/PropertyDetailPage";
import LeaseReviewPage from "./pages/LeaseReviewPage";
import SettingsPage from "./pages/SettingsPage";
import DocumentsPage from "./pages/DocumentsPage";
import ActivityPage from "./pages/ActivityPage";
import AddPropertyPage from "./pages/AddPropertyPage";
import LoginPage from "./pages/LoginPage";
import SignupPage from "./pages/SignupPage";
import ChatWidget, { ChatPrompt } from "./components/ChatWidget";
import { ClockIcon, FileIcon, HomeIcon, LogoutIcon, PlusIcon, SettingsIcon } from "./components/icons";
import { avatarTint } from "./components/ui";
import { initials } from "./lib/leaseRows";

type Page =
  | { name: "properties" }
  | { name: "property"; propertyId: string }
  | { name: "lease-review"; leaseId: string }
  | { name: "settings" }
  | { name: "documents" }
  | { name: "activity" }
  | { name: "add-property" };
type AuthScreen = "login" | "signup";

export default function App() {
  const [owner, setOwner] = useState<OwnerProfile | null | "loading">("loading");
  const [authScreen, setAuthScreen] = useState<AuthScreen>("login");
  const [page, setPage] = useState<Page>({ name: "properties" });
  const [propertiesKey, setPropertiesKey] = useState(0);
  const [chatPrompt, setChatPrompt] = useState<ChatPrompt | null>(null);

  // Pages swap in place rather than routing, so without this a long page
  // left scrolled down opens the next one mid-way.
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [page]);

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
    return (
      <div className="boot-screen">
        <span className="brand-mark brand-mark-pulse">LM</span>
      </div>
    );
  }

  if (owner === null) {
    return authScreen === "login" ? (
      <LoginPage onLoggedIn={setOwner} onSwitchToSignup={() => setAuthScreen("signup")} />
    ) : (
      <SignupPage onSignedUp={setOwner} onSwitchToLogin={() => setAuthScreen("login")} />
    );
  }

  // The property drill-down and lease review both live "under" Properties,
  // so that entry stays highlighted while the owner is inside them.
  const section =
    page.name === "settings" || page.name === "add-property" || page.name === "documents" || page.name === "activity"
      ? page.name
      : "properties";
  const navItems = [
    { id: "properties", label: "Portfolio", icon: <HomeIcon />, go: goToProperties },
    { id: "add-property", label: "Add property", icon: <PlusIcon />, go: () => setPage({ name: "add-property" }) },
    { id: "documents", label: "Documents", icon: <FileIcon size={18} />, go: () => setPage({ name: "documents" }) },
    { id: "activity", label: "Activity", icon: <ClockIcon />, go: () => setPage({ name: "activity" }) },
    { id: "settings", label: "Lease settings", icon: <SettingsIcon />, go: () => setPage({ name: "settings" }) },
  ];

  return (
    <div className="app">
      <aside className="sidebar">
        <span className="brand">
          <span className="brand-mark">LM</span>
          <span className="brand-text">
            Lease Manager
            <span className="brand-tagline">Portfolio dashboard</span>
          </span>
        </span>
        <nav className="side-nav">
          <span className="side-nav-title">Workspace</span>
          {navItems.map((item) => (
            <button
              key={item.id}
              type="button"
              className={`side-link${section === item.id ? " side-link-active" : ""}`}
              aria-current={section === item.id ? "page" : undefined}
              onClick={item.go}
            >
              {item.icon}
              <span>{item.label}</span>
            </button>
          ))}
        </nav>
        <div className="side-footer">
          <span className="avatar avatar-lg" style={avatarTint(owner.name)}>
            {initials(owner.name)}
          </span>
          <span className="side-user">
            <span className="side-user-name">{owner.name}</span>
            <span className="side-user-email">{owner.email}</span>
          </span>
          <button type="button" className="icon-button" onClick={handleLogout} title="Log out" aria-label="Log out">
            <LogoutIcon />
          </button>
        </div>
      </aside>
      <main className="content">
        {page.name === "properties" && (
          <PropertiesPage
            key={propertiesKey}
            onOpenReview={openReview}
            onRequestChat={requestChat}
            onOpenProperty={openProperty}
            onAddProperty={() => setPage({ name: "add-property" })}
            ownerName={owner.name}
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
        {page.name === "documents" && <DocumentsPage />}
        {page.name === "activity" && <ActivityPage />}
        {page.name === "add-property" && (
          <AddPropertyPage onAdded={handlePropertyAdded} onCancel={goToProperties} />
        )}
      </main>
      <ChatWidget onOpenReview={openReview} prompt={chatPrompt} />
    </div>
  );
}
