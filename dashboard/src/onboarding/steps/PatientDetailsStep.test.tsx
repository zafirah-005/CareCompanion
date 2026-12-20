import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AppProviders } from "../../providers";
import { PatientDetailsStep } from "./PatientDetailsStep";
import type { WizardDraft } from "../OnboardingWizard";

const EMPTY_DRAFT: WizardDraft = {
  facility: null,
  patient: null,
  programme: null,
  medications: [],
  activities: { meal: [], hydration: [], activity: [], physiotherapy: [] },
  vitals: [],
  appointments: [],
  activatedComponents: [],
  caregiver: null,
  caregiverSkipped: false,
  grantedConsents: {},
};

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("PatientDetailsStep", () => {
  let updateDraft: ReturnType<typeof vi.fn>;
  let onNext: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    updateDraft = vi.fn();
    onNext = vi.fn();

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        const method = init?.method ?? "GET";

        if (url.endsWith("/api/facilities") && method === "GET") {
          return jsonResponse([{ id: "facility-1", name: "Sunrise Clinic", created_at: "2026-01-01" }]);
        }
        if (url.endsWith("/api/patients") && method === "POST") {
          return jsonResponse(
            {
              patient: {
                id: "patient-1",
                facility_id: "facility-1",
                full_name: "Asha Patil",
                phone_e164: "+919812345678",
                preferred_language: "mr",
                diagnosis: null,
                created_at: "2026-01-01",
              },
              programme: {
                id: "programme-1",
                patient_id: "patient-1",
                status: "draft",
                starts_on: "2026-09-01",
                ends_on: "2026-10-01",
                activated_components: [],
                activated_at: null,
                created_at: "2026-01-01",
              },
            },
            201,
          );
        }
        throw new Error(`unexpected fetch: ${method} ${url}`);
      }),
    );
  });

  it("lists existing facilities and submits a new patient", async () => {
    render(
      <AppProviders>
        <PatientDetailsStep draft={EMPTY_DRAFT} updateDraft={updateDraft} onNext={onNext} />
      </AppProviders>,
    );

    await screen.findByRole("option", { name: "Sunrise Clinic" });

    fireEvent.change(screen.getByLabelText(/facility/i), { target: { value: "facility-1" } });
    fireEvent.change(screen.getByLabelText(/full name/i), { target: { value: "Asha Patil" } });
    fireEvent.change(screen.getByLabelText(/phone number/i), {
      target: { value: "+919812345678" },
    });
    fireEvent.change(screen.getByLabelText(/programme start date/i), {
      target: { value: "2026-09-01" },
    });
    fireEvent.change(screen.getByLabelText(/programme end date/i), {
      target: { value: "2026-10-01" },
    });
    fireEvent.click(screen.getByRole("button", { name: /next: care plan/i }));

    await waitFor(() => expect(onNext).toHaveBeenCalledOnce());
    expect(updateDraft).toHaveBeenCalledWith(
      expect.objectContaining({
        patient: expect.objectContaining({ full_name: "Asha Patil" }),
        programme: expect.objectContaining({ id: "programme-1" }),
      }),
    );
  });

  it("shows a read-only recap instead of the form once a patient already exists", () => {
    const draftWithPatient: WizardDraft = {
      ...EMPTY_DRAFT,
      patient: {
        id: "patient-1",
        facility_id: "facility-1",
        full_name: "Asha Patil",
        phone_e164: "+919812345678",
        preferred_language: "mr",
        diagnosis: null,
        created_at: "2026-01-01",
      },
      programme: {
        id: "programme-1",
        patient_id: "patient-1",
        status: "draft",
        starts_on: "2026-09-01",
        ends_on: "2026-10-01",
        activated_components: [],
        activated_at: null,
        created_at: "2026-01-01",
      },
    };

    render(
      <AppProviders>
        <PatientDetailsStep draft={draftWithPatient} updateDraft={updateDraft} onNext={onNext} />
      </AppProviders>,
    );

    expect(screen.getByText("Asha Patil")).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: /full name/i })).not.toBeInTheDocument();
  });
});
