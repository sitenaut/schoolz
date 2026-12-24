import { describe, expect, it } from "vitest";
import { analyticsPath, analyticsTitle, isUnmeasured, outsideReferrer, pageParams, schoolViews, shouldTrack } from "./analytics";

describe("analyticsPath", () => {
  it("keeps a public school's real path so landing pages are reportable", () => {
    expect(analyticsPath("/schools/bret-harte-elementary", "")).toBe("/schools/bret-harte-elementary");
  });

  it("keeps utm_* for campaign attribution and drops everything else", () => {
    expect(analyticsPath("/calendar", "?utm_source=Facebook&utm_campaign=fall&fbclid=abc&school=x&q=iep")).toBe(
      "/calendar?utm_source=Facebook&utm_campaign=fall"
    );
  });

  it("collapses invite tokens to their template", () => {
    expect(analyticsPath("/invites/s3cr3t-token", "?next=/x")).toBe("/invites/:token");
    expect(analyticsPath("/student-invites/abc", "")).toBe("/student-invites/:token");
  });

  it("reports personal and admin routes as their section only", () => {
    expect(analyticsPath("/account/security", "?code=1")).toBe("/account");
    expect(analyticsPath("/admin/scans", "")).toBe("/admin");
    expect(analyticsPath("/kids/123/work", "")).toBe("/kids");
    expect(analyticsPath("/gradez", "?student=abc&tab=grades")).toBe("/gradez");
    expect(analyticsPath("/children", "")).toBe("/children");
  });
});

describe("shouldTrack", () => {
  const base = { id: "G-TEST", webdriver: false, hostname: "schoolz.sitenaut.com", siteHostname: "schoolz.sitenaut.com" };

  it("tracks a real browser on the production host", () => {
    expect(shouldTrack(base)).toBe(true);
  });

  it("is off with no measurement id (local, vitest)", () => {
    expect(shouldTrack({ ...base, id: "" })).toBe(false);
  });

  it("skips automation, including the prerender/Playwright pass", () => {
    expect(shouldTrack({ ...base, webdriver: true })).toBe(false);
  });

  it("skips any other host: localhost, previews, the internal prerender address", () => {
    expect(shouldTrack({ ...base, hostname: "localhost" })).toBe(false);
    expect(shouldTrack({ ...base, hostname: "schoolz-web.internal" })).toBe(false);
  });
});

describe("schoolViews", () => {
  const harte = { id: "11111111-aaaa", slug: "bret-harte-elementary" };
  const beck = { id: "22222222-bbbb", slug: "beck-middle" };
  const all = [harte, beck];

  it("credits every school card shown on Today", () => {
    expect(schoolViews("/", all, [harte, beck])).toEqual({ path: "/", surface: "today", slugs: ["bret-harte-elementary", "beck-middle"] });
  });

  it("reports a school opened by id under its slug, so it isn't split in two", () => {
    expect(schoolViews("/schools/11111111-aaaa", all, [])).toEqual({
      path: "/schools/bret-harte-elementary",
      surface: "school_page",
      slugs: ["bret-harte-elementary"],
    });
  });

  it("credits the school for one of its class pages", () => {
    expect(schoolViews("/schools/beck-middle/class-of-2028", all, [])).toEqual({
      path: "/schools/beck-middle/class-of-2028",
      surface: "class_page",
      slugs: ["beck-middle"],
    });
  });

  it("credits no school on pages that aren't per-school", () => {
    expect(schoolViews("/calendar", all, [harte]).slugs).toEqual([]);
    expect(schoolViews("/schools", all, [harte]).slugs).toEqual([]);
  });
});

describe("analyticsTitle", () => {
  it("never passes a Localz title to Google, whatever page it lingers on", () => {
    expect(analyticsTitle("Safe Harbor Shelter · Hope Org · Localz")).toBe("schoolz");
    expect(analyticsTitle("Ayuda alimentaria en Nueva Jersey · Localz")).toBe("schoolz");
    expect(analyticsTitle("Calendar · schoolz")).toBe("Calendar · schoolz");
  });
});

describe("pageParams", () => {
  it("reports the cleaned path and a title that is never a Localz listing's", () => {
    const page = pageParams("https://schoolz.sitenaut.com", analyticsPath("/login", "?next=/invites/abc123&fbclid=x"), "Food Pantry · Some Org · Localz");
    expect(page.page_location).toBe("https://schoolz.sitenaut.com/login");
    expect(page.page_location).not.toContain("abc123");
    expect(page.page_title).toBe("schoolz");
  });
});

describe("Campz's own measurements", () => {
  it("cover the camp pages there, and never on Localz", () => {
    for (const path of ["/localz/camps", "/localz/camps/r/abc"]) {
      expect(isUnmeasured(path, true)).toBe(false);
      expect(isUnmeasured(path, false)).toBe(true);
    }
    expect(isUnmeasured("/localz/food", false)).toBe(true);
  });

  it("never say which camp someone opened", () => {
    expect(analyticsPath("/localz/camps/r/abc-123", "?utm_source=flyer&x=1", true)).toBe("/r/:camp?utm_source=flyer");
    expect(analyticsPath("/localz/camps", "", true)).toBe("/");
    expect(analyticsPath("/signed-in", "", true)).toBe("/signed-in");
    expect(analyticsTitle("Lakeside Day Camp · Lake Y · Campz", true)).toBe("Campz");
    expect(outsideReferrer("https://campz.sitenaut.com/r/abc-123")).toBe("https://campz.sitenaut.com");
    expect(outsideReferrer("")).toBe("");
  });
});
