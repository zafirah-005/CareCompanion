import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { CallScheduleRead } from "../api/types";
import { ScheduleSection } from "./ScheduleSection";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

const OFF: CallScheduleRead = {
  patient_id: "patient-1",
  enabled: false,
  daily_time: null,
  once_at: null,
  next_call_at: null,
  attempts_today: 0,
  max_attempts_per_day: 2,
  last_attempt_at: null,
  last_message: null,
};

const ON: CallScheduleRead = {
  ...OFF,
  enabled: true,
  daily_time: "09:00:00",
  next_call_at: "2026-10-15T03:30:00Z", // 09:00 in India
};

function renderSection() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ScheduleSection patientId="patient-1" />
    </QueryClientProvider>,
  );
}

/** A tiny fake care-api: GET reads the schedule, PUT and POST change it. */
function stubApi(start: CallScheduleRead, onWrite?: (init: RequestInit, url: string) => Response) {
  const calls: Array<{ method: string; url: string; body: unknown }> = [];
  const fetchMock = vi.fn<typeof fetch>(async (input, init) => {
    const method = init?.method ?? "GET";
    const url = String(input);
    const body = init?.body ? JSON.parse(String(init.body)) : undefined;
    calls.push({ method, url, body });
    if (method === "GET") return jsonResponse(start);
    return onWrite ? onWrite(init ?? {}, url) : jsonResponse(start);
  });
  vi.stubGlobal("fetch", fetchMock);
  return { fetchMock, calls };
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

describe("ScheduleSection", () => {
  it("starts off: no call scheduled, nothing ticked, and says it is off by default", async () => {
    stubApi(OFF);
    renderSection();

    expect(await screen.findByText("No call scheduled.")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Call every day/ })).not.toBeChecked();
    expect(screen.getByText(/Off by default\. Calls today: 0 of 2\./)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save schedule" })).toBeDisabled();
  });

  it("shows the next call in India time and the time that is set", async () => {
    stubApi(ON);
    renderSection();

    expect(await screen.findByText(/Next call at .*9:00/)).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Call every day/ })).toBeChecked();
    expect(screen.getByLabelText(/Time \(India\)/)).toHaveValue("09:00");
  });

  it("saves the time and the on/off switch, then shows the next call", async () => {
    const { calls } = stubApi(OFF, () => jsonResponse(ON));
    renderSection();
    await screen.findByText("No call scheduled.");

    fireEvent.click(screen.getByRole("checkbox", { name: /Call every day/ }));
    fireEvent.change(screen.getByLabelText(/Time \(India\)/), { target: { value: "09:00" } });
    fireEvent.click(screen.getByRole("button", { name: "Save schedule" }));

    expect(await screen.findByText(/Next call at .*9:00/)).toBeInTheDocument();
    const put = calls.find((call) => call.method === "PUT");
    expect(put?.url).toBe("/api/patients/patient-1/call-schedule");
    expect(put?.body).toEqual({ enabled: true, daily_time: "09:00" });
  });

  it("cannot be turned on without a time", async () => {
    stubApi(OFF);
    renderSection();
    await screen.findByText("No call scheduled.");

    fireEvent.click(screen.getByRole("checkbox", { name: /Call every day/ }));

    expect(screen.getByRole("button", { name: "Save schedule" })).toBeDisabled();
  });

  it("turns the schedule off again", async () => {
    const { calls } = stubApi(ON, () => jsonResponse({ ...ON, enabled: false, next_call_at: null }));
    renderSection();
    await screen.findByText(/Next call at/);

    fireEvent.click(screen.getByRole("checkbox", { name: /Call every day/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save schedule" }));

    expect(await screen.findByText("No call scheduled.")).toBeInTheDocument();
    expect(calls.find((call) => call.method === "PUT")?.body).toEqual({
      enabled: false,
      daily_time: "09:00",
    });
  });

  it("'Call in 1 minute' asks the server for a one-shot and shows when it is due", async () => {
    const soon = { ...OFF, once_at: "2026-10-15T03:31:00Z", next_call_at: "2026-10-15T03:31:00Z" };
    const { calls } = stubApi(OFF, () => jsonResponse(soon));
    renderSection();
    await screen.findByText("No call scheduled.");

    fireEvent.click(screen.getByRole("button", { name: "Call in 1 minute" }));

    expect(await screen.findByText(/Next call at .*9:01/)).toBeInTheDocument();
    const post = calls.find((call) => call.method === "POST");
    expect(post?.url).toBe("/api/patients/patient-1/call-schedule/call-soon");
  });

  it("shows how many calls were tried today and why the last one did or did not go", async () => {
    stubApi({ ...ON, attempts_today: 2, last_message: "the call was refused (403): not allowed" });
    renderSection();

    expect(
      await screen.findByText(
        /Calls today: 2 of 2\. Last: the call was refused \(403\): not allowed/,
      ),
    ).toBeInTheDocument();
  });

  it("shows the server's reason when the schedule cannot be saved", async () => {
    stubApi(OFF, () => jsonResponse({ detail: { message: "patient not found" } }, 404));
    renderSection();
    await screen.findByText("No call scheduled.");

    fireEvent.click(screen.getByRole("button", { name: "Call in 1 minute" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("patient not found");
  });

  it("refreshes every 5 seconds so the next call and the day's count stay current", async () => {
    const { fetchMock } = stubApi(OFF);
    renderSection();
    await screen.findByText("No call scheduled.");
    expect(fetchMock).toHaveBeenCalledTimes(1);

    await advance(4000);
    expect(fetchMock).toHaveBeenCalledTimes(1);

    await advance(1500);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
