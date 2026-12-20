import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { PatientDetailRead, RecentCallRead } from "../api/types";
import { PatientDetailPage } from "./PatientDetailPage";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

const DETAIL: PatientDetailRead = {
  patient_id: "p1",
  full_name: "Demo Patient",
  preferred_language: "en",
  diagnosis: null,
  discharged_on: null,
  care_plan: { medications: [], care_activities: [], vitals_config: [] },
  call_history: [],
  symptom_timeline: [],
  vitals: [],
  adherence: { scheduled: 0, taken: 0, missed: 0, pending: 0, deferred: 0, adherence_ratio: null },
  alerts: [],
  upcoming_appointments: [],
};

const SCHEDULE = {
  patient_id: "p1",
  enabled: false,
  daily_time: null,
  once_at: null,
  next_call_at: null,
  attempts_today: 0,
  max_attempts_per_day: 2,
  last_attempt_at: null,
  last_message: null,
};

const CALLS: RecentCallRead[] = [
  {
    call_id: "c1",
    placed_at: "2026-09-02T04:30:00Z",
    ended_at: "2026-09-02T04:35:00Z",
    status: "completed",
    language: "en",
    answers: [
      { symptom: "pain", capture: "value", severity: 5 },
      { symptom: "breathlessness", capture: "value", severity: 10 },
    ],
  },
];

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <PatientDetailPage patientId="p1" onBack={() => {}} />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("PatientDetailPage", () => {
  it("shows the saved answers in Recent calls as soon as the page opens (e.g. after a reload)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        if (String(input).endsWith("/alerts")) return jsonResponse([]);
        if (String(input).endsWith("/call-schedule")) return jsonResponse(SCHEDULE);
        return String(input).endsWith("/calls") ? jsonResponse(CALLS) : jsonResponse(DETAIL);
      }),
    );
    renderPage();

    expect(await screen.findByRole("heading", { name: "Recent calls" })).toBeInTheDocument();
    expect(await screen.findByText("pain: 5")).toBeInTheDocument();
    expect(screen.getByText("breathlessness: 10")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate call" })).toBeEnabled();
  });

  it("says the patient could not be loaded, instead of loading forever, and can retry", async () => {
    let detailRequests = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        if (String(input).endsWith("/calls") || String(input).endsWith("/alerts")) {
          return jsonResponse([]);
        }
        if (String(input).endsWith("/call-schedule")) return jsonResponse(SCHEDULE);
        detailRequests += 1;
        // A real 500 from care-api is plain text, not JSON.
        return detailRequests === 1
          ? new Response("Internal Server Error", { status: 500 })
          : jsonResponse(DETAIL);
      }),
    );
    renderPage();

    expect(await screen.findByRole("alert")).toHaveTextContent("Could not load this patient");
    expect(screen.queryByText("Loading patient…")).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByRole("heading", { name: "Demo Patient" })).toBeInTheDocument();
  });
});
