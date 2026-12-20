import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { AppProviders } from "../../providers";
import type { Patient } from "../../api/types";
import { ConsentStep } from "./ConsentStep";
import type { WizardDraft } from "../OnboardingWizard";

const PATIENT: Patient = {
  id: "patient-1",
  facility_id: "facility-1",
  full_name: "Asha Patil",
  phone_e164: "+919812345678",
  preferred_language: "hi",
  diagnosis: null,
  created_at: "2026-01-01",
};

const DRAFT: WizardDraft = {
  facility: null,
  patient: PATIENT,
  programme: null,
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

describe("ConsentStep", () => {
  let updateDraft: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    updateDraft = vi.fn();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
        const body = JSON.parse(String(init?.body ?? "{}"));
        return jsonResponse({
          id: "consent-1",
          patient_id: body.patient_id,
          purpose: body.purpose,
          state: body.state,
          notice_version: body.notice_version,
          notice_language: body.notice_language,
          created_at: "2026-01-01",
        });
      }),
    );
  });

  it("shows the notice text in the patient's preferred language, not English", () => {
    render(
      <AppProviders>
        <ConsentStep draft={DRAFT} updateDraft={updateDraft} onNext={vi.fn()} onBack={vi.fn()} />
      </AppProviders>,
    );

    // Hindi text for voice_contact, from consentNotices.ts.
    expect(screen.getByText(/फ़ोन पर कॉल करेंगे/)).toBeInTheDocument();
  });

  it("does not show caregiver_disclosure when no caregiver was added", () => {
    render(
      <AppProviders>
        <ConsentStep draft={DRAFT} updateDraft={updateDraft} onNext={vi.fn()} onBack={vi.fn()} />
      </AppProviders>,
    );

    expect(
      screen.queryByText(/permission to share updates with the caregiver/i),
    ).not.toBeInTheDocument();
  });

  it("posts a grant when a toggle is switched on and records it in the draft", async () => {
    render(
      <AppProviders>
        <ConsentStep draft={DRAFT} updateDraft={updateDraft} onNext={vi.fn()} onBack={vi.fn()} />
      </AppProviders>,
    );

    fireEvent.click(screen.getByLabelText(/permission to call the patient/i));

    await waitFor(() =>
      expect(updateDraft).toHaveBeenCalledWith(
        expect.objectContaining({
          grantedConsents: expect.objectContaining({
            voice_contact: expect.objectContaining({ purpose: "voice_contact", state: "granted" }),
          }),
        }),
      ),
    );
  });
});
