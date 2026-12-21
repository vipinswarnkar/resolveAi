import { describe, expect, it } from "vitest";
import { formatBytes, formatDate, formatINR, titleCase } from "./utils";

describe("formatting helpers", () => {
  it("formats rupees in the Indian grouping", () => {
    expect(formatINR("4999")).toContain("4,999");
    expect(formatINR(1234567)).toContain("12,34,567");
    expect(formatINR(null)).toBe("Not provided");
  });
  it("does not shift date-only values by time zone", () => {
    expect(formatDate("2025-01-15")).toMatch(/15 Jan 2025/);
    expect(formatDate(null)).toBe("Not provided");
  });
  it("formats sizes and slugs", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(titleCase("awaiting_approval")).toBe("Awaiting approval");
  });
});
