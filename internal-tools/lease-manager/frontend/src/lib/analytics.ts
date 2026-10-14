// Google Analytics 4, for the public pages only (home, request access,
// login, sign-up). Inside the app, where tenant names, addresses and
// documents live, GA is switched off and nothing is sent.
//
// gtag loads on the first public page view, and only if
// VITE_GA_MEASUREMENT_ID was set when the frontend was built. Page views
// are sent by hand (send_page_view: false), since the app swaps screens
// itself rather than loading pages.

declare global {
  interface Window {
    dataLayer: unknown[];
    gtag?: (...args: unknown[]) => void;
  }
}

const MEASUREMENT_ID = import.meta.env.VITE_GA_MEASUREMENT_ID?.trim() ?? "";
const DISABLE_FLAG = `ga-disable-${MEASUREMENT_ID}`;

let loaded = false;

function setEnabled(enabled: boolean) {
  // GA's documented off switch: while true, gtag sends nothing at all.
  (window as unknown as Record<string, boolean>)[DISABLE_FLAG] = !enabled;
}

function load() {
  if (loaded || !MEASUREMENT_ID) return;
  loaded = true;
  window.dataLayer = window.dataLayer || [];
  window.gtag = function gtag() {
    // gtag.js reads the arguments object itself, not an array.
    // eslint-disable-next-line prefer-rest-params
    window.dataLayer.push(arguments);
  };
  window.gtag("js", new Date());
  window.gtag("config", MEASUREMENT_ID, { send_page_view: false });
  const script = document.createElement("script");
  script.async = true;
  script.src = `https://www.googletagmanager.com/gtag/js?id=${encodeURIComponent(MEASUREMENT_ID)}`;
  document.head.appendChild(script);
}

/** Records a view of a public page, e.g. "/" or "/request-access". */
export function trackPublicPage(path: string, title: string) {
  if (!MEASUREMENT_ID) return;
  load();
  setEnabled(true);
  window.gtag?.("event", "page_view", {
    page_path: path,
    page_location: window.location.origin + path,
    page_title: title,
  });
}

/** A public-page action worth counting, e.g. a submitted access request. */
export function trackPublicEvent(name: string, params: Record<string, string | number> = {}) {
  if (!MEASUREMENT_ID || !loaded) return;
  window.gtag?.("event", name, params);
}

/** Logged in: stop sending anything until the owner logs out again. */
export function pauseAnalytics() {
  if (MEASUREMENT_ID) setEnabled(false);
}
