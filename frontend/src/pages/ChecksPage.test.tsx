// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

// One object, as AuthContext keeps it.
const auth = { user: { id: "helper", is_admin: false, permissions: ["checks.view", "checks.manage"] }, loading: false };
vi.mock("../context/AuthContext", () => ({ useAuth: () => auth }));

type Reply = { status?: number; body: unknown };
const calls: { path: string; method: string; body: unknown }[] = [];
let replies: Record<string, Reply | (() => Promise<Reply>)> = {};
vi.mock("../api", () => ({
  apiFetch: async (path: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    calls.push({ path, method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
    const found = replies[`${method} ${path}`];
    const reply = typeof found === "function" ? await found() : found;
    if (!reply) throw new Error(`no reply for ${method} ${path}`);
    const status = reply.status ?? 200;
    return { ok: status < 400, status, json: async () => reply.body };
  },
}));

import { ChecksPage, menuDay, type Check } from "./ChecksPage";

const check = (extra: Partial<Check> = {}): Check => ({
  id: "c1",
  kind: "fd_menu",
  kind_label: "FD MealPlanner menu",
  question: "Which menu on FD MealPlanner is this school's?",
  status: "open",
  note: "Not linked from the school's own site.",
  issue_url: "https://example.com/discuss/1",
  school: {
    id: "s1",
    slug: "maple-elementary",
    name: "Maple Elementary School",
    website_url: "https://maple.example.org",
    district_name: "Riverton School District",
    district_website_url: "https://riverton.example.org",
  },
  answer: null,
  answer_note: null,
  evidence: null,
  answered_by: null,
  answered_at: null,
  applied_at: null,
  reverted_at: null,
  created_at: "2026-12-01T15:00:00Z",
  ...extra,
});

const menu = (extra: object = {}) => ({
  ok: true,
  problem: null,
  location: "9/91/426",
  account_name: "Riverton Schools",
  menu_name: "Elementary Lunch",
  grades: "K-5",
  calendar_url: "https://menus.example.com/calendar/426",
  days: [
    { date: "2026-12-07", items: "Cheese pizza, garden salad" },
    { date: "2026-12-08", items: "Chicken tenders" },
  ],
  names_agree: true,
  ...extra,
});

const ADDRESS = "https://menus.example.com/#menu?tenantId=9&accountId=91&locationId=426";
const SAVE = "Yes, this is Maple Elementary School's menu - save";

function show(list: Check[]) {
  replies["GET /admin/checks"] = { body: list };
  render(<ChecksPage />);
}

async function openCheck(name = "Open Maple Elementary School") {
  fireEvent.click(await screen.findByRole("button", { name }));
}

const typeAddress = (value: string) => fireEvent.change(screen.getByLabelText(/Address of the school's menu page/), { target: { value } });

afterEach(() => {
  cleanup();
  calls.length = 0;
  replies = {};
  auth.user = { id: "helper", is_admin: false, permissions: ["checks.view", "checks.manage"] };
});

describe("ChecksPage", () => {
  it("lists a to-do check with its school, district, question and note", async () => {
    show([check(), check({ id: "c2", status: "applied", note: null, issue_url: null, school: { ...check().school!, name: "Oak Middle School" } })]);
    expect(await screen.findByText("Maple Elementary School")).toBeTruthy();
    expect(screen.getAllByText("Riverton School District").length).toBe(2);
    expect(screen.getAllByText("Which menu on FD MealPlanner is this school's?").length).toBe(2);
    expect(screen.getByText("To do")).toBeTruthy();
    expect(screen.getByText("Saved")).toBeTruthy();
    expect(screen.getByText("Not linked from the school's own site.")).toBeTruthy();
    const discussion = screen.getByRole("link", { name: "Discussion" });
    expect(discussion.getAttribute("href")).toBe("https://example.com/discuss/1");
    expect(discussion.getAttribute("rel")).toBe("noopener noreferrer");
  });

  it("opens a to-do check with links to the school's and the district's sites", async () => {
    show([check()]);
    await openCheck();
    const school = screen.getByRole("link", { name: "Maple Elementary School's website" });
    expect(school.getAttribute("href")).toBe("https://maple.example.org");
    expect(school.getAttribute("target")).toBe("_blank");
    expect(school.getAttribute("rel")).toBe("noopener noreferrer");
    expect(screen.getByRole("link", { name: "Riverton School District's website" }).getAttribute("href")).toBe("https://riverton.example.org");
    expect(screen.getByText(/Find this school's lunch menu on fdmealplanner.com/)).toBeTruthy();
    // Nothing to save until something has been tested.
    expect(screen.queryByRole("button", { name: SAVE })).toBeNull();
    expect((screen.getByRole("button", { name: "Test" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("shows the menu a test returns, then saves that same answer", async () => {
    show([check()]);
    await openCheck();
    replies["POST /admin/checks/c1/test"] = { body: menu() };
    typeAddress(`  ${ADDRESS} `);
    fireEvent.change(screen.getByLabelText(/Note \(optional\)/), { target: { value: "Shares a menu with Oak." } });
    fireEvent.click(screen.getByRole("button", { name: "Test" }));

    expect(await screen.findByText("Riverton Schools")).toBeTruthy();
    expect(screen.getByText(/Elementary Lunch, grades K-5/)).toBeTruthy();
    expect(screen.getByText("Monday, December 7")).toBeTruthy();
    expect(screen.getByText("Cheese pizza, garden salad")).toBeTruthy();
    expect(screen.getByText("Tuesday, December 8")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open this menu on the site" }).getAttribute("href")).toBe("https://menus.example.com/calendar/426");
    expect(screen.queryByText(/doesn't look like/)).toBeNull();
    expect(calls.at(-1)).toEqual({ path: "/admin/checks/c1/test", method: "POST", body: { answer: ADDRESS } });

    const saved = check({ status: "applied", answered_by: "helper", answered_at: "2026-12-06T15:00:00Z", applied_at: "2026-12-06T15:00:00Z", evidence: menu() });
    replies["POST /admin/checks/c1/answer"] = { body: saved };
    replies["GET /admin/checks"] = { body: [saved] };
    fireEvent.click(screen.getByRole("button", { name: SAVE }));

    expect(await screen.findByText("Saved. Maple Elementary School's page will show its lunch menu within a few minutes.")).toBeTruthy();
    expect(calls.find((c) => c.path.endsWith("/answer"))?.body).toEqual({ answer: ADDRESS, note: "Shares a menu with Oak." });
    // The list is read again, and the check now says what was answered.
    await waitFor(() => expect(calls.filter((c) => c.path === "/admin/checks").length).toBe(2));
    expect(await screen.findByText(/Answered by helper/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Test" })).toBeNull();
  });

  it("drops the test result, and Save with it, as soon as the address is edited", async () => {
    show([check()]);
    await openCheck();
    replies["POST /admin/checks/c1/test"] = { body: menu() };
    typeAddress(ADDRESS);
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    expect(await screen.findByRole("button", { name: SAVE })).toBeTruthy();

    typeAddress(`${ADDRESS}7`);
    expect(screen.queryByRole("button", { name: SAVE })).toBeNull();
    expect(screen.queryByText("Riverton Schools")).toBeNull();
    expect(calls.some((c) => c.path.endsWith("/answer"))).toBe(false);
  });

  it("ignores a test result that comes back after the address was edited", async () => {
    show([check()]);
    await openCheck();
    let finish: (r: Reply) => void = () => undefined;
    const slow = new Promise<Reply>((resolve) => (finish = resolve));
    typeAddress(ADDRESS);
    replies["POST /admin/checks/c1/test"] = () => slow;
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    typeAddress("9/91/427");
    finish({ body: menu() });
    await waitFor(() => expect((screen.getByRole("button", { name: "Test" }) as HTMLButtonElement).disabled).toBe(false));
    expect(screen.queryByRole("button", { name: SAVE })).toBeNull();
  });

  it("shows the problem from a failed test and offers no Save", async () => {
    show([check()]);
    await openCheck();
    replies["POST /admin/checks/c1/test"] = { body: { ok: false, problem: "The menu site has no lunch menu for those numbers." } };
    typeAddress("9/91/999");
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    expect(await screen.findByText("The menu site has no lunch menu for those numbers.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: SAVE })).toBeNull();
  });

  it("warns when the site's name doesn't match, and says an admin will check it", async () => {
    show([check()]);
    await openCheck();
    replies["POST /admin/checks/c1/test"] = { body: menu({ account_name: "Lakeside Academy", names_agree: false }) };
    typeAddress(ADDRESS);
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    expect(
      await screen.findByText(
        "That name doesn't look like Maple Elementary School or Riverton School District. If you're sure it's right, save it and an admin will check it before it goes live.",
      ),
    ).toBeTruthy();

    const waiting = check({ status: "waiting", answered_by: "helper", answered_at: "2026-12-06T15:00:00Z", evidence: menu({ account_name: "Lakeside Academy", names_agree: false }) });
    replies["POST /admin/checks/c1/answer"] = { body: waiting };
    replies["GET /admin/checks"] = { body: [waiting] };
    fireEvent.click(screen.getByRole("button", { name: SAVE }));
    expect(await screen.findByText("Sent to an admin to check.")).toBeTruthy();
    expect(await screen.findByText("Needs an admin's OK")).toBeTruthy();
  });

  it("shows the server's reason when a save is refused, and wants a new test", async () => {
    show([check()]);
    await openCheck();
    replies["POST /admin/checks/c1/test"] = { body: menu() };
    typeAddress(ADDRESS);
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    replies["POST /admin/checks/c1/answer"] = { status: 422, body: { detail: "The menu site didn't answer. Try again in a minute." } };
    fireEvent.click(await screen.findByRole("button", { name: SAVE }));
    expect(await screen.findByText("The menu site didn't answer. Try again in a minute.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: SAVE })).toBeNull();
  });

  it("asks where they looked before sending \"I couldn't find it\"", async () => {
    show([check()]);
    await openCheck();
    fireEvent.click(screen.getByRole("button", { name: "I couldn't find it" }));
    const dialog = await screen.findByRole("dialog");
    const send = within(dialog).getByRole("button", { name: "Send" }) as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    fireEvent.change(within(dialog).getByLabelText("Where you looked"), { target: { value: "The district's food services page and a web search." } });
    expect(send.disabled).toBe(false);

    const gone = check({ status: "cant_find", answered_by: "helper", answer_note: "The district's food services page and a web search." });
    replies["POST /admin/checks/c1/cant-find"] = { body: gone };
    replies["GET /admin/checks"] = { body: [gone] };
    fireEvent.click(send);
    expect(await screen.findByText("Couldn't find it")).toBeTruthy();
    expect(calls.find((c) => c.path.endsWith("/cant-find"))?.body).toEqual({ note: "The district's food services page and a web search." });
    // Still answerable by the next person, but it can't be marked not-found twice.
    expect(await screen.findByLabelText(/Address of the school's menu page/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "I couldn't find it" })).toBeNull();
  });

  it("hides every admin button from someone who can't edit schools", async () => {
    const waiting = check({ status: "waiting", answered_by: "helper", answered_at: "2026-12-06T15:00:00Z", evidence: menu({ names_agree: false }) });
    const applied = check({ id: "c2", status: "applied", answered_by: "helper", evidence: menu(), school: { ...check().school!, name: "Oak Middle School" } });
    show([check({ id: "c0", school: { ...check().school!, name: "Birch Primary School" } }), waiting, applied]);
    for (const name of ["Open Birch Primary School", "Open Maple Elementary School", "Open Oak Middle School"]) {
      await openCheck(name);
      for (const label of ["Approve", "Send back", "Undo", "Close this check", "Reopen"]) {
        expect(screen.queryByRole("button", { name: label })).toBeNull();
      }
    }
    // What was answered is still there to read.
    expect(screen.getByText("Riverton Schools")).toBeTruthy();
  });

  it("gives someone who can edit schools Approve, Send back and Close on a waiting answer", async () => {
    auth.user = { id: "admin", is_admin: false, permissions: ["checks.view", "checks.manage", "schools.manage"] };
    const waiting = check({ status: "waiting", answered_by: "helper", answered_at: "2026-12-06T15:00:00Z", evidence: menu({ names_agree: false }) });
    show([waiting]);
    await openCheck();
    expect(screen.getByRole("button", { name: "Send back" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Close this check" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Undo" })).toBeNull();

    replies["POST /admin/checks/c1/approve"] = { status: 409, body: { detail: "This check is applied" } };
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByText("This check is applied")).toBeTruthy();
    // A refusal means the list is out of date, so it is read again.
    await waitFor(() => expect(calls.filter((c) => c.path === "/admin/checks").length).toBe(2));
  });

  it("confirms before undoing a saved answer", async () => {
    auth.user = { id: "admin", is_admin: false, permissions: ["checks.view", "checks.manage", "schools.manage"] };
    const applied = check({ status: "applied", answered_by: "helper", answered_at: "2026-12-06T15:00:00Z", applied_at: "2026-12-06T15:00:00Z", evidence: menu() });
    show([applied]);
    await openCheck();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Put Maple Elementary School's menu back to what it was before?")).toBeTruthy();
    expect(calls.some((c) => c.path.endsWith("/revert"))).toBe(false);

    const reopened = check({ reverted_at: "2026-12-06T16:00:00Z" });
    replies["POST /admin/checks/c1/revert"] = { body: reopened };
    replies["GET /admin/checks"] = { body: [reopened] };
    fireEvent.click(within(dialog).getByRole("button", { name: "Undo" }));
    expect(await screen.findByText("Undone. Maple Elementary School's menu is back to what it was before.")).toBeTruthy();
    expect(calls.find((c) => c.path.endsWith("/revert"))?.method).toBe("POST");
  });

  it("lets someone who can only look read a check but not answer it", async () => {
    auth.user = { id: "viewer", is_admin: false, permissions: ["checks.view"] };
    show([check()]);
    await openCheck();
    expect(screen.getByText(/can see checks but can't answer them/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Test" })).toBeNull();
  });

  it("says so when the list doesn't load, and tries again", async () => {
    replies["GET /admin/checks"] = { status: 500, body: { detail: "boom" } };
    render(<ChecksPage />);
    expect(await screen.findByText(/This list didn't load/)).toBeTruthy();
    replies["GET /admin/checks"] = { body: [] };
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Nothing is waiting. Thank you!")).toBeTruthy();
    expect(screen.queryByText(/This list didn't load/)).toBeNull();
  });
});

describe("menuDay", () => {
  it("names the day that was written, whatever the browser's timezone", () => {
    expect(menuDay("2026-12-07")).toBe("Monday, December 7");
    expect(menuDay("2027-01-01")).toBe("Friday, January 1");
    expect(menuDay("soon")).toBe("soon");
  });
});
