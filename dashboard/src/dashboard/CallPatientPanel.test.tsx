import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { CallStatusRead } from "../api/types";
import { AppProviders } from "../providers";
import { CallPatientPanel } from "./CallPatientPanel";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

const CALL: CallStatusRead = {
  call_id: "call-1",
  patient_id: "patient-1",
  status: "calling",
  started_at: null,
  ended_at: null,
  answers: [],
};

function renderPanel() {
  return render(
    <AppProviders>
      <CallPatientPanel patientId="patient-1" fullName="Asha Patil" language="mr" />
    </AppProviders>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("CallPatientPanel", () => {
  it("shows the patient's name and preferred language beside the button", () => {
    renderPanel();

    expect(screen.getByText("Asha Patil")).toBeInTheDocument();
    expect(screen.getByText(/preferred language: Marathi/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate call" })).toBeEnabled();
  });

  it("starts the call, shows Calling... and then the saved answers when it ends", async () => {
    const urls: string[] = [];
    let polls = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        urls.push(`${init?.method ?? "GET"} ${String(input)}`);
        if (init?.method === "POST") return jsonResponse(CALL, 201);
        polls += 1;
        if (polls === 1) {
          return jsonResponse({
            ...CALL,
            answers: [{ symptom: "pain", capture: "value", severity: 7 }],
          });
        }
        return jsonResponse({
          ...CALL,
          status: "completed",
          ended_at: "2026-09-01T10:00:00Z",
          answers: [
            { symptom: "pain", capture: "value", severity: 7 },
            { symptom: "breathlessness", capture: "not_captured", severity: null },
          ],
        });
      }),
    );
    renderPanel();

    fireEvent.click(screen.getByRole("button", { name: "Generate call" }));

    expect(await screen.findByRole("button", { name: "Calling..." })).toBeDisabled();
    expect(urls[0]).toBe("POST /api/patients/patient-1/calls");
    expect(await screen.findByText("pain: 7")).toBeInTheDocument();
    expect(await screen.findByText("Call finished.", {}, { timeout: 5000 })).toBeInTheDocument();
    expect(screen.getByText("breathlessness: not captured")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate call" })).toBeEnabled();
  });

  it("shows the server's reason when the call is refused, and lets you try again", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse(
          { detail: { message: "this patient's number is not in TWILIO_ALLOWED_TO_NUMBERS" } },
          403,
        ),
      ),
    );
    renderPanel();

    fireEvent.click(screen.getByRole("button", { name: "Generate call" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("TWILIO_ALLOWED_TO_NUMBERS");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Generate call" })).toBeEnabled(),
    );
  });

  it("explains a call that nobody answered", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) =>
        init?.method === "POST"
          ? jsonResponse(CALL, 201)
          : jsonResponse({ ...CALL, status: "no_answer", ended_at: "2026-09-01T10:02:00Z" }),
      ),
    );
    renderPanel();

    fireEvent.click(screen.getByRole("button", { name: "Generate call" }));

    expect(await screen.findByText("No answer.")).toBeInTheDocument();
  });

  it("shows a generic message when the failure is not an API error", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("network down");
      }),
    );
    renderPanel();

    fireEvent.click(screen.getByRole("button", { name: "Generate call" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Something went wrong");
  });
});
