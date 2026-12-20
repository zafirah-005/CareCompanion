import { describe, expect, it } from "vitest";

import { severityClassName, severityLabel, severityRank } from "./severity";

describe("severity helpers", () => {
  it("ranks critical above high above medium above info", () => {
    expect(severityRank("critical")).toBeGreaterThan(severityRank("high"));
    expect(severityRank("high")).toBeGreaterThan(severityRank("medium"));
    expect(severityRank("medium")).toBeGreaterThan(severityRank("info"));
  });

  it("produces a distinct CSS class per severity", () => {
    expect(severityClassName("critical")).toBe("severity-critical");
    expect(severityClassName("high")).toBe("severity-high");
    expect(severityClassName("medium")).toBe("severity-medium");
    expect(severityClassName("info")).toBe("severity-info");
  });

  it("produces a human-readable label per severity", () => {
    expect(severityLabel("critical")).toBe("Critical");
    expect(severityLabel("high")).toBe("High");
    expect(severityLabel("medium")).toBe("Medium");
    expect(severityLabel("info")).toBe("Info");
  });
});
