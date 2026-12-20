import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AppProviders } from "../providers";
import type { ConditionSet } from "../api/types";
import { RulePreviewPanel } from "./RulePreviewPanel";

const CONDITIONS: ConditionSet = {
  join: "all_of",
  rows: [{ fact: "vitals.spo2.latest_value", op: "lt", value: 92, negate: false }],
};

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

describe("RulePreviewPanel", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse({
          candidate_count: 5,
          matches: [{ patient_id: "p1", patient_name: "Asha Patil", fact_snapshot: {} }],
        }),
      ),
    );
  });

  it("shows candidate count and matched patient names after previewing", async () => {
    render(
      <AppProviders>
        <RulePreviewPanel scopeKind="global" scopeRef="" conditions={CONDITIONS} />
      </AppProviders>,
    );

    fireEvent.click(screen.getByRole("button", { name: /preview matching patients/i }));

    await waitFor(() => expect(screen.getByText(/matches 1 of 5/i)).toBeInTheDocument());
    expect(screen.getByText("Asha Patil")).toBeInTheDocument();
  });

  it("disables the preview button while conditions are incomplete", () => {
    render(
      <AppProviders>
        <RulePreviewPanel scopeKind="global" scopeRef="" conditions={null} />
      </AppProviders>,
    );

    expect(screen.getByRole("button", { name: /preview matching patients/i })).toBeDisabled();
  });
});
