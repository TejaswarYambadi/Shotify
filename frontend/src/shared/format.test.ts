import { describe, expect, it } from "vitest";
import {
  breakdownLabel,
  checkAliasShape,
  countryName,
  daysLeft,
  displayUrl,
  formatCompact,
  formatDay,
  splitShortUrl,
  sumDaily,
} from "./format";

describe("checkAliasShape mirrors backend ALIAS_RE", () => {
  it.each([
    ["", "empty"],
    ["  ", "empty"],
    ["spring-sale", "ok"],
    ["Spring-Sale", "ok"], // server lowercases
    ["abc", "ok"],
    ["ab", "invalid_format"],
    ["-abc", "invalid_format"],
    ["abc-", "invalid_format"],
    ["has_underscore", "invalid_format"],
    ["a".repeat(50), "ok"],
    ["a".repeat(51), "invalid_format"],
    ["api", "reserved"],
    ["APP", "reserved"],
  ])("%s -> %s", (input, expected) => {
    expect(checkAliasShape(input)).toBe(expected);
  });
});

describe("splitShortUrl", () => {
  it("splits host and code", () => {
    expect(splitShortUrl("http://localhost:18080/j5mauv9", "j5mauv9")).toEqual({
      prefix: "localhost:18080/",
      code: "j5mauv9",
    });
  });
});

describe("sumDaily", () => {
  it("adds series per day and sorts by day", () => {
    const a = [
      { day: "2026-11-02", clicks: 1 },
      { day: "2026-11-01", clicks: 2 },
    ];
    const b = [{ day: "2026-11-01", clicks: 5 }];
    expect(sumDaily([a, b])).toEqual([
      { day: "2026-11-01", clicks: 7 },
      { day: "2026-11-02", clicks: 1 },
    ]);
  });
});

describe("labels", () => {
  it("names countries and unknowns", () => {
    expect(countryName("DE")).toBe("Germany");
    expect(countryName(null)).toBe("Unknown");
    expect(breakdownLabel("referrers", null)).toBe("Direct / none");
    expect(breakdownLabel("devices", "mobile")).toBe("Mobile");
    expect(breakdownLabel("referrers", "news.example.com")).toBe("news.example.com");
  });

  it("formats UTC days without timezone drift", () => {
    expect(formatDay("2026-11-01")).toBe("1 Nov");
  });

  it("compacts large numbers only", () => {
    expect(formatCompact(9999)).toBe("9,999");
    expect(formatCompact(12_345)).toBe("12.3K");
  });

  it("strips scheme and trailing slash", () => {
    expect(displayUrl("https://www.google.com/")).toBe("www.google.com");
  });
});

describe("daysLeft", () => {
  it("counts down a 30-day window and never goes negative", () => {
    const now = Date.parse("2026-11-21T00:00:00Z");
    expect(daysLeft("2026-11-20T00:00:00Z", 30, now)).toBe(29);
    expect(daysLeft("2026-09-01T00:00:00Z", 30, now)).toBe(0);
  });
});
