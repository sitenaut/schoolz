// @vitest-environment jsdom
// @vitest-environment-options { "url": "https://localz.sitenaut.com/providers" }
// The whole app at Localz's address, against a pretend API: its own header and
// links, and signing in and out with a key that is only Localz's.
import { createHash } from "node:crypto";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HelmetProvider } from "react-helmet-async";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

const asked: { path: string; method: string; key: string | null; body: unknown }[] = [];
let signedIn = true;

function answer(url: string, init: RequestInit = {}): Response {
  const path = new URL(url).pathname;
  const key = (init.headers as Record<string, string> | undefined)?.Authorization?.replace("Bearer ", "") ?? null;
  const body = init.body ? JSON.parse(String(init.body)) : null;
  asked.push({ path, method: init.method ?? "GET", key, body });
  const json = (value: unknown, status = 200) => new Response(JSON.stringify(value), { status });
  if (path === "/site-sessions/token") return body.code === "good" ? json({ key: "szs_new", site: "localz" }) : json({ detail: "expired" }, 400);
  if (path === "/site-sessions/self") return signedIn ? json({ site: "localz", email: "j***@example.com", preferred_language: null, staff: false }) : json({}, 401);
  if (path === "/site-sessions/self/revoke") return new Response(null, { status: 204 });
  return json([]);
}

async function openAt(address: string) {
  window.history.replaceState(null, "", address);
  vi.resetModules();
  const { default: App } = await import("../App");
  return render(
    <HelmetProvider>
      <App />
    </HelmetProvider>,
  );
}

beforeEach(() => {
  asked.length = 0;
  signedIn = true;
  localStorage.clear();
  sessionStorage.clear();
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => answer(url, init)));
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("shows Localz with its own links, and asks for nothing about schools", async () => {
  await openAt("/providers");
  const signIn = await screen.findByRole("link", { name: "Sign in" });
  expect(signIn.getAttribute("href")).toBe("/login?next=%2Flocalz%2Fproviders");
  const brand = document.querySelector("a.brand")!;
  expect([brand.textContent, brand.getAttribute("href")]).toEqual(["localz", "/"]);
  expect(screen.getByRole("link", { name: "Privacy & cookies" }).getAttribute("href")).toMatch(/^http.*\/privacy\?from=localz$/);
  expect(screen.queryByText("Data audit")).toBeNull();
  expect(asked.map((a) => a.path)).not.toEqual(expect.arrayContaining(["/schools"]));
  expect(asked.every((a) => a.key === null)).toBe(true);
});

it("lets the browser follow a link to schoolz, and keeps its own links in the app", async () => {
  const errors: unknown[] = [];
  const caught = (e: ErrorEvent) => errors.push(e.error);
  window.addEventListener("error", caught);
  await openAt("/providers");
  await screen.findByRole("link", { name: "Sign in" });
  // fireEvent answers false when a handler took the tap from the browser.
  for (const name of ["Privacy & cookies", "Events"]) expect(fireEvent.click(screen.getByRole("link", { name }))).toBe(true);
  expect(errors).toEqual([]);
  expect(window.location.pathname).toBe("/providers");
  fireEvent.click(screen.getByRole("link", { name: "Find help" }));
  await waitFor(() => expect(window.location.pathname).toBe("/"));
  expect(errors).toEqual([]);
  window.removeEventListener("error", caught);
});

it("signs in through schoolz and comes back to the page it left", async () => {
  const { SiteSignInPage } = await import("./SiteSignInPage");
  const { AuthProvider } = await import("../context/AuthContext");
  const { MemoryRouter } = await import("react-router-dom");
  const go = vi.fn();
  render(
    <MemoryRouter initialEntries={["/login?next=%2Flocalz%2Fcamps"]}>
      <AuthProvider>
        <SiteSignInPage go={go} />
      </AuthProvider>
    </MemoryRouter>,
  );
  // Nothing happens until they press it.
  expect(go).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Continue with schoolz" }));
  await waitFor(() => expect(go).toHaveBeenCalled());
  const sent = new URL(go.mock.calls[0][0]);
  const pending = JSON.parse(sessionStorage.getItem("schoolz_site_sign_in")!);
  expect(sent.pathname).toBe("/continue");
  expect(sent.searchParams.get("site")).toBe("localz");
  expect(sent.searchParams.get("state")).toBe(pending.state);
  expect(sent.searchParams.get("challenge")).toBe(createHash("sha256").update(pending.verifier).digest("base64url"));
  expect(go.mock.calls[0][0]).not.toContain(pending.verifier);
  cleanup();

  await openAt(`/signed-in#code=good&state=${pending.state}`);
  await waitFor(() => expect(window.location.pathname).toBe("/camps"));
  expect(window.location.hash).toBe("");
  expect(asked.find((a) => a.path === "/site-sessions/token")!.body).toEqual({ code: "good", verifier: pending.verifier });
  expect(localStorage.getItem("schoolz_site_key")).toBe("szs_new");
  await screen.findByRole("button", { name: "j***@example.com" });
});

it.each([
  ["another tab's state", "#code=good&state=someone-elses"],
  ["a spent code", "#code=used&state=mine"],
])("refuses %s", async (_, hash) => {
  sessionStorage.setItem("schoolz_site_sign_in", JSON.stringify({ verifier: "v".repeat(43), state: "mine", next: "/localz" }));
  await openAt(`/signed-in${hash}`);
  await screen.findByRole("heading", { name: "That sign-in didn't work" });
  expect(localStorage.getItem("schoolz_site_key")).toBeNull();
});

it("forgets a key that schoolz has ended", async () => {
  localStorage.setItem("schoolz_site_key", "szs_old");
  signedIn = false;
  await openAt("/providers");
  await screen.findByRole("link", { name: "Sign in" });
  expect(localStorage.getItem("schoolz_site_key")).toBeNull();
});

it("signs out of Localz alone", async () => {
  localStorage.setItem("schoolz_site_key", "szs_mine");
  await openAt("/providers");
  fireEvent.click(await screen.findByRole("button", { name: "j***@example.com" }));
  expect(screen.queryByRole("menuitem", { name: "My family" })).toBeNull();
  fireEvent.click(screen.getByRole("menuitem", { name: "Sign out" }));
  await screen.findByRole("link", { name: "Sign in" });
  expect(asked).toContainEqual({ path: "/site-sessions/self/revoke", method: "POST", key: "szs_mine", body: null });
  expect(localStorage.getItem("schoolz_site_key")).toBeNull();
  expect(asked.some((a) => a.path === "/site-sessions" && a.method === "DELETE")).toBe(false);
});
