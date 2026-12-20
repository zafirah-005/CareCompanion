import { describe, expect, it } from "vitest";

import { trendArrow, trendClassName, trendDirection } from "./progressTrend";

describe("progress trend helpers", () => {
  it("labels null as no data", () => {
    expect(trendDirection(null)).toBeNull();
    expect(trendClassName(null)).toBe("");
    expect(trendArrow(null)).toBe("—");
  });

  it("labels a swing of 1 point or less as stable", () => {
    expect(trendDirection(1)).toBe("stable");
    expect(trendDirection(-1)).toBe("stable");
    expect(trendDirection(0)).toBe("stable");
  });

  it("labels a positive delta beyond the epsilon as improving", () => {
    expect(trendDirection(27.5)).toBe("improving");
    expect(trendClassName(27.5)).toBe("trend-improving");
    expect(trendArrow(27.5)).toBe("▲");
  });

  it("labels a negative delta beyond the epsilon as declining", () => {
    expect(trendDirection(-27.5)).toBe("declining");
    expect(trendClassName(-27.5)).toBe("trend-declining");
    expect(trendArrow(-27.5)).toBe("▼");
  });

  it("gives stable its own arrow and class", () => {
    expect(trendClassName(0)).toBe("trend-stable");
    expect(trendArrow(0)).toBe("→");
  });
});
