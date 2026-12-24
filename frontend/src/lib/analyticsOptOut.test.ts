// @vitest-environment jsdom
// @vitest-environment-options { "url": "https://campz.sitenaut.com/" }
import { beforeEach, expect, it } from "vitest";
import { initAnalytics, isAnalyticsOptedOut, setAnalyticsOptOut } from "./analytics";

const KEY = "schoolz_ga_optout";

beforeEach(() => {
  setAnalyticsOptOut(false);
  localStorage.clear();
});

it("keeps the choice in a cookie our sites share, and nowhere else", () => {
  setAnalyticsOptOut(true);
  expect(document.cookie).toBe("ga_optout=1");
  expect(localStorage.getItem(KEY)).toBeNull();
  expect(isAnalyticsOptedOut()).toBe(true);
  setAnalyticsOptOut(false);
  expect(document.cookie).toBe("");
  expect(isAnalyticsOptedOut()).toBe(false);
});

it("moves a choice made before the cookie, so undoing it holds", () => {
  localStorage.setItem(KEY, "1");
  expect(isAnalyticsOptedOut()).toBe(true);
  initAnalytics();
  expect(document.cookie).toBe("ga_optout=1");
  expect(localStorage.getItem(KEY)).toBeNull();
  setAnalyticsOptOut(false);
  expect(isAnalyticsOptedOut()).toBe(false);
});
