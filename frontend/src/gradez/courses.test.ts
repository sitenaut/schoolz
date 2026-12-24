import { describe, expect, it } from "vitest";
import { shortCourseName } from "./courses";

describe("shortCourseName", () => {
  it.each([
    ["F Block: Chemistry 1A 2026-27 331-10", "Chemistry 1A"],
    ["F: CHEM-1A 331-10", "CHEM-1A"],
    ["ENG 2A Block B (26-27) 121-1", "ENG 2A"],
    ["GEOM A Per A 2026-27 210-1", "GEOM A"],
    ["PD S1 PHILOSOPHY: PURPOSE 2026-27 570-1", "PHILOSOPHY: PURPOSE"],
  ])("shortens %s", (name, short) => expect(shortCourseName(name)).toBe(short));
});
