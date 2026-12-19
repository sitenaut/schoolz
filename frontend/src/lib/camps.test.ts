import { describe, expect, it } from "vitest";
import { type CampItem, NO_FILTER, currentSeason, gradesLabel, hasSubject, matchesFilter, orderCamps, seasonLabel, takesAge } from "./camps";

const camp = (over: Partial<CampItem> = {}): CampItem => ({
  id: "c1",
  name: "Stage Kids",
  organization_name: "Ritz Theatre Company",
  city: "Haddon Township",
  latitude: null,
  longitude: null,
  source: "camps",
  has_details: true,
  subjects: ["theatre"],
  age_min: null,
  age_max: null,
  grade_min: null,
  grade_max: null,
  summary: null,
  ages_text: null,
  dates_text: null,
  hours_text: null,
  price_text: null,
  price_notes: null,
  free: false,
  financial_aid: null,
  season_year: 2026,
  starts_on: null,
  ends_on: null,
  registration_url: null,
  registration_opens_on: null,
  registration_opens_text: null,
  next_season_note: null,
  confirmed: true,
  ...over,
});

const DEC_2026 = new Date(2026, 11, 18);

describe("seasons", () => {
  it("looks ahead to next summer from September", () => {
    expect(currentSeason(new Date(2026, 7, 31))).toBe(2026);
    expect(currentSeason(new Date(2026, 8, 1))).toBe(2027);
    expect(currentSeason(DEC_2026)).toBe(2027);
  });
  it("labels last summer's details as not posted yet, and old ones as possibly out of date", () => {
    expect(seasonLabel(2027, DEC_2026)).toEqual({ text: "Summer {{year}}", vars: { year: 2027 }, stale: false });
    expect(seasonLabel(2026, DEC_2026)).toEqual({ text: "Summer {{year}} details - {{next}} not posted yet", vars: { year: 2026, next: 2027 }, stale: true });
    expect(seasonLabel(2024, DEC_2026).text).toBe("Summer {{year}} details - may be out of date");
    expect(seasonLabel(null, DEC_2026).text).toBe("Season not stated");
  });
});

describe("filters", () => {
  it("treats Arts as any of the arts", () => {
    expect(hasSubject(["dance"], "arts")).toBe(true);
    expect(hasSubject(["sports"], "arts")).toBe(false);
    expect(hasSubject(["sports"], "")).toBe(true);
  });
  it("matches a child's age on stated ages first, then grades, and keeps camps that state neither", () => {
    expect(takesAge({ age_min: 6, age_max: 12, grade_min: null, grade_max: null }, 12)).toBe(true);
    expect(takesAge({ age_min: 6, age_max: 12, grade_min: null, grade_max: null }, 13)).toBe(false);
    expect(takesAge({ age_min: 5, age_max: null, grade_min: null, grade_max: null }, 17)).toBe(true);
    // K-5 reads as ages 5 to 11
    expect(takesAge({ age_min: null, age_max: null, grade_min: 0, grade_max: 5 }, 5)).toBe(true);
    expect(takesAge({ age_min: null, age_max: null, grade_min: 0, grade_max: 5 }, 11)).toBe(true);
    expect(takesAge({ age_min: null, age_max: null, grade_min: 0, grade_max: 5 }, 12)).toBe(false);
    expect(takesAge({ age_min: null, age_max: null, grade_min: null, grade_max: null }, 4)).toBe(true);
  });
  it("filters on free, next summer posted and words in any field", () => {
    expect(matchesFilter(camp(), { ...NO_FILTER, freeOnly: true }, DEC_2026)).toBe(false);
    expect(matchesFilter(camp({ free: true }), { ...NO_FILTER, freeOnly: true }, DEC_2026)).toBe(true);
    expect(matchesFilter(camp(), { ...NO_FILTER, postedOnly: true }, DEC_2026)).toBe(false);
    expect(matchesFilter(camp({ season_year: 2027 }), { ...NO_FILTER, postedOnly: true }, DEC_2026)).toBe(true);
    expect(matchesFilter(camp(), { ...NO_FILTER, query: "ritz haddon" }, DEC_2026)).toBe(true);
    expect(matchesFilter(camp(), { ...NO_FILTER, query: "theatre" }, DEC_2026)).toBe(true);
    expect(matchesFilter(camp(), { ...NO_FILTER, query: "soccer" }, DEC_2026)).toBe(false);
    expect(matchesFilter(camp({ summary: "Week-long musical camps ending in a show." }), { ...NO_FILTER, query: "musical" }, DEC_2026)).toBe(true);
  });
});

describe("orderCamps", () => {
  const near = { lat: 39.93, lon: -75.03, miles: 10 };
  it("puts the closest first, drops the ones out of range and keeps unplaced camps last", () => {
    const far = camp({ id: "far", name: "Far", latitude: 40.5, longitude: -74.5 });
    const close = camp({ id: "close", name: "Close", latitude: 39.931, longitude: -75.031 });
    const mid = camp({ id: "mid", name: "Mid", latitude: 39.98, longitude: -75.0 });
    const nowhere = camp({ id: "nowhere", name: "Nowhere" });
    const out = orderCamps([far, nowhere, mid, close], near);
    expect(out.map((c) => c.id)).toEqual(["close", "mid", "nowhere"]);
    expect(out[0].distance_miles).toBeLessThan(1);
    expect(out[2].distance_miles).toBeUndefined();
  });
  it("without a point lists camps with details first, then by town", () => {
    const a = camp({ id: "a", city: "Voorhees" });
    const b = camp({ id: "b", city: "Berlin", has_details: false });
    const c = camp({ id: "c", city: "Audubon" });
    expect(orderCamps([a, b, c], null).map((x) => x.id)).toEqual(["c", "a", "b"]);
  });
});

describe("gradesLabel", () => {
  it("says Pre-K and K", () => {
    expect(gradesLabel(-1, 5)).toEqual({ text: "Grades {{from}}–{{to}}", vars: { from: "Pre-K", to: "5" } });
    expect(gradesLabel(0, null)).toEqual({ text: "Grades {{from}} and up", vars: { from: "K" } });
    expect(gradesLabel(null, null)).toBeNull();
  });
});
