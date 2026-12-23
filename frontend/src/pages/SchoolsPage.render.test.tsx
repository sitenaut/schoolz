// @vitest-environment jsdom
import { afterEach, expect, it, vi } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import type { School } from "../types";
import { enrolledGradYears } from "../lib/classYears";

const apiFetch = vi.fn();
vi.mock("../api", () => ({ apiFetch: (...args: unknown[]) => apiFetch(...args) }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ user: null }) }));
vi.mock("../components/SeoHead", () => ({ SeoHead: () => null }));

const school = (slug: string, school_type: string) => ({ id: `id-${slug}`, slug, name: slug, short_name: slug, school_type }) as unknown as School;
const all = [...Array.from({ length: 110 }, (_, i) => school(`high-${i}`, "high")), school("oak", "elementary")];
vi.mock("../lib/mySchools", () => ({
  useMySchools: () => ({ allSchools: all, activeSchools: [], loading: false, myTowns: [] }),
}));

import { SchoolsPage } from "./SchoolsPage";

afterEach(cleanup);

// It once asked the API for each high school's classes, all at once: 110
// requests against four database connections (2026-12-23).
it("links every high school's classes without asking the API for them", () => {
  render(<SchoolsPage />, { wrapper: MemoryRouter });
  const [seniors] = enrolledGradYears();
  const links = screen.getAllByRole("link", { name: String(seniors) });
  expect(links).toHaveLength(110);
  expect(links[0].getAttribute("href")).toBe(`/schools/high-0/class-of-${seniors}`);
  expect(document.querySelectorAll('a[href*="/oak/class-of-"]')).toHaveLength(0);
  expect(apiFetch).not.toHaveBeenCalled();
});
