import {
  UNSAFE_createBrowserHistory as createBrowserHistory,
  createPath,
  parsePath,
  type NavigateOptions,
  type To,
} from "react-router";
import { CURRENT_LANG, localizedPath, stripLangPrefix, type Lang } from "./i18n";
import { IS_PRERENDER } from "./prerenderReady";
import { SITE_URL } from "./site";

/** One app, several addresses (docs/SITES_DESIGN.md). Inside the app every
 * page keeps one name whichever site shows it: `/localz/food` is Localz's
 * food page in a <Link>, in the visit counter and in the stored crawler
 * pages. Only here, at the edge, does a name become an address:
 * `localz.sitenaut.com/food` once Localz has moved, `/localz/food` until then. */
export type SiteKey = "schoolz" | "localz" | "campz";

export const SITE_NAME: Record<SiteKey, string> = { schoolz: "schoolz", localz: "Localz", campz: "Campz" };

/** Where each site's pages sit among the app's names, narrowest first: the
 * camp pages are Localz's until Campz takes them. The API does the same
 * (backend/sites.py:_AREAS). */
const AREAS: [site: SiteKey, area: RegExp][] = [
  ["campz", /^\/localz\/camps(?=[/?#]|$)/],
  ["localz", /^\/localz(?=[/?#]|$)/],
];
const ROOT: Record<SiteKey, string> = { schoolz: "", localz: "/localz", campz: "/localz/camps" };

export type Sites = {
  /** The site this page was loaded on. */
  here: SiteKey;
  /** Sites that have moved to their own address. */
  live: ReadonlySet<string>;
  origin: Record<SiteKey, string>;
};

export function siteFromHost(hostname: string): SiteKey {
  return (/^(localz|campz)\./.exec(hostname.toLowerCase())?.[1] as SiteKey | undefined) ?? "schoolz";
}

/** Each site's origin, from any one's: `https://schoolz.x` and
 * `https://localz.x`, or `http://localhost:5173` and `http://localz.localhost:5173`. */
export function originsFrom(anyOrigin: string): Record<SiteKey, string> {
  if (!anyOrigin) return { schoolz: "", localz: "", campz: "" };
  const url = new URL(anyOrigin);
  const parent = url.host.replace(/^(schoolz|localz|campz)\./, "");
  const named = parent !== url.host && !/^localhost(:|$)/.test(parent);
  const on = (prefix: string) => `${url.protocol}//${prefix}${parent}`;
  return { schoolz: on(named ? "schoolz." : ""), localz: on("localz."), campz: on("campz.") };
}

const SITES: Sites = {
  here: typeof window === "undefined" ? "schoolz" : siteFromHost(window.location.hostname),
  live: new Set((import.meta.env.VITE_LIVE_SITES ?? "").split(",").map((s: string) => s.trim())),
  origin: originsFrom(SITE_URL),
};

export const SITE: SiteKey = SITES.here;
/** The account itself, My family and admin live only on schoolz. Another site
 * holds its own limited sign-in (lib/siteSignIn.ts), which the API refuses
 * for all of those. */
export const ON_SCHOOLZ = SITE === "schoolz";
/** This site's public address. */
export const SITE_ORIGIN = SITES.origin[SITE];

/** What a cookie all of our sites can read is set on ("sitenaut.com"), or
 * null where there is no such parent (localhost, a preview). */
export function sharedCookieDomain(host: string = typeof window === "undefined" ? "" : window.location.hostname): string | null {
  const parent = /^(?:schoolz|localz|campz)\.([^.]+\.[^.]+)$/.exec(host)?.[1];
  return parent ?? null;
}

/** Which of our sites a referrer's host is, if any. */
export function siteAtHost(hostname: string, sites: Sites = SITES): SiteKey | null {
  const keys = Object.keys(sites.origin) as SiteKey[];
  return keys.find((k) => sites.origin[k] && new URL(sites.origin[k]).hostname === hostname) ?? null;
}

/** Localz is at its own address, and this isn't it. */
export const LOCALZ_LEFT = ON_SCHOOLZ && SITES.live.has("localz");
/** Where "home" is on this site. */
export const HOME = ROOT[SITE] || "/";
/** On Campz: its own look, menu and measurements. */
export const ON_CAMPZ = SITE === "campz";

// Pages every site has at the same address.
const EVERYWHERE = /^\/(login|signed-in)\/?(?=[?#]|$)/;

/** The site with the page: the narrowest one that has moved, or is this one. */
function ownerOf(path: string, sites: Sites, here: SiteKey | null): SiteKey {
  return AREAS.find(([site, area]) => area.test(path) && (site === here || sites.live.has(site)))?.[0] ?? "schoolz";
}

function siteOf(path: string, sites: Sites): SiteKey {
  return EVERYWHERE.test(path) ? sites.here : ownerOf(path, sites, sites.here);
}

function addressOn(site: SiteKey, path: string, lang: Lang): string {
  // Sign-in has the same address everywhere, so there's nothing to take off.
  const short = path.startsWith(ROOT[site]) ? path.slice(ROOT[site].length) : path;
  return localizedPath(short.startsWith("/") ? short : `/${short}`, lang);
}

/** Tells the next site's visit counter where the visit came from. It also
 * makes the address one that localz.sitenaut.com's old permanent redirect
 * never covered, for the browsers that still remember it. */
function withFrom(address: string, from: SiteKey): string {
  const { pathname = "/", search = "", hash = "" } = parsePath(address);
  return `${pathname}${search ? `${search}&` : "?"}from=${from}${hash}`;
}

/** What goes in an href for an app path: a path on this site, or a full
 * address when the page is on another one. */
export function hrefFor(path: string, lang: Lang = CURRENT_LANG, sites: Sites = SITES): string {
  const site = siteOf(path, sites);
  const address = addressOn(site, path, lang);
  if (site === sites.here) return address;
  return sites.origin[site] + (IS_PRERENDER ? address : withFrom(address, sites.here));
}

/** The one address search engines should know a page by. */
export function canonicalUrl(path: string, lang: Lang, sites: Sites = SITES): string {
  const site = ownerOf(path, sites, null);
  return sites.origin[site] + addressOn(site, path, lang);
}

/** The app's name for the page at `address` (a path, no language prefix). */
export function pathAt(address: string, sites: Sites = SITES): string {
  if (sites.here === "schoolz" || EVERYWHERE.test(address) || AREAS.some(([, area]) => area.test(address))) return address;
  return ROOT[sites.here] + (address === "/" ? "" : address);
}

/** A Localz listing's page. A summer camp's is Campz's once Campz has moved,
 * and a name of its own is what says so (backend/sites.py:listing_path). */
export function listingPath(listing: { id: string; is_camp?: boolean }, sites: Sites = SITES): string {
  const onCampz = listing.is_camp && (sites.here === "campz" || sites.live.has("campz"));
  return `${onCampz ? ROOT.campz : ROOT.localz}/r/${listing.id}`;
}

/** Where to go instead, when this page now lives on another site. nginx
 * redirects first; this covers the dev server and an app left open. */
export function movedTo(address: string, sites: Sites = SITES): string | null {
  const path = pathAt(address, sites);
  return siteOf(path, sites) === sites.here ? null : hrefFor(path, CURRENT_LANG, sites);
}

const isElsewhere = (href: string) => /^https?:/.test(href);

/** Whether an app path is a page on another of our sites. */
export function isOnAnotherSite(path: string): boolean {
  return isElsewhere(hrefFor(path));
}

/** Leaves a plain tap on a link to another of our sites to the browser. The
 * router would otherwise take it, and refuse: its navigate() throws for any
 * address on another host. Listens ahead of React, which listens on #root. */
export function followLinksToOtherSites(win: Window = window, sites: Sites = SITES): () => void {
  const onClick = (event: MouseEvent) => {
    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const link = (event.target as Element | null)?.closest?.("a[href]") as HTMLAnchorElement | null;
    if (link && link.origin !== win.location.origin && Object.values(sites.origin).includes(link.origin)) event.stopPropagation();
  };
  win.addEventListener("click", onClick, true);
  return () => win.removeEventListener("click", onClick, true);
}

/** The browser's address bar as the router sees it: app paths in and out,
 * with this site's addresses on the other side. Going to a page on another
 * site is a page load: by a link (followLinksToOtherSites) or a plain
 * window.location with hrefFor, never by navigate(), which throws. */
export function createSiteHistory(win: Window = window, sites: Sites = SITES, leave = (href: string, replace: boolean) => (replace ? win.location.replace(href) : win.location.assign(href))) {
  const browser = createBrowserHistory({ window: win, v5Compat: true });
  const appLocation = <L extends { pathname: string }>(location: L): L => ({
    ...location,
    // The router strips the language prefix itself (its basename).
    pathname: localizedPath(pathAt(stripLangPrefix(location.pathname), sites), CURRENT_LANG),
  });
  const address = (to: To) => {
    const { pathname = "/", search = "", hash = "" } = typeof to === "string" ? parsePath(to) : to;
    return hrefFor(createPath({ pathname: stripLangPrefix(pathname), search, hash }), CURRENT_LANG, sites);
  };
  const go = (replace: boolean) => (to: To, state?: NavigateOptions["state"]) => {
    const href = address(to);
    if (isElsewhere(href)) leave(href, replace);
    else browser[replace ? "replace" : "push"]({ search: "", hash: "", ...parsePath(href) }, state);
  };
  return {
    ...browser,
    get action() {
      return browser.action;
    },
    get location() {
      return appLocation(browser.location);
    },
    listen: (fn: Parameters<typeof browser.listen>[0]) => browser.listen((update) => fn({ ...update, location: appLocation(update.location) })),
    createHref: address,
    // NavLink compares these with the location above, so they stay app paths.
    encodeLocation: (to: To) => {
      const { pathname = "/", search = "", hash = "" } = typeof to === "string" ? parsePath(to) : to;
      return { pathname: new URL(pathname, "http://x").pathname, search, hash };
    },
    push: go(false),
    replace: go(true),
  };
}
