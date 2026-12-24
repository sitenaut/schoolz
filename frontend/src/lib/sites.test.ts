// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SITE_PAGES, sitePage } from "../../sitePages";
import { type Sites, canonicalUrl, createSiteHistory, hrefFor, listingPath, movedTo, originsFrom, pathAt, sharedCookieDomain, siteFromHost } from "./sites";

const origin = originsFrom("https://schoolz.sitenaut.com");
const before: Sites = { here: "schoolz", live: new Set(), origin };
const schoolz: Sites = { here: "schoolz", live: new Set(["localz"]), origin };
const localz: Sites = { here: "localz", live: new Set(["localz"]), origin };
// Once Campz has moved too.
const both = new Set(["localz", "campz"]);
const campz: Sites = { here: "campz", live: both, origin };
const localzAfter: Sites = { here: "localz", live: both, origin };
const schoolzAfter: Sites = { here: "schoolz", live: both, origin };

describe("which site, and where each one is", () => {
  it("reads the site from the address", () => {
    expect(siteFromHost("localz.sitenaut.com")).toBe("localz");
    expect(siteFromHost("localz.localhost")).toBe("localz");
    expect(siteFromHost("campz.sitenaut.com")).toBe("campz");
    for (const host of ["schoolz.sitenaut.com", "localhost", "schoolz-web.internal"]) expect(siteFromHost(host)).toBe("schoolz");
  });

  it("finds both origins from either", () => {
    expect(origin).toEqual({ schoolz: "https://schoolz.sitenaut.com", localz: "https://localz.sitenaut.com", campz: "https://campz.sitenaut.com" });
    for (const url of Object.values(origin)) expect(originsFrom(url)).toEqual(origin);
    const local = { schoolz: "http://localhost:5173", localz: "http://localz.localhost:5173", campz: "http://campz.localhost:5173" };
    expect(originsFrom("http://localhost:5173")).toEqual(local);
    expect(originsFrom("http://localz.localhost:5173")).toEqual(local);
    expect(originsFrom("http://frontend:3000").schoolz).toBe("http://frontend:3000");
  });
});

describe("links", () => {
  it("don't change until a site moves", () => {
    for (const path of ["/", "/localz", "/localz/r/abc?x=1#top", "/local", "/login?next=%2Flocalz"]) expect(hrefFor(path, "en", before)).toBe(path);
    expect(hrefFor("/localz/food", "es", before)).toBe("/es/localz/food");
  });

  it("from schoolz go to Localz's own address, saying where they came from", () => {
    expect(hrefFor("/localz", "en", schoolz)).toBe("https://localz.sitenaut.com/?from=schoolz");
    expect(hrefFor("/localz/food?county=Camden#list", "es", schoolz)).toBe("https://localz.sitenaut.com/es/food?county=Camden&from=schoolz#list");
    // Events stays on schoolz until Eventz moves.
    expect(hrefFor("/local", "en", schoolz)).toBe("/local");
    expect(hrefFor("/localzfoo", "en", schoolz)).toBe("/localzfoo");
  });

  it("on Localz are short, and leave it for everything else", () => {
    expect(hrefFor("/localz", "en", localz)).toBe("/");
    expect(hrefFor("/localz/r/abc", "zh", localz)).toBe("/zh/r/abc");
    expect(hrefFor("/login?next=%2Flocalz%2Fcamps", "en", localz)).toBe("/login?next=%2Flocalz%2Fcamps");
    expect(hrefFor("/privacy", "en", localz)).toBe("https://schoolz.sitenaut.com/privacy?from=localz");
    expect(hrefFor("/local", "ko", localz)).toBe("https://schoolz.sitenaut.com/ko/local?from=localz");
  });

  it("give search engines one address per page", () => {
    expect(canonicalUrl("/localz/food", "en", before)).toBe("https://schoolz.sitenaut.com/localz/food");
    for (const sites of [schoolz, localz]) {
      expect(canonicalUrl("/localz/food", "en", sites)).toBe("https://localz.sitenaut.com/food");
      expect(canonicalUrl("/schools/x", "es", sites)).toBe("https://schoolz.sitenaut.com/es/schools/x");
    }
  });
});

describe("Campz, which takes the camp pages out of Localz", () => {
  it("changes nothing until it moves", () => {
    expect(hrefFor("/localz/camps", "en", localz)).toBe("/camps");
    expect(hrefFor("/localz/camps", "en", schoolz)).toBe("https://localz.sitenaut.com/camps?from=schoolz");
    expect(listingPath({ id: "abc", is_camp: true }, localz)).toBe("/localz/r/abc");
    expect(canonicalUrl("/localz/camps", "en", localz)).toBe("https://localz.sitenaut.com/camps");
  });

  it("is where every other site links for camps, and for nothing else", () => {
    expect(hrefFor("/localz/camps", "en", schoolzAfter)).toBe("https://campz.sitenaut.com/?from=schoolz");
    expect(hrefFor("/localz/camps/r/abc", "es", localzAfter)).toBe("https://campz.sitenaut.com/es/r/abc?from=localz");
    expect(hrefFor("/localz/campsite", "en", localzAfter)).toBe("/campsite");
    expect(hrefFor("/localz/food", "en", localzAfter)).toBe("/food");
    expect(canonicalUrl("/localz/camps/r/abc", "en", localzAfter)).toBe("https://campz.sitenaut.com/r/abc");
    expect(canonicalUrl("/localz/food", "en", campz)).toBe("https://localz.sitenaut.com/food");
  });

  it("has short addresses of its own, and leaves for the rest", () => {
    expect(hrefFor("/localz/camps", "en", campz)).toBe("/");
    expect(hrefFor("/localz/camps/r/abc", "zh", campz)).toBe("/zh/r/abc");
    expect(hrefFor("/login?next=%2Flocalz%2Fcamps", "en", campz)).toBe("/login?next=%2Flocalz%2Fcamps");
    expect(hrefFor("/localz", "en", campz)).toBe("https://localz.sitenaut.com/?from=campz");
    expect(hrefFor("/", "en", campz)).toBe("https://schoolz.sitenaut.com/?from=campz");
    expect(["/", "/r/abc", "/login", "/nothing"].map((a) => pathAt(a, campz))).toEqual(["/localz/camps", "/localz/camps/r/abc", "/login", "/localz/camps/nothing"]);
    for (const address of ["/", "/r/abc", "/login"]) expect(movedTo(address, campz)).toBeNull();
  });

  it("gets the camps' old addresses", () => {
    expect(movedTo("/camps?x=1", localzAfter)).toBe("https://campz.sitenaut.com/?x=1&from=localz");
    expect(movedTo("/localz/camps", schoolzAfter)).toBe("https://campz.sitenaut.com/?from=schoolz");
  });

  it("owns a camp's page and no other listing's", () => {
    expect(listingPath({ id: "abc", is_camp: true }, localzAfter)).toBe("/localz/camps/r/abc");
    expect(listingPath({ id: "abc", is_camp: true }, campz)).toBe("/localz/camps/r/abc");
    expect(listingPath({ id: "abc", is_camp: false }, campz)).toBe("/localz/r/abc");
    expect(listingPath({ id: "abc" }, localzAfter)).toBe("/localz/r/abc");
  });
});

describe("a cookie all of our sites can read", () => {
  it("is set on their shared parent, and nowhere wider or on localhost", () => {
    for (const site of ["schoolz", "localz", "campz"]) expect(sharedCookieDomain(`${site}.sitenaut.com`)).toBe("sitenaut.com");
    for (const host of ["localhost", "campz.localhost", "schoolz-web.internal", "schoolz.fly.dev.example.com", "schoolz.com"]) expect(sharedCookieDomain(host)).toBeNull();
  });
});

describe("addresses", () => {
  it("name the page they show", () => {
    expect(["/", "/food", "/r/abc", "/login", "/signed-in", "/localz/food"].map((a) => pathAt(a, localz))).toEqual([
      "/localz", "/localz/food", "/localz/r/abc", "/login", "/signed-in", "/localz/food",
    ]);
    expect(pathAt("/food", schoolz)).toBe("/food");
  });

  it("move on when the page lives elsewhere now", () => {
    expect(movedTo("/localz/food?a=1", schoolz)).toBe("https://localz.sitenaut.com/food?a=1&from=schoolz");
    expect(movedTo("/localz/food", before)).toBeNull();
    for (const address of ["/", "/food", "/login"]) expect(movedTo(address, localz)).toBeNull();
  });
});

describe("the router's view of the address bar", () => {
  const leave = vi.fn();
  beforeEach(() => {
    leave.mockClear();
    window.history.replaceState(null, "", "/r/abc?x=1");
  });

  it("sees app paths and writes short addresses", () => {
    const history = createSiteHistory(window, localz, leave);
    expect(history.location).toMatchObject({ pathname: "/localz/r/abc", search: "?x=1" });
    history.push({ pathname: "/localz/food", search: "?county=Camden", hash: "" });
    expect(window.location.pathname + window.location.search).toBe("/food?county=Camden");
    expect(history.location).toMatchObject({ pathname: "/localz/food", search: "?county=Camden" });
    // A push names its query in full: none given means none.
    history.replace("/localz");
    expect(window.location.pathname + window.location.search).toBe("/");
    expect(history.createHref("/localz/camps")).toBe("/camps");
    expect(leave).not.toHaveBeenCalled();
  });

  it("loads a page that is on another site", () => {
    const history = createSiteHistory(window, localz, leave);
    history.push("/account");
    expect(leave).toHaveBeenCalledWith("https://schoolz.sitenaut.com/account?from=localz", false);
    expect(window.location.pathname).toBe("/r/abc");
  });

  it("tells a listener app paths when Back is pressed", () => {
    const history = createSiteHistory(window, localz, leave);
    const seen: string[] = [];
    history.listen(({ location }) => seen.push(location.pathname));
    window.history.replaceState(null, "", "/camps");
    window.dispatchEvent(new PopStateEvent("popstate"));
    expect(seen).toEqual(["/localz/camps"]);
  });
});

describe("the move itself", () => {
  const read = (path: string) => readFileSync(resolve(process.cwd(), path), "utf8");

  it("is switched on in all three places or none", () => {
    const fly = read("fly.toml");
    for (const site of SITE_PAGES) {
      const links = /VITE_LIVE_SITES = "([^"]*)"/.exec(fly)![1].split(",").includes(site);
      const server = new RegExp(`${site.toUpperCase()}_ORIGIN = "([^"]*)"`).exec(fly)![1];
      const api = new RegExp(`key="${site}",[\\s\\S]*?live=(True|False)`).exec(read("../backend/sites.py"))![1] === "True";
      expect([links, server !== "", api]).toEqual([api, api, api]);
      if (server) expect(server).toBe(origin[site]);
    }
  });

  it.each([["localz", "Localz"], ["campz", "Campz"]] as const)("gives %s a page with its own name and icons", (site, name) => {
    const page = sitePage(site, read("index.html"));
    expect(page).toContain(`· ${name}</title>`);
    expect(page).toContain(`href="/${site}.webmanifest"`);
    expect(page).not.toMatch(/schoolz|favicon|site\.webmanifest/);
  });
});
