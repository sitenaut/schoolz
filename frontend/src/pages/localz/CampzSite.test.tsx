// @vitest-environment jsdom
// @vitest-environment-options { "url": "https://campz.sitenaut.com/" }
// The whole app at Campz's address once it has moved, against a pretend API:
// its own header, menu and addresses, and nothing said to Google about which
// camp someone opened.
import { cleanup, configure, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HelmetProvider } from "react-helmet-async";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

// The first test also loads the app itself.
configure({ asyncUtilTimeout: 5000 });

const listing = {
  id: "camp-1", name: "Lakeside Day Camp", organization_name: "Lake Y", location_name: null, description: "By the lake.", phone: null,
  address: null, city: "Medford", hours_text: null, categories: ["kids-family"], complete: true, statewide: false, last_assured_on: null,
  eligibility: null, email: null, website: null, postal_code: null, latitude: null, longitude: null, eligibility_text: null,
  application_process: null, fees: null, required_documents: [], languages: [], accessibility: null, transportation: null,
  service_areas: [], taxonomy_names: [], alert: null, missing_core: [], source: "camps", source_url: null, updated_at: "2026-12-24T00:00:00Z",
  is_camp: true,
};

function answer(url: string): Response {
  const path = new URL(url).pathname;
  const json = (value: unknown) => new Response(JSON.stringify(value), { status: 200 });
  if (path === "/camps/search") return json({ items: [{ id: "camp-1", name: listing.name, organization_name: "Lake Y", city: "Medford", latitude: null, longitude: null, source: "camps", has_details: false, subjects: [] }], total: 1 });
  if (path === "/resources/camp-1" || path === "/resources/old-copy") return json(listing);
  return json([]);
}

async function openAt(address: string) {
  window.history.replaceState(null, "", address);
  vi.resetModules();
  const { default: App } = await import("../../App");
  return render(
    <HelmetProvider>
      <App />
    </HelmetProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  vi.stubEnv("VITE_LIVE_SITES", "localz,campz");
  vi.stubGlobal("fetch", vi.fn(async (url: string) => answer(url)));
  vi.stubGlobal("ResizeObserver", class { observe() {} disconnect() {} });
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

const hrefOf = (name: string) => screen.getByRole("link", { name }).getAttribute("href");

it("is the camps page, under Campz's own name and menu", async () => {
  await openAt("/");
  expect((await screen.findByRole("link", { name: "Lakeside Day Camp" })).getAttribute("href")).toBe("/r/camp-1");
  const brand = document.querySelector("a.brand")!;
  expect([brand.textContent, brand.getAttribute("href")]).toEqual(["campz", "/"]);
  expect(document.documentElement.dataset.site).toBe("campz");
  expect(hrefOf("Camps")).toBe("/");
  expect(hrefOf("Localz")).toBe("https://localz.sitenaut.com/?from=campz");
  expect(hrefOf("Events")).toBe("https://schoolz.sitenaut.com/local?from=campz");
  await waitFor(() => expect(document.title).toBe("Summer camps in South Jersey · Campz"));
  // Localz's crisis lines and Quick exit aren't for someone picking a camp.
  expect(screen.queryByText("Quick exit")).toBeNull();
});

it("opens a camp at its short address, and signs in from there", async () => {
  await openAt("/");
  fireEvent.click(await screen.findByRole("link", { name: "Lakeside Day Camp" }));
  await screen.findByRole("heading", { name: "Lakeside Day Camp" });
  expect(window.location.pathname).toBe("/r/camp-1");
  expect(hrefOf("All camps")).toBe("/");
  expect(hrefOf("Sign in")).toBe("/login?next=%2Flocalz%2Fcamps%2Fr%2Fcamp-1");
  await waitFor(() => expect(document.title).toBe("Lakeside Day Camp · Lake Y · Campz"));
});

it("sends an old copy's address on to the camp, and an unknown page home", async () => {
  await openAt("/r/old-copy");
  await screen.findByRole("heading", { name: "Lakeside Day Camp" });
  expect(window.location.pathname).toBe("/r/camp-1");
  cleanup();
  await openAt("/nothing-here");
  await screen.findByRole("link", { name: "Lakeside Day Camp" });
  expect(window.location.pathname).toBe("/");
});
