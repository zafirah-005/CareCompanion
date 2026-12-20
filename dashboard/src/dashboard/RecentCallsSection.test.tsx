import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { RecentCallRead } from "../api/types";
import { RecentCallsSection } from "./RecentCallsSection";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

const COMPLETED: RecentCallRead = {
  call_id: "call-old",
  placed_at: "2026-09-01T04:30:00Z", // 10:00 in India
  ended_at: "2026-09-01T04:35:00Z",
  status: "completed",
  language: "mr",
  answers: [
    { symptom: "pain", capture: "value", severity: 5 },
    { symptom: "breathlessness", capture: "value", severity: 10 },
  ],
};

const PARTIAL: RecentCallRead = {
  call_id: "call-new",
  placed_at: "2026-09-02T04:30:00Z",
  ended_at: "2026-09-02T04:31:00Z",
  status: "partial",
  language: "hi",
  answers: [{ symptom: "pain", capture: "refused", severity: null }],
};

const IN_PROGRESS: RecentCallRead = {
  call_id: "call-live",
  placed_at: "2026-09-03T04:30:00Z",
  ended_at: null,
  status: "calling",
  language: "en",
  answers: [],
};

function renderSection() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <RecentCallsSection patientId="patient-1" />
    </QueryClientProvider>,
  );
}

function stubCalls(responses: Array<RecentCallRead[]>) {
  let polls = 0;
  const fetchMock = vi.fn<typeof fetch>(async () => {
    const body = responses[Math.min(polls, responses.length - 1)];
    polls += 1;
    return jsonResponse(body);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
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

describe("RecentCallsSection", () => {
  it("lists calls newest first with time, status, language and saved answers", async () => {
    const fetchMock = stubCalls([[PARTIAL, COMPLETED]]);
    const { container } = renderSection();

    expect(await screen.findByText("pain: 5")).toBeInTheDocument();
    expect(String(fetchMock.mock.calls[0]?.[0])).toBe("/api/patients/patient-1/calls");

    const heads = [...container.querySelectorAll(".recent-call-head")].map((el) => el.textContent);
    expect(heads).toHaveLength(2);
    expect(heads[0]).toMatch(/Partial/);
    expect(heads[0]).toMatch(/Hindi/);
    expect(heads[1]).toMatch(/Completed/);
    expect(heads[1]).toMatch(/Marathi/);
    expect(heads[1]).toMatch(/10:00/); // shown in India time, not UTC
    expect(screen.getByText("breathlessness: 10")).toBeInTheDocument();
    expect(screen.getByText("pain: declined to answer")).toBeInTheDocument();
  });

  it("says so when there are no calls yet", async () => {
    stubCalls([[]]);
    renderSection();

    expect(await screen.findByText("No calls yet.")).toBeInTheDocument();
  });

  it("shows the server's reason when the calls cannot be loaded", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse({ detail: { message: "patient not found" } }, 404)),
    );
    renderSection();

    expect(await screen.findByRole("alert")).toHaveTextContent("patient not found");
  });

  it("refreshes every 3 seconds while a call is in progress, then stops when it ends", async () => {
    const fetchMock = stubCalls([
      [IN_PROGRESS],
      [{ ...IN_PROGRESS, answers: [{ symptom: "pain", capture: "value", severity: 5 }] }],
      [
        {
          ...IN_PROGRESS,
          status: "completed",
          ended_at: "2026-09-03T04:33:00Z",
          answers: [
            { symptom: "pain", capture: "value", severity: 5 },
            { symptom: "breathlessness", capture: "value", severity: 10 },
          ],
        },
      ],
    ]);
    renderSection();

    expect(await screen.findByText("In progress")).toBeInTheDocument();
    expect(screen.getByText("No answers yet.")).toBeInTheDocument();
    expect(fetchMock).toHaveBeenCalledTimes(1);

    await advance(2000);
    expect(fetchMock).toHaveBeenCalledTimes(1); // not yet: the interval is 3 seconds

    await advance(1500);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(await screen.findByText("pain: 5")).toBeInTheDocument();

    await advance(3000);
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(await screen.findByText("Completed")).toBeInTheDocument();
    expect(screen.getByText("breathlessness: 10")).toBeInTheDocument();

    await advance(30_000); // the call has ended: no more refreshing
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("does not refresh at all when no call is in progress", async () => {
    const fetchMock = stubCalls([[PARTIAL, COMPLETED]]);
    renderSection();

    expect(await screen.findByText("pain: 5")).toBeInTheDocument();
    await advance(15_000);

    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
