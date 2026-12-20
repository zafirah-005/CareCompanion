import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AlertWithReasonRead } from "../api/types";
import { PatientAlertsSection } from "./PatientAlertsSection";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

const ALERT: AlertWithReasonRead = {
  id: "alert-1",
  patient_id: "patient-1",
  rule_version_id: "rv-1",
  severity: "high",
  state: "open",
  fact_snapshot: {},
  triggered_by_call_id: "call-1",
  sla_due_at: "2026-09-14T12:00:00Z",
  closed_by_user_id: null,
  closed_at: null,
  created_at: "2026-09-14T10:00:00Z",
  rule_key: "draft-pain-8-or-more",
  reason:
    "Draft rule, needs clinician sign-off. Pain severity (out of 10) is 8 or more (reported: 9).",
  events: [],
};

function renderSection() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <PatientAlertsSection patientId="patient-1" />
    </QueryClientProvider>,
  );
}

async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("PatientAlertsSection", () => {
  it("shows each alert with its severity, rule and the reason in plain words", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () => jsonResponse([ALERT]));
    vi.stubGlobal("fetch", fetchMock);
    renderSection();

    expect(await screen.findByRole("heading", { name: "Alerts" })).toBeInTheDocument();
    expect(await screen.findByText("draft-pain-8-or-more")).toBeInTheDocument();
    expect(screen.getByText("High")).toBeInTheDocument();
    expect(screen.getByText(/Draft rule, needs clinician sign-off\./)).toBeInTheDocument();
    expect(screen.getByText(/Pain severity \(out of 10\) is 8 or more/)).toBeInTheDocument();
    expect(String(fetchMock.mock.calls[0]?.[0])).toBe("/api/patients/patient-1/alerts");
  });

  it("says so when there are no alerts", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse([])));
    renderSection();

    expect(await screen.findByText("No alerts for this patient.")).toBeInTheDocument();
  });

  it("refreshes every 3 seconds so a new alert appears without a reload", async () => {
    let polls = 0;
    const fetchMock = vi.fn<typeof fetch>(async () => {
      polls += 1;
      return jsonResponse(polls === 1 ? [] : [ALERT]);
    });
    vi.stubGlobal("fetch", fetchMock);
    renderSection();

    expect(await screen.findByText("No alerts for this patient.")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    await advance(2000);
    expect(fetchMock).toHaveBeenCalledTimes(1); // not yet: the interval is 3 seconds

    await advance(1500);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(await screen.findByText("draft-pain-8-or-more")).toBeInTheDocument();
  });

  it("shows the server's reason when the alerts cannot be loaded", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse({ detail: { message: "patient not found" } }, 404)),
    );
    renderSection();

    expect(await screen.findByRole("alert")).toHaveTextContent("patient not found");
  });
});
