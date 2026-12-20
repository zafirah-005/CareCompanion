import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { AppProviders } from "../providers";
import { PatientListPage } from "./PatientListPage";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

describe("PatientListPage", () => {
  it("renders patient summaries and lifts selection up on row click", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse([
          {
            patient_id: "p1",
            full_name: "Asha Patil",
            adherence_ratio: "0.8",
            missed_count_7d: 1,
            open_alert_count: 2,
            highest_open_alert_severity: "high",
            symptom_trend_summary: "breathlessness: worsened",
            next_appointment_at: "2026-09-20T10:00:00Z",
          },
        ]),
      ),
    );

    const onSelectPatient = vi.fn();
    render(
      <AppProviders>
        <PatientListPage onSelectPatient={onSelectPatient} />
      </AppProviders>,
    );

    await waitFor(() => expect(screen.getByText("Asha Patil")).toBeInTheDocument());
    expect(screen.getByText("80%")).toBeInTheDocument();
    expect(screen.getByText(/high · 2/i)).toBeInTheDocument();
    expect(screen.getByText("breathlessness: worsened")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Asha Patil"));
    expect(onSelectPatient).toHaveBeenCalledWith("p1");
  });

  it("shows an empty state when there are no active patients", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse([])));

    render(
      <AppProviders>
        <PatientListPage onSelectPatient={vi.fn()} />
      </AppProviders>,
    );

    await waitFor(() => expect(screen.getByText(/no active patients/i)).toBeInTheDocument());
  });
});
