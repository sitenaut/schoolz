import { describe, expect, it } from "vitest";
import { enrolledGradYears } from "./classYears";

describe("enrolledGradYears", () => {
  it("lists the four enrolled classes, seniors first", () => {
    expect(enrolledGradYears(new Date(2026, 8, 23))).toEqual([2027, 2028, 2029, 2030]);
    expect(enrolledGradYears(new Date(2027, 1, 1))).toEqual([2027, 2028, 2029, 2030]);
  });

  it("moves on when the school year does, on July 1", () => {
    expect(enrolledGradYears(new Date(2027, 5, 30))[0]).toBe(2027);
    expect(enrolledGradYears(new Date(2027, 6, 1))[0]).toBe(2028);
  });
});
