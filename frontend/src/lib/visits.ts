import { API_URL } from "../authConfig";
import { isInternalTraffic } from "./analytics";
import { IS_CRAWLER, IS_OWN_RENDER } from "./prerenderReady";
import { SITE, SITE_NAME, siteAtHost } from "./sites";

const SOURCE_KEY = "schoolz_visit_source";
const SEEN_KEY = "schoolz_visit_seen";

/** Where this visit came from, worked out once and remembered for the rest
 * of the browser session (first-touch attribution): a reader who lands on
 * /chcomms from Facebook and then clicks through to /survey should count as
 * one Facebook visitor on both pages, not "facebook" then "direct".
 *
 * Deliberately coarse - a label like "facebook" or "direct", never the full
 * referring URL and never a click id. Facebook appends `fbclid`, a unique
 * per-click identifier: we read it as a signal that the click came from
 * Facebook and then throw it away. It is never stored or sent anywhere. */
export function visitSource(): string {
  try {
    const remembered = sessionStorage.getItem(SOURCE_KEY);
    if (remembered) return remembered;
  } catch {
    /* private mode / storage disabled - fall through and just compute it */
  }

  const source = computeSource();
  try {
    sessionStorage.setItem(SOURCE_KEY, source);
  } catch {
    /* non-fatal: we simply recompute on the next page */
  }
  return source;
}

/** At startup: remembers which of our other sites sent this visit, and takes
 * the note (lib/sites.ts:withFrom) out of the address, so it isn't shared or
 * bookmarked. */
export function noteArrival(): void {
  const params = new URLSearchParams(window.location.search);
  if (!params.has("from")) return;
  visitSource();
  params.delete("from");
  const query = params.toString();
  window.history.replaceState(window.history.state, "", window.location.pathname + (query ? `?${query}` : "") + window.location.hash);
}

function computeSource(): string {
  if (typeof window === "undefined") return "direct";
  const params = new URLSearchParams(window.location.search);

  // An explicit campaign tag always wins - it's the one the link author chose.
  const utm = (params.get("utm_source") || "").trim().toLowerCase();
  if (utm) return sanitize(utm);

  // A link from one of our other sites, which names itself.
  const from = params.get("from") ?? "";
  if (from in SITE_NAME && from !== SITE) return from;

  // Facebook's own click id, present even when the referrer is stripped
  // (the in-app browser often sends none).
  if (params.has("fbclid")) return "facebook";

  const referrer = document.referrer;
  if (!referrer) return "direct";
  try {
    const host = new URL(referrer).hostname.toLowerCase().replace(/^www\./, "");
    // A session that starts from one of our own pages (a link opened in a
    // new tab) - a visitor of any kind, not the team; that's "team" below.
    if (host === window.location.hostname) return "self";
    const ours = siteAtHost(host);
    if (ours) return ours;
    if (/(^|\.)facebook\.com$|(^|\.)fb\.(com|me)$/.test(host)) return "facebook";
    if (/(^|\.)instagram\.com$/.test(host)) return "instagram";
    if (/(^|\.)google\./.test(host)) return "google";
    if (/(^|\.)nextdoor\.com$/.test(host)) return "nextdoor";
    return sanitize(host);
  } catch {
    return "other";
  }
}

function sanitize(value: string): string {
  const cleaned = value.replace(/[^a-z0-9.-]/g, "").slice(0, 40);
  return cleaned || "other";
}

/** The route every Localz listing has (AppShell's template for /localz/r/<id>). */
export const LISTING_ROUTE = "/localz/r/:id";
/** The row camp listings are counted on. The backend's allowlist has to name
 * it too (`CAMP_LISTING_PATH`, routers/analytics.py), or the server files it
 * under LISTING_ROUTE without a word; the visit report reads it by this name. */
export const CAMP_LISTING_PATH = "/localz/r/:camp";

/** Whether the shell counts a visit to `route` when the address changes.
 * Not a Localz listing: its page counts it once the listing has loaded
 * (LocalzResourcePage), so counting here too would count it twice. */
export function shellCountsVisit(route: string): boolean {
  return route !== LISTING_ROUTE;
}

/** The path a Localz listing's visit is counted under: summer camp listings
 * as one group, every other listing as another. A kind of listing, never
 * which one - /privacy promises the listing someone opens isn't recorded.
 * `listing` is null when it couldn't be loaded or is gone. */
export function listingVisitPath(listing: { is_camp?: boolean } | null): string {
  return listing?.is_camp ? CAMP_LISTING_PATH : LISTING_ROUTE;
}

/** Counts one visit to `path`, at most once per browser session, so the
 * number reads as "people who came to this page" rather than being
 * inflated by back-and-forth navigation.
 *
 * Fire-and-forget: a failure here must never affect the page. The backend
 * stores only an aggregate (day, path, source) counter - see the PageVisit
 * model for why there's deliberately nothing per-visitor in it. */
export function countVisit(path: string): void {
  if (IS_OWN_RENDER) return;
  try {
    const seen: string[] = JSON.parse(sessionStorage.getItem(SEEN_KEY) || "[]");
    if (seen.includes(path)) return;
    sessionStorage.setItem(SEEN_KEY, JSON.stringify([...seen, path]));
  } catch {
    /* storage unavailable: count it, at the cost of possible duplicates */
  }

  // A crawler or automated browser (lib/prerenderReady.ts), and the team's
  // own browsing (the same flag GA's internal-traffic filter reads), are
  // each counted under their own label so the report can leave them out.
  const source = IS_CRAWLER ? "crawler" : isInternalTraffic() ? "team" : visitSource();
  const body = JSON.stringify({ path, source });
  try {
    // sendBeacon survives the page being closed mid-request, which a plain
    // fetch does not - it's the difference between counting someone who
    // bounces after two seconds and losing them.
    if (navigator.sendBeacon) {
      navigator.sendBeacon(`${API_URL}/page-views`, new Blob([body], { type: "application/json" }));
      return;
    }
  } catch {
    /* fall through to fetch */
  }
  fetch(`${API_URL}/page-views`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body,
    keepalive: true,
  }).catch(() => undefined);
}
