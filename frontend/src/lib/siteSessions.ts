import { apiFetch } from "../api";

/** Signing in to our other sites with a schoolz account
 * (docs/SITES_DESIGN.md, backend routers/site_sessions.py). */

export type SiteSession = {
  id: string;
  site: string;
  device: string | null;
  created_at: string;
  last_used_at: string;
};

const SITE_NAMES = new Map([
  ["localz", "Localz"],
  ["campz", "Campz"],
]);

export function siteName(site: string): string | undefined {
  return SITE_NAMES.get(site);
}

/** A one-time code for `site`, and the full address that carries it there.
 * It rides in the # part, which browsers never send to a server. */
export async function continueTo(site: string, challenge: string, state: string): Promise<string> {
  const res = await apiFetch("/site-sessions/authorize", { method: "POST", body: JSON.stringify({ site, challenge }) });
  if (!res.ok) throw new Error(`authorize failed: ${res.status}`);
  const { code, callback_url } = await res.json();
  return `${callback_url}#${new URLSearchParams({ code, state })}`;
}

export async function fetchSiteSessions(): Promise<SiteSession[]> {
  const res = await apiFetch("/site-sessions");
  if (!res.ok) throw new Error(`site sessions failed: ${res.status}`);
  return res.json();
}

export async function endSiteSession(id: string): Promise<boolean> {
  try {
    return (await apiFetch(`/site-sessions/${encodeURIComponent(id)}`, { method: "DELETE" })).ok;
  } catch {
    return false;
  }
}

/** Ends every sign-in to our other sites, on every device. */
export async function endAllSiteSessions(): Promise<boolean> {
  try {
    return (await apiFetch("/site-sessions", { method: "DELETE" })).ok;
  } catch {
    return false;
  }
}
