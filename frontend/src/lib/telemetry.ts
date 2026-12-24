import {
  createReactRouterV7Options,
  FaroRoutes as FaroRoutesImpl,
  getWebInstrumentations,
  initializeFaro,
  ReactIntegration,
  type Faro,
  type TransportItem,
} from "@grafana/faro-react";
import { TracingInstrumentation } from "@grafana/faro-web-tracing";
import { createRoutesFromChildren, matchRoutes, Routes, useLocation, useNavigationType } from "react-router-dom";
import { API_URL, APP_VERSION, FARO_URL } from "../authConfig";
import { GRADEZ_DOCUMENT } from "./gradezPath";
import { IS_PRERENDER } from "./prerenderReady";

let faroInstance: Faro | null = null;

// Query params that can carry a credential or one-time token - stripped
// wholesale rather than allowlisted, since a new one (e.g. a future OAuth
// provider's own param name) should be dropped by default, not leaked by
// default. Supabase's OAuth callback also puts tokens in the #hash, which
// is dropped in full below (a hash has no other legitimate use in this app).
// Ad-platform click ids (fbclid, gclid, msclkid) are stripped for the same
// reason: each is a unique per-click identifier that can be correlated back
// to an individual ad impression by the platform that issued it. The app
// reads fbclid once, in-browser, purely to label a visit "facebook" (see
// lib/visits.ts) and never sends it anywhere.
const SENSITIVE_PARAMS = [
  "code",
  "token",
  "access_token",
  "refresh_token",
  "state",
  "fbclid",
  "gclid",
  "msclkid",
];

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** Rewrites a URL/path to strip credentials and collapse an invite token to
 * its route template, so it's safe to store/display in Grafana Cloud. */
export function scrubUrl(url: string): string {
  let result = url;

  // The #hash (Supabase OAuth: #access_token=...&refresh_token=...) has no
  // legitimate use here - drop it entirely rather than parsing it.
  const hashIndex = result.indexOf("#");
  if (hashIndex !== -1) {
    result = result.slice(0, hashIndex);
  }

  try {
    const isAbsolute = /^https?:\/\//i.test(result);
    const parsed = new URL(result, isAbsolute ? undefined : "http://scrub.invalid");
    let changed = false;
    for (const param of SENSITIVE_PARAMS) {
      if (parsed.searchParams.has(param)) {
        parsed.searchParams.delete(param);
        changed = true;
      }
    }
    // A path carried in a param is a URL of its own: sign-in keeps where to
    // return in ?next=, so /login?next=/connect?code=... held a live connect
    // code one level down, where the loop above never looked.
    for (const [key, value] of [...parsed.searchParams]) {
      if (!value.startsWith("/")) continue;
      const inner = scrubUrl(value);
      if (inner !== value) {
        parsed.searchParams.set(key, inner);
        changed = true;
      }
    }
    if (changed) {
      const search = parsed.searchParams.toString();
      const path = parsed.pathname + (search ? `?${search}` : "");
      result = isAbsolute ? parsed.origin + path : path;
    }
  } catch {
    // Not a parseable URL (e.g. a bare route template) - fall through.
  }

  // Path segments that are a credential. A guardian-invite token lets
  // whoever accepts it see a child's schoolwork; the approval codes are the
  // device-flow keys' (Backpack Capture, API keys, connected apps, prod secrets).
  result = result.replace(/\/(student-account-|student-)?invites\/[^/?#]+/, "/$1invites/:token");
  result = result.replace(/\/(capture-devices|admin\/api-keys|admin\/family-connections)\/requests\/[^/?#]+/, "/$1/requests/:code");
  result = result.replace(/\/admin\/secret-requests\/(?!approve\b|poll\b)[^/?#]+/, "/admin/secret-requests/:code");
  // Which Localz resource someone opened (a shelter, a recovery program) is
  // nobody's business, monitoring included.
  // At Localz's and Campz's own addresses it is just /r/<id>.
  result = result.replace(/(\/localz(?:\/camps)?|^https?:\/\/(?:localz|campz)\.[^/]+(?:\/(?:es|zh|ko|hi))?|^(?:\/(?:es|zh|ko|hi))?)\/r\/[^/?#]+/, "$1/r/:id");
  return result;
}

function scrubValue(value: unknown): unknown {
  if (typeof value === "string" && (value.startsWith("http") || value.startsWith("/") || value.includes("invites/") || value.includes("/localz/"))) {
    return scrubUrl(value);
  }
  return value;
}

/** Every string in a payload, however deep. A trace item is
 * `{resourceSpans: [{scopeSpans: [{spans: [{attributes: [{key: "http.url",
 * value: {stringValue}}]}]}]}]}`: a one-level walk sent every fetch span's
 * URL, invite tokens included, to Grafana Cloud unscrubbed. */
export function scrubDeep(value: unknown, depth = 0): unknown {
  if (typeof value === "string") return scrubValue(value);
  if (!value || typeof value !== "object" || depth > 12) return value;
  if (Array.isArray(value)) {
    for (let i = 0; i < value.length; i++) value[i] = scrubDeep(value[i], depth + 1);
    return value;
  }
  const record = value as Record<string, unknown>;
  for (const key of Object.keys(record)) record[key] = scrubDeep(record[key], depth + 1);
  return value;
}

function scrubItem<P>(item: TransportItem<P>): TransportItem<P> {
  if (item.meta.page?.url) {
    item.meta.page.url = scrubUrl(item.meta.page.url);
  }
  if (item.meta.view?.name) {
    item.meta.view.name = scrubUrl(item.meta.view.name);
  }
  scrubDeep(item.payload);
  return item;
}

export function initTelemetry(): void {
  // A prerender render isn't a person; each one counted as a new RUM session.
  // A Gradez document shows a child's schoolwork and reports nothing.
  if (!FARO_URL || faroInstance || IS_PRERENDER || GRADEZ_DOCUMENT) return;

  faroInstance = initializeFaro({
    url: FARO_URL,
    app: {
      // Must match the Frontend Observability app name registered in
      // Grafana Cloud for this collector key ("schoolz-faro", created from
      // the stock tutorial snippet without renaming) - Faro's collector
      // validates this and silently drops/rejects data on a mismatch,
      // which is exactly what showed up as "Never received any data".
      name: "schoolz-faro",
      version: APP_VERSION,
      environment: import.meta.env.MODE === "production" ? "prod" : "local",
    },
    sessionTracking: { samplingRate: 1 },
    instrumentations: [
      // Faro 2's defaults add navigation tracking and rage-click ("frustration")
      // detection. Off, so RUM collects what it did on 1.19 until someone
      // decides those are worth having (and checks what they record).
      ...getWebInstrumentations({ captureConsole: true, trackNavigation: false }).filter(
        (i) => i.name !== "@grafana/faro-web-sdk:instrumentation-frustration",
      ),
      new TracingInstrumentation({
        instrumentationOptions: {
          // API only - never Supabase, never any third-party host.
          propagateTraceHeaderCorsUrls: [new RegExp("^" + escapeRegExp(API_URL))],
        },
      }),
      new ReactIntegration({
        router: createReactRouterV7Options({
          createRoutesFromChildren,
          matchRoutes,
          Routes,
          useLocation,
          useNavigationType,
        }),
      }),
    ],
    beforeSend: scrubItem,
  });

  // Tag the session before anything else can report. AppShell sets the
  // real auth attributes once the auth check resolves - but if that check
  // never resolves, which is the failure this is here to catch, it never
  // runs at all and every signal from that session would otherwise carry
  // no auth information whatsoever.
  faroInstance.api.setSession({
    ...faroInstance.api.getSession(),
    attributes: { auth_state: "pending" },
  });
}

export function getFaro(): Faro | null {
  return faroInstance;
}

// FaroRoutes renders faro's *internal* Routes reference, which is only
// assigned when initializeFaro runs createReactRouterV7Options. With RUM
// off (no VITE_FARO_URL - every local build) that reference is undefined
// and React throws #130 on every route, blanking the whole app. Prod never
// saw it because RUM is on there. Fall back to the plain router Routes -
// also in a prerender render and a Gradez document, where initTelemetry
// deliberately skips Faro.
export const FaroRoutes: typeof Routes = FARO_URL && !IS_PRERENDER && !GRADEZ_DOCUMENT ? (FaroRoutesImpl as typeof Routes) : Routes;
