import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AppProviders } from "../providers";
import { PriorityListPage } from "./PriorityListPage";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

describe("PriorityListPage", () => {
  it("renders rank, severity and reasons verbatim, and lifts selection up", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse([
          {
            patient_id: "p1",
            full_name: "Asha Patil",
            rank: 1,
            reasons: ["breathlessness-worsening: breathlessness worsening_day_count=3"],
            highest_severity: "critical",
            open_alert_count: 1,
            oldest_open_alert_age_minutes: 45,
          },
        ]),
      ),
    );

    const onSelectPatient = vi.fn();
    render(
      <AppProviders>
        <PriorityListPage onSelectPatient={onSelectPatient} />
      </AppProviders>,
    );

    await waitFor(() => expect(screen.getByText("Asha Patil")).toBeInTheDocument());
    expect(screen.getByText("#1")).toBeInTheDocument();
    expect(screen.getByText(/critical/i)).toBeInTheDocument();
    expect(
      screen.getByText("breathlessness-worsening: breathlessness worsening_day_count=3"),
    ).toBeInTheDocument();
    expect(screen.getByText(/1 open · oldest 45m/i)).toBeInTheDocument();

    fireEvent.click(screen.getByText("Asha Patil"));
    expect(onSelectPatient).toHaveBeenCalledWith("p1");
  });

  it("shows an empty state when there are no open alerts", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse([])));

    render(
      <AppProviders>
        <PriorityListPage onSelectPatient={vi.fn()} />
      </AppProviders>,
    );

    await waitFor(() => expect(screen.getByText(/no open alerts/i)).toBeInTheDocument());
  });
});
