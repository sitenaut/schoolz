// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const toast = vi.fn();
vi.mock("./ui/Toast", () => ({ useToast: () => toast }));
const apiFetch = vi.hoisted(() => vi.fn());
vi.mock("../api", () => ({ apiFetch }));

import { SiteSessionsCard } from "./SiteSessionsCard";

const at = "2026-12-20T15:00:00Z";
const phone = { id: "1", site: "campz", device: "iPhone", created_at: at, last_used_at: at };
const laptop = { id: "2", site: "localz", device: null, created_at: at, last_used_at: at };
const list = (rows: unknown[]) => ({ ok: true, json: async () => rows });

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("SiteSessionsCard", () => {
  it("shows nothing when there is nothing to list", async () => {
    apiFetch.mockResolvedValue(list([]));
    const { container } = render(<SiteSessionsCard />);
    await waitFor(() => expect(apiFetch).toHaveBeenCalled());
    expect(container.textContent).toBe("");
  });

  it("signs one out and leaves the other", async () => {
    apiFetch.mockResolvedValueOnce(list([phone, laptop])).mockResolvedValueOnce({ ok: true });
    render(<SiteSessionsCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Sign out of Campz on iPhone" }));
    await waitFor(() => expect(screen.queryByText("Campz on iPhone")).toBeNull());
    expect(apiFetch).toHaveBeenLastCalledWith("/site-sessions/1", { method: "DELETE" });
    expect(screen.getByText("Localz")).toBeTruthy();
  });

  it("keeps the list and says so when signing out fails", async () => {
    apiFetch.mockResolvedValueOnce(list([phone, laptop])).mockRejectedValueOnce(new Error("offline"));
    render(<SiteSessionsCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Sign out of all of these" }));
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.objectContaining({ tone: "bad" })));
    expect(screen.getByText("Campz on iPhone")).toBeTruthy();
  });

  it("says when the list can't be loaded, rather than looking empty", async () => {
    apiFetch.mockResolvedValue({ ok: false, status: 500 });
    render(<SiteSessionsCard />);
    expect(await screen.findByText(/Couldn't load where else/)).toBeTruthy();
  });
});
