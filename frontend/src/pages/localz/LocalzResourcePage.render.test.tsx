// @vitest-environment jsdom
// A listing's page counts its own visit (the shell leaves listings to it), in
// the camps' group or the other listings', once the listing has answered.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import type { ResourceDetail } from "../../lib/localz";

const fetchResource = vi.fn();
vi.mock("../../lib/localz", async (original) => ({
  ...(await original<typeof import("../../lib/localz")>()),
  fetchResource: (...args: unknown[]) => fetchResource(...args),
}));
const countVisit = vi.fn();
vi.mock("../../lib/visits", async (original) => ({
  ...(await original<typeof import("../../lib/visits")>()),
  countVisit: (...args: unknown[]) => countVisit(...args),
}));
vi.mock("../../components/SeoHead", () => ({ SeoHead: () => null }));

import { LocalzResourcePage } from "./LocalzResourcePage";

const listing = (over: Partial<ResourceDetail>) =>
  ({
    id: "abc",
    name: "Test Place",
    organization_name: null,
    categories: ["food"],
    service_areas: [],
    required_documents: [],
    languages: [],
    taxonomy_names: [],
    missing_core: [],
    source: "nj211",
    source_url: null,
    ...over,
  }) as unknown as ResourceDetail;

function open() {
  return render(
    <MemoryRouter initialEntries={["/localz/r/abc"]}>
      <Routes>
        <Route path="/localz/r/:resourceId" element={<LocalzResourcePage />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  fetchResource.mockReset();
  countVisit.mockReset();
});
afterEach(cleanup);

describe("a Localz listing's visit", () => {
  it("is counted with the camps once a camp has loaded, and not before", async () => {
    let answer: (r: ResourceDetail) => void = () => undefined;
    fetchResource.mockReturnValue(new Promise<ResourceDetail>((resolve) => (answer = resolve)));
    open();
    expect(countVisit).not.toHaveBeenCalled();
    answer(listing({ name: "Test Day Camp", is_camp: true }));
    expect(await screen.findByText("Test Day Camp")).toBeTruthy();
    expect(countVisit.mock.calls).toEqual([["/localz/r/:camp"]]);
  });

  it("is counted with the other listings for anything else", async () => {
    fetchResource.mockResolvedValue(listing({ is_camp: false }));
    open();
    expect(await screen.findByText("Test Place")).toBeTruthy();
    expect(countVisit.mock.calls).toEqual([["/localz/r/:id"]]);
  });

  it("is counted once, at the listing that covers a merged one", async () => {
    fetchResource.mockImplementation(async () => listing({ id: "kept", name: "Kept Camp", is_camp: true }));
    open();
    expect(await screen.findByText("Kept Camp")).toBeTruthy();
    expect(fetchResource.mock.calls).toEqual([["abc"], ["kept"]]);
    expect(countVisit.mock.calls).toEqual([["/localz/r/:camp"]]);
  });

  it("is still counted when the listing is gone or can't be loaded", async () => {
    fetchResource.mockResolvedValue(null);
    open();
    await waitFor(() => expect(countVisit.mock.calls).toEqual([["/localz/r/:id"]]));
    cleanup();
    countVisit.mockReset();
    fetchResource.mockRejectedValue(new Error("resource failed: 500"));
    open();
    await waitFor(() => expect(countVisit.mock.calls).toEqual([["/localz/r/:id"]]));
  });
});

describe("a merged camp", () => {
  it("quotes the state's record of it", async () => {
    fetchResource.mockResolvedValue(
      listing({
        name: "Clayton Day Camp",
        is_camp: true,
        other_records: [
          { source: "childcarenj", name: "Taylor Bell Fields", description: "Licensed youth camp.", source_url: "https://www.childcarenj.gov/x" },
        ],
      }),
    );
    open();
    expect(await screen.findByText("State license record")).toBeTruthy();
    expect(screen.getByText("Licensed youth camp.")).toBeTruthy();
    expect(screen.getByText("See this provider on ChildCareNJ").getAttribute("href")).toBe("https://www.childcarenj.gov/x");
  });
});
