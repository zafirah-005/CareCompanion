import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { AlertWithReasonRead } from "../api/types";
import { AppProviders } from "../providers";
import { AlertActionForm } from "./AlertActionForm";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

const BASE_ALERT: AlertWithReasonRead = {
  id: "alert-1",
  patient_id: "patient-1",
  rule_version_id: "rv-1",
  severity: "high",
  state: "open",
  fact_snapshot: {},
  triggered_by_call_id: null,
  sla_due_at: "2026-09-14T12:00:00Z",
  closed_by_user_id: null,
  closed_at: null,
  created_at: "2026-09-14T10:00:00Z",
  rule_key: "breathlessness-worsening",
  reason: "Breathlessness severity (out of 10) is 8 or more (reported: 9).",
  events: [],
};

describe("AlertActionForm", () => {
  it("posts the selected action kind with no note by default", async () => {
    let postedUrl = "";
    let postedBody: unknown;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        postedUrl = String(input);
        postedBody = init?.body ? JSON.parse(String(init.body)) : undefined;
        return jsonResponse({ ...BASE_ALERT, state: "actioned" });
      }),
    );

    render(
      <AppProviders>
        <AlertActionForm alert={BASE_ALERT} patientId="patient-1" />
      </AppProviders>,
    );

    fireEvent.click(screen.getByRole("button", { name: /record action/i }));

    await waitFor(() => expect(postedUrl).toContain("/alerts/alert-1/actions"));
    expect(postedBody).toEqual({ action: "called_caregiver" });
  });

  it("requires a note when the action is 'other', and includes it in the POST body", async () => {
    let postedBody: unknown;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
        postedBody = init?.body ? JSON.parse(String(init.body)) : undefined;
        return jsonResponse({ ...BASE_ALERT, state: "actioned" });
      }),
    );

    render(
      <AppProviders>
        <AlertActionForm alert={BASE_ALERT} patientId="patient-1" />
      </AppProviders>,
    );

    fireEvent.change(screen.getByLabelText(/^action/i), { target: { value: "other" } });
    expect(screen.getByRole("button", { name: /record action/i })).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/note/i), { target: { value: "spoke with son" } });
    expect(screen.getByRole("button", { name: /record action/i })).not.toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: /record action/i }));

    await waitFor(() =>
      expect(postedBody).toEqual({ action: "other", note: "spoke with son" }),
    );
  });

  it("acknowledges and closes the alert against their own endpoints", async () => {
    const calledUrls: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        calledUrls.push(String(input));
        return jsonResponse({ ...BASE_ALERT, state: "acknowledged" });
      }),
    );

    render(
      <AppProviders>
        <AlertActionForm alert={BASE_ALERT} patientId="patient-1" />
      </AppProviders>,
    );

    fireEvent.click(screen.getByRole("button", { name: /^acknowledge$/i }));
    await waitFor(() => expect(calledUrls.some((u) => u.endsWith("/alerts/alert-1/acknowledge"))).toBe(true));

    fireEvent.click(screen.getByRole("button", { name: /^close$/i }));
    await waitFor(() => expect(calledUrls.some((u) => u.endsWith("/alerts/alert-1/close"))).toBe(true));
  });

  it("hides the action form and shows a closed note once the alert is closed", () => {
    vi.stubGlobal("fetch", vi.fn());

    render(
      <AppProviders>
        <AlertActionForm alert={{ ...BASE_ALERT, state: "closed" }} patientId="patient-1" />
      </AppProviders>,
    );

    expect(screen.queryByRole("button", { name: /record action/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /acknowledge/i })).not.toBeInTheDocument();
    expect(screen.getByText(/this alert is closed/i)).toBeInTheDocument();
  });
});
