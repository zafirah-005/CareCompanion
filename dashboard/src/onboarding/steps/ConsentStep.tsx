import { useState } from "react";

import { ApiError } from "../../api/http";
import { createConsent } from "../../api/onboarding";
import type { ConsentPurpose } from "../../api/types";
import { CONSENT_PURPOSE_LABELS, LANGUAGE_LABELS } from "../constants";
import { CONSENT_NOTICES, NOTICE_VERSION } from "../consentNotices";
import { ErrorBanner } from "../ErrorBanner";
import type { WizardDraft } from "../OnboardingWizard";

interface Props {
  draft: WizardDraft;
  updateDraft: (patch: Partial<WizardDraft>) => void;
  onNext: () => void;
  onBack: () => void;
}

const ALWAYS_REQUIRED: ConsentPurpose[] = ["voice_contact", "call_recording", "data_processing"];

export function ConsentStep({ draft, updateDraft, onNext, onBack }: Props) {
  const [pending, setPending] = useState<ConsentPurpose | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (!draft.patient) return null;
  const language = draft.patient.preferred_language;

  const purposes: ConsentPurpose[] = draft.caregiver
    ? [...ALWAYS_REQUIRED, "caregiver_disclosure"]
    : ALWAYS_REQUIRED;

  const grant = async (purpose: ConsentPurpose) => {
    setError(null);
    setPending(purpose);
    try {
      const consent = await createConsent({
        patient_id: draft.patient!.id,
        purpose,
        state: "granted",
        notice_version: NOTICE_VERSION,
        notice_language: language,
      });
      updateDraft({ grantedConsents: { ...draft.grantedConsents, [purpose]: consent } });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : (err as Error).message);
    } finally {
      setPending(null);
    }
  };

  return (
    <section className="step">
      <h2>Consent</h2>
      <p className="step-hint">Shown to the patient in {LANGUAGE_LABELS[language]}.</p>

      {purposes.map((purpose) => {
        const granted = Boolean(draft.grantedConsents[purpose]);
        return (
          <div className="consent-row" key={purpose}>
            <label className="checkbox-row">
              <input
                type="checkbox"
                checked={granted}
                disabled={granted || pending === purpose}
                onChange={() => grant(purpose)}
              />
              {CONSENT_PURPOSE_LABELS[purpose]}
            </label>
            <p className="notice-text" lang={language}>
              {CONSENT_NOTICES[purpose][language]}
            </p>
          </div>
        );
      })}

      <ErrorBanner message={error} />

      <div className="step-actions">
        <button type="button" onClick={onBack}>
          Back
        </button>
        <button type="button" onClick={onNext}>
          Next: Review
        </button>
      </div>
    </section>
  );
}
