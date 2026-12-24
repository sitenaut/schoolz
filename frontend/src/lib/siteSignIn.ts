import { API_URL } from "../authConfig";
import { HOME, SITE, hrefFor, isOnAnotherSite } from "./sites";
import { safeNext } from "./safeNext";

/** Another site's own sign-in with a schoolz account (docs/SITES_DESIGN.md):
 * OAuth's authorization-code flow with PKCE, ending in a key that works only
 * for this site's features. The verifier never leaves this tab, so a code
 * seen by anyone else is no use to them. */

const KEY = "schoolz_site_key";
const PENDING = "schoolz_site_sign_in";
export const SIGNED_OUT_EVENT = "schoolz-site-signed-out";

type Pending = { verifier: string; state: string; next: string };

export function getSiteKey(): string | null {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null;
  }
}

/** Forgets the key, but only the one that was refused: a slow answer to the
 * last sign-in's request must not end the new one. */
export function dropSiteKey(refused?: string): void {
  try {
    if (refused !== undefined && localStorage.getItem(KEY) !== refused) return;
    localStorage.removeItem(KEY);
  } catch {
    /* storage blocked: there was no key to keep */
  }
  window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
}

function base64url(bytes: Uint8Array): string {
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

const random = () => base64url(crypto.getRandomValues(new Uint8Array(32)));

/** The schoolz address that asks "Continue to Localz?", after noting in this
 * tab what the answer must match. `next` is an app path to come back to. */
export async function signInAddress(next: string): Promise<string> {
  const pending: Pending = { verifier: random(), state: random(), next: safeNext(next) };
  sessionStorage.setItem(PENDING, JSON.stringify(pending));
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(pending.verifier));
  const query = new URLSearchParams({ site: SITE, challenge: base64url(new Uint8Array(digest)), state: pending.state });
  return hrefFor(`/continue?${query}`);
}

/** Trades the code schoolz sent back (in the address's # part) for this
 * site's key. Resolves to the page to return to, or null when the answer
 * doesn't belong to a sign-in this tab started. */
export async function finishSignIn(hash: string): Promise<string | null> {
  let pending: Pending | null;
  try {
    pending = JSON.parse(sessionStorage.getItem(PENDING) ?? "null");
    sessionStorage.removeItem(PENDING);
  } catch {
    return null;
  }
  const answer = new URLSearchParams(hash.replace(/^#/, ""));
  const code = answer.get("code");
  if (!pending || !code || answer.get("state") !== pending.state) return null;
  try {
    const res = await fetch(`${API_URL}/site-sessions/token`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code, verifier: pending.verifier }),
    });
    if (!res.ok) return null;
    localStorage.setItem(KEY, (await res.json()).key);
  } catch {
    return null;
  }
  const next = safeNext(pending.next);
  return isOnAnotherSite(next) ? HOME : next;
}
