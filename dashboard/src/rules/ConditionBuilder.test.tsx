import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { FactCatalogEntry } from "../api/types";
import { ConditionBuilder } from "./ConditionBuilder";

const CATALOG: FactCatalogEntry[] = [
  {
    path: "vitals.spo2.latest_value",
    label: "spo2: latest value",
    value_kind: "number",
    group: "vitals",
    available: true,
  },
  {
    path: "symptoms.breathlessness.capture",
    label: "breathlessness: reported?",
    value_kind: "capture_state",
    group: "symptoms",
    available: true,
  },
];

describe("ConditionBuilder", () => {
  it("emits null until the (default numeric) value is filled in, then a valid ConditionSet", () => {
    const onChange = vi.fn();
    render(<ConditionBuilder catalog={CATALOG} onChange={onChange} />);

    expect(onChange).toHaveBeenLastCalledWith(null);

    fireEvent.change(screen.getByLabelText("Operator"), { target: { value: "lt" } });
    fireEvent.change(screen.getByLabelText("Value"), { target: { value: "92" } });

    expect(onChange).toHaveBeenLastCalledWith({
      join: "all_of",
      rows: [{ fact: "vitals.spo2.latest_value", op: "lt", value: 92, negate: false }],
    });
  });

  it("offers only eq/ne/in for a capture_state fact, and an enum select for the value", () => {
    const onChange = vi.fn();
    render(<ConditionBuilder catalog={CATALOG} onChange={onChange} />);

    fireEvent.change(screen.getByLabelText("Fact"), {
      target: { value: "symptoms.breathlessness.capture" },
    });

    const opSelect = screen.getByLabelText("Operator") as HTMLSelectElement;
    const opValues = Array.from(opSelect.options).map((o) => o.value);
    expect(opValues).toEqual(["eq", "ne", "in"]);

    const valueSelect = screen.getByLabelText("Value") as HTMLSelectElement;
    expect(Array.from(valueSelect.options).map((o) => o.value)).toEqual([
      "value",
      "refused",
      "not_captured",
    ]);

    expect(onChange).toHaveBeenLastCalledWith({
      join: "all_of",
      rows: [
        {
          fact: "symptoms.breathlessness.capture",
          op: "eq",
          value: "value",
          negate: false,
        },
      ],
    });
  });
});
