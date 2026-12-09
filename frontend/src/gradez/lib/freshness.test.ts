import { describe, expect, it } from "vitest";
import type { SyncStatus } from "../types";
import { freshness } from "./freshness";

const NOW = Date.parse("2026-12-09T20:00:00Z");
const hoursAgo = (h: number) => new Date(NOW - h * 3600_000).toISOString();
const status = (over: Partial<SyncStatus>): SyncStatus => ({
  classroom_seen_at: hoursAgo(1),
  genesis_seen_at: hoursAgo(1),
  walk_status: "ok",
  walk_finished_at: hoursAgo(1),
  needs_login: false,
  ...over,
});

describe("freshness", () => {
  it("says nothing about grades while Genesis keeps up with Classroom", () => {
    expect(freshness(status({}), NOW)).toEqual({ kind: "fresh", ago: "1 h ago", needsLogin: false, gradesAgo: null });
  });

  it("allows Genesis a missed day before saying anything", () => {
    expect(freshness(status({ genesis_seen_at: hoursAgo(40) }), NOW)).toMatchObject({ kind: "fresh", gradesAgo: null });
  });

  it("flags grades once Genesis is days behind a current Classroom", () => {
    expect(freshness(status({ genesis_seen_at: hoursAgo(5 * 24) }), NOW)).toEqual({
      kind: "fresh",
      ago: "1 h ago",
      needsLogin: false,
      gradesAgo: "5 days ago",
    });
  });

  it("doesn't flag a child whose school has no Genesis", () => {
    expect(freshness(status({ genesis_seen_at: null }), NOW)).toMatchObject({ kind: "fresh", gradesAgo: null });
  });

  it("leaves it to the stale warning when nothing has arrived for days", () => {
    const both = status({ classroom_seen_at: hoursAgo(5 * 24), genesis_seen_at: hoursAgo(5 * 24 + 2) });
    expect(freshness(both, NOW)).toMatchObject({ kind: "stale", gradesAgo: null });
  });
});
