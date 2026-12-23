// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";

const auth: { user: { id: string; email: string } | null; loading: boolean; logout: () => Promise<void> } = {
  user: null,
  loading: false,
  logout: vi.fn(async () => {}),
};
vi.mock("../context/AuthContext", () => ({ useAuth: () => auth }));
const apiFetch = vi.hoisted(() => vi.fn());
vi.mock("../api", () => ({ apiFetch }));

import { ContinueToSitePage } from "./ContinueToSitePage";

const CHALLENGE = "a".repeat(43);
const LINK = `/continue?site=campz&challenge=${CHALLENGE}&state=st%26te`;
const go = vi.fn();

function Login() {
  return <div data-testid="login">{useLocation().search}</div>;
}

function open(link: string) {
  render(
    <MemoryRouter initialEntries={[link]}>
      <Routes>
        <Route path="/continue" element={<ContinueToSitePage go={go} />} />
        <Route path="/login" element={<Login />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  auth.user = { id: "mom", email: "mom@example.com" };
  apiFetch.mockResolvedValue({ ok: true, json: async () => ({ code: "c0de", callback_url: "https://campz.test/signed-in" }) });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("ContinueToSitePage", () => {
  it("hands over nothing until Continue is pressed, then carries the code in the # part", async () => {
    open(LINK);
    expect(screen.getByText("mom@example.com")).toBeTruthy();
    expect(apiFetch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Continue to Campz" }));
    await waitFor(() => expect(go).toHaveBeenCalledWith("https://campz.test/signed-in#code=c0de&state=st%26te"));
    expect(JSON.parse(apiFetch.mock.calls[0][1].body)).toEqual({ site: "campz", challenge: CHALLENGE });
  });

  it("goes through sign-in and comes back with the whole request", () => {
    auth.user = null;
    open(LINK);
    expect(new URLSearchParams(screen.getByTestId("login").textContent ?? "").get("next")).toBe(LINK);
  });

  it("says so and stays put when the API refuses", async () => {
    apiFetch.mockResolvedValue({ ok: false, status: 404 });
    open(LINK);
    fireEvent.click(screen.getByRole("button", { name: "Continue to Campz" }));
    expect(await screen.findByText(/Couldn't sign you in to Campz/)).toBeTruthy();
    expect(go).not.toHaveBeenCalled();
  });

  it.each([
    ["an unknown site", `/continue?site=evil&challenge=${CHALLENGE}&state=s`],
    ["a name every object has", `/continue?site=constructor&challenge=${CHALLENGE}&state=s`],
    ["no challenge", "/continue?site=campz&state=s"],
    ["no state", `/continue?site=campz&challenge=${CHALLENGE}`],
  ])("offers nothing to press for %s", (_what, link) => {
    open(link);
    expect(screen.getByText(/isn't complete/)).toBeTruthy();
    expect(screen.queryByRole("button")).toBeNull();
  });
});
