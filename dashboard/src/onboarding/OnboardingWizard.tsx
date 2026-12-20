import { useState } from "react";

import type { CareProgramme, Caregiver, Consent, ConsentPurpose, Facility, Patient } from "../api/types";
import { CaregiverStep } from "./steps/CaregiverStep";
import { CarePlanStep } from "./steps/care-plan/CarePlanStep";
import { ConsentStep } from "./steps/ConsentStep";
import { PatientDetailsStep } from "./steps/PatientDetailsStep";
import { ReviewStep } from "./steps/ReviewStep";
import type { ActivityDraft, ActivityKind, AppointmentDraft, MedicationDraft, VitalsDraft } from "./draftTypes";

export interface WizardDraft {
  facility: Facility | null;
  patient: Patient | null;
  programme: CareProgramme | null;
  medications: MedicationDraft[];
  activities: Record<ActivityKind, ActivityDraft[]>;
  vitals: VitalsDraft[];
  appointments: AppointmentDraft[];
  activatedComponents: string[];
  caregiver: Caregiver | null;
  caregiverSkipped: boolean;
  grantedConsents: Partial<Record<ConsentPurpose, Consent>>;
}

const INITIAL_DRAFT: WizardDraft = {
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

const STEP_LABELS = ["Patient details", "Care plan", "Caregiver", "Consent", "Review"];

export function OnboardingWizard() {
  const [step, setStep] = useState(0);
  const [draft, setDraft] = useState<WizardDraft>(INITIAL_DRAFT);

  const updateDraft = (patch: Partial<WizardDraft>) => setDraft((prev) => ({ ...prev, ...patch }));
  const goNext = () => setStep((s) => Math.min(s + 1, STEP_LABELS.length - 1));
  const goBack = () => setStep((s) => Math.max(s - 1, 0));
  const goToStep = (target: number) => {
    if (target <= step) setStep(target);
  };

  return (
    <div className="wizard">
      <ol className="step-indicator">
        {STEP_LABELS.map((label, index) => (
          <li key={label}>
            <button
              type="button"
              className={index === step ? "current" : index < step ? "done" : ""}
              disabled={index > step}
              onClick={() => goToStep(index)}
            >
              <span className="step-number">{index + 1}</span> {label}
            </button>
          </li>
        ))}
      </ol>

      {step === 0 && <PatientDetailsStep draft={draft} updateDraft={updateDraft} onNext={goNext} />}
      {step === 1 && (
        <CarePlanStep draft={draft} updateDraft={updateDraft} onNext={goNext} onBack={goBack} />
      )}
      {step === 2 && (
        <CaregiverStep draft={draft} updateDraft={updateDraft} onNext={goNext} onBack={goBack} />
      )}
      {step === 3 && (
        <ConsentStep draft={draft} updateDraft={updateDraft} onNext={goNext} onBack={goBack} />
      )}
      {step === 4 && <ReviewStep draft={draft} onBack={goBack} />}
    </div>
  );
}
