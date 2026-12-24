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
export type SiteKey = "schoolz" | "localz";

export const SITE_NAME: Record<SiteKey, string> = { schoolz: "schoolz", localz: "Localz" };

export type Sites = {
  /** The site this page was loaded on. */
  here: SiteKey;
  /** Sites that have moved to their own address. */
  live: ReadonlySet<string>;
  origin: Record<SiteKey, string>;
};

export function siteFromHost(hostname: string): SiteKey {
  return hostname.toLowerCase().startsWith("localz.") ? "localz" : "schoolz";
}

/** Each site's origin, from either one's: `https://schoolz.x` and
 * `https://localz.x`, or `http://localhost:5173` and `http://localz.localhost:5173`. */
export function originsFrom(anyOrigin: string): Record<SiteKey, string> {
  if (!anyOrigin) return { schoolz: "", localz: "" };
  const url = new URL(anyOrigin);
  const parent = url.host.replace(/^(schoolz|localz)\./, "");
  const named = parent !== url.host && !/^localhost(:|$)/.test(parent);
  return { schoolz: `${url.protocol}//${named ? "schoolz." : ""}${parent}`, localz: `${url.protocol}//localz.${parent}` };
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
/** Which of our sites a referrer's host is, if any. */
export function siteAtHost(hostname: string, sites: Sites = SITES): SiteKey | null {
  const keys = Object.keys(sites.origin) as SiteKey[];
  return keys.find((k) => sites.origin[k] && new URL(sites.origin[k]).hostname === hostname) ?? null;
}

/** Localz is at its own address, and this isn't it. */
export const LOCALZ_LEFT = ON_SCHOOLZ && SITES.live.has("localz");
/** Where "home" is on this site. */
export const HOME = ON_SCHOOLZ ? "/" : "/localz";

const LOCALZ = /^\/localz(?=[/?#]|$)/;
// Pages every site has at the same address.
const EVERYWHERE = /^\/(login|signed-in)\/?(?=[?#]|$)/;

function siteOf(path: string, sites: Sites): SiteKey {
  if (LOCALZ.test(path)) return sites.here === "localz" || sites.live.has("localz") ? "localz" : "schoolz";
  return sites.here === "localz" && EVERYWHERE.test(path) ? "localz" : "schoolz";
}

function addressOn(site: SiteKey, path: string, lang: Lang): string {
  const short = site === "localz" ? path.replace(LOCALZ, "") : path;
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
  const site = LOCALZ.test(path) && sites.live.has("localz") ? "localz" : "schoolz";
  return sites.origin[site] + addressOn(site, path, lang);
}

/** The app's name for the page at `address` (a path, no language prefix). */
export function pathAt(address: string, sites: Sites = SITES): string {
  if (sites.here === "schoolz" || EVERYWHERE.test(address) || LOCALZ.test(address)) return address;
  return address === "/" ? "/localz" : `/localz${address}`;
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
