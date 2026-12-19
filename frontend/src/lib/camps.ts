import { apiFetch } from "../api";
import { type Box, milesBetween } from "./localzWhere";

/** Summer camps in Localz (/localz/camps). Every camp is an ordinary Localz
 * listing; `POST /camps/search` sends every one placed in the visitor's
 * coarse box (plus unplaced ones in their county) with its camp details, and
 * the device filters and sorts them - there are a few hundred at most, and
 * the visitor's own point and what they filter on never leave the phone. */

export const SUBJECTS = [
  { key: "day-camp", label: "Day camp" },
  { key: "theatre", label: "Theatre" },
  { key: "dance", label: "Dance" },
  { key: "music", label: "Music" },
  { key: "visual-arts", label: "Visual arts" },
  { key: "stem", label: "STEM" },
  { key: "sports", label: "Sports" },
  { key: "nature", label: "Nature" },
  { key: "academic", label: "Academic" },
  { key: "faith", label: "Faith" },
  { key: "special-needs", label: "Special needs" },
  { key: "cooking", label: "Cooking" },
  { key: "other", label: "Other" },
] as const;

/** "Arts" in the filter is any of these. */
export const ARTS = ["theatre", "dance", "music", "visual-arts"];

/** The filter chips, in order ("" = all). Cooking and Other are shown on
 * cards but aren't worth a chip of their own. */
export const SUBJECT_FILTERS: { key: string; label: string }[] = [
  { key: "", label: "All" },
  { key: "day-camp", label: "Day camp" },
  { key: "arts", label: "Arts" },
  { key: "theatre", label: "Theatre" },
  { key: "dance", label: "Dance" },
  { key: "music", label: "Music" },
  { key: "visual-arts", label: "Visual arts" },
  { key: "stem", label: "STEM" },
  { key: "sports", label: "Sports" },
  { key: "nature", label: "Nature" },
  { key: "academic", label: "Academic" },
  { key: "faith", label: "Faith" },
  { key: "special-needs", label: "Special needs" },
];

export const subjectLabel = (key: string): string => SUBJECTS.find((s) => s.key === key)?.label ?? key;

/** What a camp says about itself. A listing we know only from ChildCareNJ or
 * NJ 211 (`has_details` false) has none of it. */
export type CampFacts = {
  has_details: boolean;
  subjects: string[];
  age_min: number | null;
  age_max: number | null;
  /** -1 = Pre-K, 0 = K. */
  grade_min: number | null;
  grade_max: number | null;
  /** One plain sentence about the program. */
  summary: string | null;
  ages_text: string | null;
  dates_text: string | null;
  hours_text: string | null;
  price_text: string | null;
  price_notes: string | null;
  free: boolean;
  financial_aid: boolean | null;
  /** The summer these details are from. */
  season_year: number | null;
  starts_on: string | null;
  ends_on: string | null;
  registration_url: string | null;
  registration_opens_on: string | null;
  registration_opens_text: string | null;
  /** What the camp says about next summer ("2027 dates posted in January"). */
  next_season_note: string | null;
  /** False: the details came from a directory or search results, not the camp's own site. */
  confirmed: boolean;
};

export type CampItem = CampFacts & {
  id: string;
  name: string;
  organization_name: string | null;
  city: string | null;
  latitude: number | null;
  longitude: number | null;
  source: string;
};

export type CampDetail = CampFacts & { source_urls: string[]; checked_on: string | null };

export type CampReminder = { resource_service_id: string; name: string; season_year: number | null; created_at: string };

export async function searchCamps(body: { county?: string; box?: Box }): Promise<CampItem[]> {
  const r = await apiFetch("/camps/search", { method: "POST", body: JSON.stringify(body) });
  if (!r.ok) throw new Error(`camps failed: ${r.status}`);
  return (await r.json()).items;
}

export async function fetchCampReminders(): Promise<CampReminder[]> {
  const r = await apiFetch("/camps/reminders");
  if (!r.ok) throw new Error(`reminders failed: ${r.status}`);
  return r.json();
}

/** Turns a reminder on or off. Throws with the status so the page can say
 * "you have 50 reminders already" (409). */
export async function setCampReminder(serviceId: string, on: boolean): Promise<void> {
  const r = await apiFetch(`/camps/reminders/${encodeURIComponent(serviceId)}`, { method: on ? "PUT" : "DELETE" });
  if (!r.ok) throw Object.assign(new Error(`reminder failed: ${r.status}`), { status: r.status });
}

/** The summer ahead: this year until the end of August, then next year. */
export function currentSeason(now: Date = new Date()): number {
  return now.getMonth() >= 8 ? now.getFullYear() + 1 : now.getFullYear();
}

/** How a card labels the season its details are from (the text before
 * t(); `vars` fill its placeholders). */
export function seasonLabel(season: number | null, now: Date = new Date()): { text: string; vars?: Record<string, number>; stale: boolean } {
  const ahead = currentSeason(now);
  if (season === null) return { text: "Season not stated", stale: true };
  if (season >= ahead) return { text: "Summer {{year}}", vars: { year: season }, stale: false };
  if (season < ahead - 2) return { text: "Summer {{year}} details - may be out of date", vars: { year: season }, stale: true };
  return { text: "Summer {{year}} details - {{next}} not posted yet", vars: { year: season, next: ahead }, stale: true };
}

/** A filter's subject matches a camp: "arts" is any of the arts. */
export function hasSubject(subjects: string[], key: string): boolean {
  if (!key) return true;
  if (key === "arts") return subjects.some((s) => ARTS.includes(s));
  return subjects.includes(key);
}

/** Does a camp take a child of `age`? Its stated ages decide; with none,
 * its grades read as ages (grade + 5 to grade + 6: a kindergartner is 5 or
 * 6). A camp that states neither is kept - unknown is not "no". */
export function takesAge(c: Pick<CampFacts, "age_min" | "age_max" | "grade_min" | "grade_max">, age: number): boolean {
  if (c.age_min !== null || c.age_max !== null) {
    return (c.age_min === null || age >= c.age_min) && (c.age_max === null || age <= c.age_max);
  }
  if (c.grade_min !== null || c.grade_max !== null) {
    return (c.grade_min === null || age >= c.grade_min + 5) && (c.grade_max === null || age <= c.grade_max + 6);
  }
  return true;
}

export type CampFilter = { subject: string; age: number | null; freeOnly: boolean; postedOnly: boolean; query: string };

export const NO_FILTER: CampFilter = { subject: "", age: null, freeOnly: false, postedOnly: false, query: "" };

const fold = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

export function matchesFilter(c: CampItem, f: CampFilter, now: Date = new Date()): boolean {
  if (!hasSubject(c.subjects, f.subject)) return false;
  if (f.age !== null && !takesAge(c, f.age)) return false;
  if (f.freeOnly && !c.free) return false;
  if (f.postedOnly && !(c.season_year !== null && c.season_year >= currentSeason(now))) return false;
  const words = fold(f.query).split(/\s+/).filter(Boolean);
  if (words.length) {
    const hay = fold(
      [c.name, c.organization_name, c.city, c.summary, c.ages_text, c.dates_text, c.price_text, ...c.subjects.map(subjectLabel)].filter(Boolean).join(" "),
    );
    if (!words.every((w) => hay.includes(w))) return false;
  }
  return true;
}

export type PlacedCamp = CampItem & { distance_miles?: number };

/** Closest first within `near.miles` of the visitor's point, then camps with
 * no place (we know only their county). Camps farther away are left out:
 * that's what the radius is for. With no point: camps with details first,
 * then by town and name. */
export function orderCamps(items: CampItem[], near: { lat: number; lon: number; miles: number } | null): PlacedCamp[] {
  const byName = (a: CampItem, b: CampItem) =>
    (a.city ?? "~").localeCompare(b.city ?? "~") || a.name.localeCompare(b.name) || a.id.localeCompare(b.id);
  if (!near) {
    return [...items].sort((a, b) => Number(b.has_details) - Number(a.has_details) || byName(a, b));
  }
  const placed: PlacedCamp[] = [];
  const unplaced: PlacedCamp[] = [];
  for (const c of items) {
    if (c.latitude === null || c.longitude === null) {
      unplaced.push(c);
      continue;
    }
    const miles = milesBetween(near.lat, near.lon, c.latitude, c.longitude);
    if (miles <= near.miles) placed.push({ ...c, distance_miles: miles });
  }
  placed.sort((a, b) => (a.distance_miles ?? 0) - (b.distance_miles ?? 0) || byName(a, b));
  return [...placed, ...unplaced.sort(byName)];
}

/** "Jan 15, 2027" in the visitor's language; a date from the API is a
 * plain YYYY-MM-DD, read as that day wherever the phone is. */
export function dayLabel(isoDate: string, locale: string): string {
  const [y, m, d] = isoDate.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(locale, { month: "short", day: "numeric", year: "numeric" });
}

/** Grades as a parent says them: "Pre-K-5", "K-8", "grades 3-6". */
export function gradesLabel(min: number | null, max: number | null): { text: string; vars?: Record<string, string> } | null {
  if (min === null && max === null) return null;
  const g = (n: number) => (n < 0 ? "Pre-K" : n === 0 ? "K" : String(n));
  if (min !== null && max !== null) return { text: "Grades {{from}}–{{to}}", vars: { from: g(min), to: g(max) } };
  if (min !== null) return { text: "Grades {{from}} and up", vars: { from: g(min) } };
  return { text: "Up to grade {{to}}", vars: { to: g(max as number) } };
}
