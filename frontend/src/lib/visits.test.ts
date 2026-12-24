// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { countVisit, listingVisitPath, shellCountsVisit, visitSource } from "./visits";

function sentSource(fetchMock: ReturnType<typeof vi.fn>): string {
  const init = fetchMock.mock.calls[0][1] as RequestInit;
  return JSON.parse(init.body as string).source;
}

describe("visit source", () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    sessionStorage.clear();
    localStorage.clear();
    // No sendBeacon, so countVisit falls back to fetch and the body is readable.
    Object.defineProperty(navigator, "sendBeacon", { configurable: true, value: undefined });
    fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("labels a session that starts from one of our own pages self, not team", () => {
    vi.spyOn(document, "referrer", "get").mockReturnValue(`https://${window.location.hostname}/calendar`);
    expect(visitSource()).toBe("self");
  });

  it("names the one of our other sites that sent the visit, and tidies the address", async () => {
    const { noteArrival } = await import("./visits");
    window.history.replaceState(null, "", "/calendar?from=localz&day=2026-12-24#x");
    noteArrival();
    expect(window.location.pathname + window.location.search + window.location.hash).toBe("/calendar?day=2026-12-24#x");
    expect(visitSource()).toBe("localz");
    window.history.replaceState(null, "", "/");
  });

  it("ignores a made-up site", () => {
    window.history.replaceState(null, "", "/?from=anything");
    expect(visitSource()).toBe("direct");
    window.history.replaceState(null, "", "/");
  });

  it("counts a browser flagged as the team's under team", () => {
    localStorage.setItem("schoolz_internal", "1");
    countVisit("/calendar");
    expect(sentSource(fetchMock)).toBe("team");
  });

  it("counts everyone else by where they came from", () => {
    countVisit("/calendar");
    expect(sentSource(fetchMock)).toBe("direct");
  });

  it("counts a crawler under crawler, even in a browser flagged as the team's", async () => {
    vi.resetModules();
    vi.doMock("./prerenderReady", () => ({ IS_CRAWLER: true, IS_OWN_RENDER: false }));
    localStorage.setItem("schoolz_internal", "1");
    const visits = await import("./visits");
    visits.countVisit("/calendar");
    expect(sentSource(fetchMock)).toBe("crawler");
    vi.doUnmock("./prerenderReady");
  });

  it("doesn't count prerender.py's own render at all", async () => {
    vi.resetModules();
    vi.doMock("./prerenderReady", () => ({ IS_CRAWLER: false, IS_OWN_RENDER: true }));
    const visits = await import("./visits");
    visits.countVisit("/calendar");
    expect(fetchMock).not.toHaveBeenCalled();
    vi.doUnmock("./prerenderReady");
  });
});

describe("a Localz listing's visit", () => {
  it("is counted with the camps when the listing is a camp, else with every other listing", () => {
    expect(listingVisitPath({ is_camp: true })).toBe("/localz/r/:camp");
    expect(listingVisitPath({ is_camp: false })).toBe("/localz/r/:id");
    // A listing from an API that doesn't say yet (a deploy in between).
    expect(listingVisitPath({})).toBe("/localz/r/:id");
  });

  it("is counted with the other listings when the listing is gone or didn't load", () => {
    expect(listingVisitPath(null)).toBe("/localz/r/:id");
  });

  it("is left to the listing's page: the shell counts every route but a listing's", () => {
    expect(shellCountsVisit("/localz/r/:id")).toBe(false);
    for (const route of ["/", "/localz", "/localz/camps", "/schools/:schoolId"]) expect(shellCountsVisit(route)).toBe(true);
  });
});
