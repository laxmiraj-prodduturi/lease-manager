import { useEffect, useState } from "react";
import { api, OwnerProfile, SESSION_EXPIRED_EVENT } from "./api/client";
import ErrorBoundary from "./components/ErrorBoundary";
import PropertiesPage from "./pages/PropertiesPage";
import PropertyDetailPage from "./pages/PropertyDetailPage";
import LeaseReviewPage from "./pages/LeaseReviewPage";
import SettingsPage from "./pages/SettingsPage";
import DocumentsPage from "./pages/DocumentsPage";
import ActivityPage from "./pages/ActivityPage";
import RemindersPage from "./pages/RemindersPage";
import AddPropertyPage from "./pages/AddPropertyPage";
import LoginPage from "./pages/LoginPage";
import SignupPage from "./pages/SignupPage";
import ForgotPasswordPage from "./pages/ForgotPasswordPage";
import ResetPasswordPage from "./pages/ResetPasswordPage";
import LandingPage from "./pages/LandingPage";
import RequestAccessPage from "./pages/RequestAccessPage";
import ChatWidget, { ChatPrompt } from "./components/ChatWidget";
import { BellIcon, ClockIcon, FileIcon, HomeIcon, LogoutIcon, SettingsIcon } from "./components/icons";
import { avatarTint } from "./components/ui";
import { initials } from "./lib/leaseRows";
import { pauseAnalytics, trackPublicPage } from "./lib/analytics";

type Page =
  | { name: "properties" }
  | { name: "property"; propertyId: string }
  | { name: "lease-review"; leaseId: string }
  | { name: "settings" }
  | { name: "documents" }
  | { name: "activity" }
  | { name: "reminders" }
  | { name: "add-property" };
type AuthScreen = "landing" | "login" | "signup" | "forgot-password" | "request-access";

// Logged-out screens have their own paths (/, /login, /signup,
// /forgot-password, /request-access), so they can be linked to and the
// back button works.
const AUTH_PATHS: Record<AuthScreen, string> = {
  landing: "/",
  login: "/login",
  signup: "/signup",
  "forgot-password": "/forgot-password",
  "request-access": "/request-access",
};

// Page titles as analytics reports them.
const AUTH_TITLES: Record<AuthScreen, string> = {
  landing: "Home",
  login: "Log in",
  signup: "Sign up",
  "forgot-password": "Forgot password",
  "request-access": "Request early access",
};

function screenFromPath(): AuthScreen {
  const match = (Object.keys(AUTH_PATHS) as AuthScreen[]).find((s) => AUTH_PATHS[s] === window.location.pathname);
  return match ?? "landing";
}

// A password reset email links to /?reset=<token>. Read it once, then drop
// it from the address bar so the one-time link doesn't linger in history.
function takeResetToken(): string | null {
  const params = new URLSearchParams(window.location.search);
  const token = params.get("reset");
  if (token) {
    params.delete("reset");
    const query = params.toString();
    window.history.replaceState(null, "", window.location.pathname + (query ? `?${query}` : ""));
  }
  return token;
}

export default function App() {
  const [owner, setOwner] = useState<OwnerProfile | null | "loading">("loading");
  const [authScreen, setAuthScreenState] = useState<AuthScreen>(screenFromPath);
  const [resetToken, setResetToken] = useState<string | null>(takeResetToken);
  const [page, setPage] = useState<Page>({ name: "properties" });
  const [propertiesKey, setPropertiesKey] = useState(0);
  const [chatPrompt, setChatPrompt] = useState<ChatPrompt | null>(null);
  const [openReminders, setOpenReminders] = useState(0);

  // The sidebar badge: how many reminders are open. Rechecked on every page
  // change, since most actions that clear one happen on other pages.
  const refreshReminderCount = () =>
    api
      .listReminders()
      .then((rs) => setOpenReminders(rs.filter((r) => r.status === "open").length))
      .catch(() => {
        /* a badge is a convenience */
      });

  // Pages swap in place rather than routing, so without this a long page
  // left scrolled down opens the next one mid-way.
  useEffect(() => {
    window.scrollTo(0, 0);
    if (owner && owner !== "loading") void refreshReminderCount();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page, owner]);

  // Any request that finds the session expired sends the owner back to log
  // in, rather than leaving each page to show its own error.
  useEffect(() => {
    const expired = () => setOwner(null);
    window.addEventListener(SESSION_EXPIRED_EVENT, expired);
    return () => window.removeEventListener(SESSION_EXPIRED_EVENT, expired);
  }, []);

  useEffect(() => {
    api.me().then(setOwner).catch(() => setOwner(null));
  }, []);

  useEffect(() => {
    const onPop = () => setAuthScreenState(screenFromPath());
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  // Analytics covers the logged-out pages only; inside the app it's off.
  // A reset link is skipped too: it's one person's private page.
  useEffect(() => {
    if (owner === "loading") return;
    if (owner || resetToken) pauseAnalytics();
    else trackPublicPage(AUTH_PATHS[authScreen], AUTH_TITLES[authScreen]);
  }, [owner, authScreen, resetToken]);

  // Once logged in, the address goes back to / (the app has no paths of its own).
  useEffect(() => {
    if (owner && owner !== "loading" && window.location.pathname !== "/") {
      window.history.replaceState(null, "", "/");
    }
  }, [owner]);

  function setAuthScreen(screen: AuthScreen) {
    if (window.location.pathname !== AUTH_PATHS[screen]) window.history.pushState(null, "", AUTH_PATHS[screen]);
    setAuthScreenState(screen);
    window.scrollTo(0, 0);
  }

  const openReview = (leaseId: string) => setPage({ name: "lease-review", leaseId });
  const requestChat = (text: string) => setChatPrompt({ text, nonce: Date.now() });
  const openProperty = (propertyId: string) => setPage({ name: "property", propertyId });
  const goToProperties = () => setPage({ name: "properties" });

  async function handleLogout() {
    await api.logout();
    setOwner(null);
    setAuthScreen("login");
    setPage({ name: "properties" });
  }

  function handlePropertyAdded() {
    setPropertiesKey((k) => k + 1);
    goToProperties();
  }

  if (owner === "loading") {
    return (
      <div className="boot-screen">
        <span className="brand-mark brand-mark-pulse">PZ</span>
      </div>
    );
  }

  // Shown even to someone already logged in: they opened the link to
  // change this account's password.
  if (resetToken) {
    return (
      <ResetPasswordPage
        token={resetToken}
        onReset={(o) => {
          setResetToken(null);
          setOwner(o);
        }}
        onRequestNewLink={() => {
          setResetToken(null);
          setOwner(null);
          setAuthScreen("forgot-password");
        }}
      />
    );
  }

  if (owner === null) {
    if (authScreen === "signup") {
      return <SignupPage onSignedUp={setOwner} onSwitchToLogin={() => setAuthScreen("login")} />;
    }
    if (authScreen === "forgot-password") {
      return <ForgotPasswordPage onBackToLogin={() => setAuthScreen("login")} />;
    }
    if (authScreen === "request-access") {
      return <RequestAccessPage onBackHome={() => setAuthScreen("landing")} onLogIn={() => setAuthScreen("login")} />;
    }
    if (authScreen === "landing") {
      return <LandingPage onLogIn={() => setAuthScreen("login")} onRequestAccess={() => setAuthScreen("request-access")} />;
    }
    return (
      <LoginPage
        onLoggedIn={setOwner}
        onSwitchToSignup={() => setAuthScreen("signup")}
        onForgotPassword={() => setAuthScreen("forgot-password")}
      />
    );
  }

  // The property drill-down, lease review and Add property all live "under"
  // Portfolio, so that entry stays highlighted while the owner is inside them.
  const section =
    page.name === "settings" ||
    page.name === "documents" ||
    page.name === "activity" ||
    page.name === "reminders"
      ? page.name
      : "properties";
  const navItems = [
    { id: "properties", label: "Portfolio", icon: <HomeIcon />, go: goToProperties },
    {
      id: "reminders",
      label: "Reminders",
      icon: <BellIcon />,
      go: () => setPage({ name: "reminders" }),
      badge: openReminders,
    },
    { id: "documents", label: "Documents", icon: <FileIcon size={18} />, go: () => setPage({ name: "documents" }) },
    { id: "activity", label: "Activity", icon: <ClockIcon />, go: () => setPage({ name: "activity" }) },
    { id: "settings", label: "Lease settings", icon: <SettingsIcon />, go: () => setPage({ name: "settings" }) },
  ];

  return (
    <div className="app">
      <aside className="sidebar">
        <span className="brand">
          <span className="brand-mark">PZ</span>
          <span className="brand-text">
            PropZenIQ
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
              {"badge" in item && item.badge ? <span className="side-badge">{item.badge}</span> : null}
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
        <ErrorBoundary resetKey={page}>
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
        {page.name === "reminders" && (
          <RemindersPage onRequestChat={requestChat} onOpenProperty={openProperty} onChanged={refreshReminderCount} />
        )}
        {page.name === "add-property" && (
          <AddPropertyPage onAdded={handlePropertyAdded} onCancel={goToProperties} />
        )}
        </ErrorBoundary>
      </main>
      <ChatWidget onOpenReview={openReview} prompt={chatPrompt} />
    </div>
  );
}
