import { GA_CAMPZ_MEASUREMENT_ID, GA_MEASUREMENT_ID as GA_SCHOOLZ_MEASUREMENT_ID } from "../authConfig";
import { SITE_URL } from "./site";
import { CURRENT_LANG, ROUTER_BASENAME, stripLangPrefix } from "./i18n";
import { GRADEZ_DOCUMENT } from "./gradezPath";
import { isLocalzPath } from "./localzPath";
import { ON_CAMPZ, SITE_ORIGIN, pathAt, sharedCookieDomain } from "./sites";

const INTERNAL_KEY = "schoolz_internal";
const OPTOUT_KEY = "schoolz_ga_optout";
const OPTOUT_COOKIE = "ga_optout";

// Each site with analytics reports to its own property.
const GA_MEASUREMENT_ID = ON_CAMPZ ? GA_CAMPZ_MEASUREMENT_ID : GA_SCHOOLZ_MEASUREMENT_ID;

type GtagParams = Record<string, string | number | boolean | undefined>;

declare global {
  interface Window {
    dataLayer?: unknown[];
  }
}

// Personal or token-bearing routes are reported as their template, never the
// real path, so an invite token or anything about a child can't reach Google.
// Everything else is a public page whose real path (a school's slug) is
// exactly what landing-page reporting needs.
const PRIVATE_PREFIXES = ["/account", "/admin", "/children", "/family", "/gradez", "/kids", "/gmail", "/login", "/signed-in", "/register", "/forgot-password", "/reset-password", "/start"];
const TOKEN_ROUTES: [RegExp, string][] = [
  [/^\/invites\/[^/]+$/, "/invites/:token"],
  [/^\/student-invites\/[^/]+$/, "/student-invites/:token"],
];

/** Whether nothing about a page goes to Google. Localz's never does, the
 * camp pages included while they are Localz's; on Campz they are Campz's. */
export function isUnmeasured(pathname: string, onCampz = ON_CAMPZ): boolean {
  return !onCampz && isLocalzPath(pathname);
}

/** Campz's own short addresses, and never which camp: a camp's page is one
 * path for all of them, as in our own visit count. */
function campzPath(pathname: string): string {
  if (/^\/localz\/camps\/r\/[^/]+$/.test(pathname)) return "/r/:camp";
  return pathname.replace(/^\/localz\/camps(?=\/|$)/, "") || "/";
}

/** The path (plus utm_* only) that GA sees for a page. utm_* stays so
 * campaign attribution works; every other query param (?school=, ?q=,
 * click ids, OAuth codes) is dropped. */
export function analyticsPath(pathname: string, search: string, onCampz = ON_CAMPZ): string {
  if (onCampz) pathname = campzPath(pathname);
  for (const [pattern, template] of TOKEN_ROUTES) {
    if (pattern.test(pathname)) return template;
  }
  if (PRIVATE_PREFIXES.some((p) => pathname === p || pathname.startsWith(`${p}/`))) return pathname.split("/").slice(0, 2).join("/");
  const params = new URLSearchParams(search);
  const kept = new URLSearchParams();
  for (const [k, v] of params) if (k.toLowerCase().startsWith("utm_")) kept.set(k.toLowerCase(), v.slice(0, 100));
  const qs = kept.toString();
  return pathname + (qs ? `?${qs}` : "");
}

type SchoolRef = { id: string; slug: string };

export type SchoolViews = {
  /** The path GA should see: a school opened by id is reported under its slug,
   * so one school isn't split across two page rows. */
  path: string;
  surface?: "today" | "school_page" | "class_page";
  /** Slugs this page view counts toward, one school_view event each. */
  slugs: string[];
};

// A feed with more schools than this is someone browsing, not a family.
const MAX_TODAY_SCHOOLS = 10;

/** Which schools a page view should be credited to, for per-school counts.
 * Today shows one card per active school, so each gets credit; a school page
 * (or one of its class pages) credits that school. Everything else credits
 * none: Calendar and Lunch are per-visitor views, not per-school pages. */
export function schoolViews(pathname: string, allSchools: SchoolRef[], activeSchools: SchoolRef[]): SchoolViews {
  if (pathname === "/") {
    return { path: pathname, surface: "today", slugs: activeSchools.slice(0, MAX_TODAY_SCHOOLS).map((s) => s.slug) };
  }
  const m = pathname.match(/^\/schools\/([^/]+)(\/[^/]+)?$/);
  if (!m) return { path: pathname, slugs: [] };
  const school = allSchools.find((s) => s.slug === m[1] || s.id === m[1]);
  const slug = school?.slug ?? m[1];
  return {
    path: `/schools/${slug}${m[2] ?? ""}`,
    surface: m[2] ? "class_page" : "school_page",
    slugs: [slug],
  };
}

export type TrackGate ={ id: string; webdriver: boolean; hostname: string; siteHostname: string };

/** Measurement is on only for a real browser on the real production host.
 * The hostname check keeps a prod build opened on localhost, a Fly preview
 * or the prerender service's internal address out of the numbers; webdriver
 * keeps Playwright/headless renders (including our own prerender pass) out. */
export function shouldTrack({ id, webdriver, hostname, siteHostname }: TrackGate): boolean {
  return Boolean(id) && !webdriver && hostname === siteHostname;
}

function siteHostname(): string {
  try {
    return new URL(SITE_ORIGIN || SITE_URL).hostname;
  } catch {
    return "";
  }
}

let ready = false;

function gtag(..._args: unknown[]): void {
  // gtag.js only understands the Arguments object, not a plain array.
  // eslint-disable-next-line prefer-rest-params
  (window.dataLayer ||= []).push(arguments);
}

/** True in a browser flagged as the team's own (a staff sign-in or ?internal=1). */
export function isInternalTraffic(): boolean {
  try {
    return localStorage.getItem(INTERNAL_KEY) === "1";
  } catch {
    return false;
  }
}

/** Marks this browser as the owner's/tester's so its traffic can be
 * excluded by GA's Internal traffic data filter (matches traffic_type). */
export function setInternalTraffic(internal: boolean): void {
  try {
    if (internal) localStorage.setItem(INTERNAL_KEY, "1");
    else localStorage.removeItem(INTERNAL_KEY);
  } catch {
    /* private mode: flag just won't persist */
  }
  if (ready) gtag("set", { traffic_type: internal ? "internal" : undefined });
}

/** ?internal=1 on any URL flags this browser once; ?internal=0 clears it. */
function applyInternalQueryFlag(): void {
  const v = new URLSearchParams(window.location.search).get("internal");
  if (v === "1") setInternalTraffic(true);
  else if (v === "0") setInternalTraffic(false);
}

/** The opt-out is one small cookie shared by our sites, holding only that
 * choice: turned off on schoolz's Privacy page, analytics is off on Campz. */
const optOutCookie = () => document.cookie.split("; ").includes(`${OPTOUT_COOKIE}=1`);

function writeOptOutCookie(optOut: boolean): void {
  const domain = sharedCookieDomain();
  document.cookie = [
    `${OPTOUT_COOKIE}=${optOut ? "1" : ""}`,
    "path=/",
    `max-age=${optOut ? 400 * 24 * 3600 : 0}`, // 400 days: the longest a browser keeps one
    "samesite=lax",
    ...(domain ? [`domain=${domain}`, "secure"] : []),
  ].join("; ");
}

export function isAnalyticsOptedOut(): boolean {
  try {
    return optOutCookie() || localStorage.getItem(OPTOUT_KEY) === "1";
  } catch {
    return false;
  }
}

/** Per-device opt-out (Privacy page). GA's own documented switch, a
 * window["ga-disable-<ID>"] flag, stops hits immediately without a reload. */
export function setAnalyticsOptOut(optOut: boolean): void {
  optedOutThisVisit = optOut;
  try {
    writeOptOutCookie(optOut);
    // Kept here only when the cookie wasn't: a copy per address would bring
    // the choice back after it was undone on another site. This is also what
    // moves a choice made before the cookie, on every visit (initAnalytics),
    // which renews it too.
    if (optOut && !optOutCookie()) localStorage.setItem(OPTOUT_KEY, "1");
    else localStorage.removeItem(OPTOUT_KEY);
  } catch {
    /* private mode: nothing was being stored across visits anyway */
  }
  applyDisableFlag();
}

// True while the visitor is on a Localz page (AppShell sets it on every route
// change). Nothing about a Localz visit goes to Google (lib/localz.ts): not a
// page view, not an event from the chat assistant, and not the hits gtag.js
// sends on its own (engagement time), which only the disable flag stops.
let pausedForPage = false;
// What the visitor chose on this page load, which holds even where
// localStorage can't keep it (a private window).
let optedOutThisVisit: boolean | null = null;

export function setAnalyticsPausedForPage(paused: boolean): void {
  pausedForPage = paused;
  applyDisableFlag();
}

/** GA's own documented switch, window["ga-disable-<ID>"]: while it's set,
 * gtag.js sends nothing at all, its automatic hits included. */
function applyDisableFlag(): void {
  if (GA_MEASUREMENT_ID) (window as unknown as Record<string, unknown>)[`ga-disable-${GA_MEASUREMENT_ID}`] = (optedOutThisVisit ?? isAnalyticsOptedOut()) || pausedForPage;
}

// gtag.js is ~150 KB. Members come first: it isn't fetched until the page has
// finished loading and the browser is idle, so it never competes with the
// app's own bundle or API calls. Hits pushed before then wait in dataLayer
// and are sent when the script arrives.
function loadWhenIdle(): void {
  const inject = () => {
    const script = document.createElement("script");
    script.async = true;
    script.src = `https://www.googletagmanager.com/gtag/js?id=${encodeURIComponent(GA_MEASUREMENT_ID)}`;
    document.head.appendChild(script);
  };
  const afterLoad = () => {
    if (typeof window.requestIdleCallback === "function") window.requestIdleCallback(inject, { timeout: 4000 });
    else setTimeout(inject, 1500); // Safari has no requestIdleCallback
  };
  if (document.readyState === "complete") afterLoad();
  else window.addEventListener("load", afterLoad, { once: true });
}

export function initAnalytics(): void {
  if (ready || typeof window === "undefined") return;
  if (isAnalyticsOptedOut()) {
    setAnalyticsOptOut(true);
    return;
  }
  if (!shouldTrack({ id: GA_MEASUREMENT_ID, webdriver: !!navigator.webdriver, hostname: window.location.hostname, siteHostname: siteHostname() })) return;
  // Localz (help with food, housing, ...) never loads GA: someone landing
  // there gets no third-party script at all. Pages reached later skip their
  // hits in AppShell.
  if (isUnmeasured(stripLangPrefix(window.location.pathname))) return;
  // Gradez shows a child's schoolwork: same rule, and nothing is sent later
  // either, because leaving Gradez is a page load.
  if (GRADEZ_DOCUMENT) return;

  applyInternalQueryFlag();
  window.dataLayer = window.dataLayer || [];
  loadWhenIdle();

  gtag("js", new Date());
  gtag("config", GA_MEASUREMENT_ID, {
    send_page_view: false,
    allow_google_signals: false,
    allow_ad_personalization_signals: false,
    // A cookie of Campz's own, not sent to our other sites or shared with
    // schoolz's: one person's visits aren't tied together across sites.
    ...(ON_CAMPZ ? { cookie_domain: "none", cookie_prefix: "campz", page_referrer: outsideReferrer(document.referrer) } : {}),
    ...(isInternalTraffic() ? { traffic_type: "internal" } : {}),
  });
  // Cleaned from the first moment, so an event sent before the first page
  // view (the chat opened during the auth hold) doesn't carry the full address.
  const address = window.location.pathname.startsWith(ROUTER_BASENAME)
    ? window.location.pathname.slice(ROUTER_BASENAME.length) || "/"
    : window.location.pathname;
  const routerPath = pathAt(address);
  gtag("set", pageParams(REPORTED_ORIGIN, analyticsPath(routerPath, window.location.search), document.title));
  ready = true;
}

const REPORTED_ORIGIN = SITE_ORIGIN || SITE_URL || (typeof window === "undefined" ? "" : window.location.origin);

/** Where a visit to Campz came from, by site only: a reload's referrer is
 * the full address of the camp that was open. */
export function outsideReferrer(referrer: string): string {
  try {
    return new URL(referrer).origin;
  } catch {
    return "";
  }
}

/** The page someone was on before this one, as GA may see it. */
export function gaReferrer(pathname: string): string {
  return ON_CAMPZ ? REPORTED_ORIGIN + analyticsPath(pathname, "") : window.location.origin + pathname;
}

const DEFAULT_TITLE = "schoolz";

/** The title GA may see. A page with no SeoHead of its own keeps whatever
 * title was set last, so after a Localz listing ("<program> · <org> ·
 * Localz") a visit to /family went to Google under that program's name;
 * nothing about a Localz visit may (lib/localz.ts). On Campz every title is
 * the site's name, since a camp's page is titled with the camp. */
export function analyticsTitle(title: string, onCampz = ON_CAMPZ): string {
  if (onCampz) return "Campz";
  return /·\s*Localz\s*$/.test(title) ? DEFAULT_TITLE : title;
}

/** The page address and title GA may see: the cleaned path (analyticsPath)
 * on the site's origin, and a title that is never a Localz listing's. */
export function pageParams(origin: string, path: string, title: string): { page_location: string; page_title: string } {
  return { page_location: `${origin}${ROUTER_BASENAME}${path}`, page_title: analyticsTitle(title) };
}

export function gaPageView(pathname: string, search: string, extra?: GtagParams): void {
  if (!ready || pausedForPage) return;
  const page = pageParams(REPORTED_ORIGIN, analyticsPath(pathname, search), document.title);
  // Every later hit carries these too. Without the set, an event (a button
  // press, school_view) or one of gtag.js's own hits reports the browser's
  // full address and title instead: query string, invite path and all.
  gtag("set", page);
  gtag("event", "page_view", { ...page, language: CURRENT_LANG, ...extra });
}

export function gaEvent(name: string, params?: GtagParams): void {
  if (!ready || pausedForPage) return;
  gtag("event", name, params);
}

/** User-scoped properties (register each as a custom dimension in GA).
 * Values are single strings, 36 chars max, per GA's limit. */
export function gaSetUserProperties(props: Record<string, string | undefined>): void {
  if (!ready) return;
  const clean: Record<string, string | undefined> = {};
  for (const [k, v] of Object.entries(props)) clean[k] = v ? v.slice(0, 36) : undefined;
  gtag("set", "user_properties", clean);
}
