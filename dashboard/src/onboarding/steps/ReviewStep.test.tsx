import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { CareProgramme, Patient } from "../../api/types";
import { AppProviders } from "../../providers";
import type { WizardDraft } from "../OnboardingWizard";
import { ReviewStep } from "./ReviewStep";

const PATIENT: Patient = {
  id: "patient-1",
  facility_id: "facility-1",
  full_name: "Asha Patil",
  phone_e164: "+919812345678",
  preferred_language: "mr",
  diagnosis: null,
  created_at: "2026-01-01",
};

const PROGRAMME: CareProgramme = {
  id: "programme-1",
  patient_id: "patient-1",
  status: "draft",
  starts_on: "2026-09-01",
  ends_on: "2026-10-01",
  activated_components: [],
  activated_at: null,
  created_at: "2026-01-01",
};

const BASE_DRAFT: WizardDraft = {
  facility: null,
  patient: PATIENT,
  programme: PROGRAMME,
  medications: [],
  activities: { meal: [], hydration: [], activity: [], physiotherapy: [] },
  vitals: [],
  appointments: [],
  activatedComponents: [],
  caregiver: null,
  caregiverSkipped: true,
  grantedConsents: {},
};

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status });
}

describe("ReviewStep", () => {
  it("disables Activate and lists plain-language reasons when not ready", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        jsonResponse({
          ready: false,
          has_activated_components: false,
          missing_care_plan_components: [],
          contact_number_complete: true,
          missing_consent_purposes: ["voice_contact"],
        }),
      ),
    );

    render(
      <AppProviders>
        <ReviewStep draft={BASE_DRAFT} onBack={vi.fn()} />
      </AppProviders>,
    );

    await screen.findByText(/permission to call the patient has not been granted yet/i);
    expect(screen.getByRole("button", { name: /^activate$/i })).toBeDisabled();
  });

  it("enables Activate once readiness says ready, and activating shows confirmation", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url.includes("/activation-readiness")) {
          return jsonResponse({
            ready: true,
            has_activated_components: true,
            missing_care_plan_components: [],
            contact_number_complete: true,
            missing_consent_purposes: [],
          });
        }
        if (url.includes("/activate") && init?.method === "POST") {
          return jsonResponse({ ...PROGRAMME, status: "active" });
        }
        throw new Error(`unexpected fetch: ${url}`);
      }),
    );

    render(
      <AppProviders>
        <ReviewStep draft={BASE_DRAFT} onBack={vi.fn()} />
      </AppProviders>,
    );

    const activateButton = await screen.findByRole("button", { name: /^activate$/i });
    await waitFor(() => expect(activateButton).toBeEnabled());

    fireEvent.click(activateButton);

    await waitFor(() => expect(screen.getByText(/programme activated/i)).toBeInTheDocument());
  });
});
