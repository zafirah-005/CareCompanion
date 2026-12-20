import { useState } from "react";

import { ApiError } from "../../api/http";
import { createCaregiver } from "../../api/onboarding";
import type { LanguageCode } from "../../api/types";
import { CAREGIVER_CATEGORIES, LANGUAGE_LABELS } from "../constants";
import { ErrorBanner } from "../ErrorBanner";
import type { WizardDraft } from "../OnboardingWizard";

interface Props {
  draft: WizardDraft;
  updateDraft: (patch: Partial<WizardDraft>) => void;
  onNext: () => void;
  onBack: () => void;
}

export function CaregiverStep({ draft, updateDraft, onNext, onBack }: Props) {
  const [relationship, setRelationship] = useState("");
  const [fullName, setFullName] = useState("");
  const [phone, setPhone] = useState("");
  const [language, setLanguage] = useState<LanguageCode | "">("");
  const [categories, setCategories] = useState<string[]>([]);
  const [isPrimary, setIsPrimary] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (draft.caregiver || draft.caregiverSkipped) {
    return (
      <section className="step">
        <h2>Caregiver</h2>
        {draft.caregiver ? (
          <dl className="recap">
            <dt>Name</dt>
            <dd>{draft.caregiver.full_name}</dd>
            <dt>Relationship</dt>
            <dd>{draft.caregiver.relationship}</dd>
            <dt>Phone</dt>
            <dd>{draft.caregiver.phone_e164}</dd>
            <dt>Shares</dt>
            <dd>{draft.caregiver.authorised_categories.join(", ") || "—"}</dd>
          </dl>
        ) : (
          <p>No caregiver was added for this patient.</p>
        )}
        <div className="step-actions">
          <button type="button" onClick={onBack}>
            Back
          </button>
          <button type="button" onClick={onNext}>
            Next: Consent
          </button>
        </div>
      </section>
    );
  }

  const toggleCategory = (value: string) =>
    setCategories((prev) =>
      prev.includes(value) ? prev.filter((c) => c !== value) : [...prev, value],
    );

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!draft.patient) return;
    setError(null);
    setSubmitting(true);
    try {
      const caregiver = await createCaregiver({
        patient_id: draft.patient.id,
        full_name: fullName.trim(),
        relationship: relationship.trim(),
        phone_e164: phone.trim(),
        ...(language ? { preferred_language: language } : {}),
        authorised_categories: categories,
        is_primary: isPrimary,
      });
      updateDraft({ caregiver });
      onNext();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : (err as Error).message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="step">
      <h2>Caregiver</h2>
      <form onSubmit={handleSubmit}>
        <label>
          Relationship to patient
          <input
            placeholder="daughter, son, spouse, …"
            value={relationship}
            onChange={(e) => setRelationship(e.target.value)}
            required
          />
        </label>
        <label>
          Full name
          <input value={fullName} onChange={(e) => setFullName(e.target.value)} required />
        </label>
        <label>
          Phone number
          <input
            type="tel"
            placeholder="+91XXXXXXXXXX"
            pattern="^\+[1-9]\d{6,14}$"
            value={phone}
            onChange={(e) => setPhone(e.target.value)}
            required
          />
        </label>
        <label>
          Preferred language (optional)
          <select value={language} onChange={(e) => setLanguage(e.target.value as LanguageCode | "")}>
            <option value="">Same as patient</option>
            {Object.entries(LANGUAGE_LABELS).map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </select>
        </label>

        <fieldset>
          <legend>Information this caregiver is authorised to receive</legend>
          {CAREGIVER_CATEGORIES.map((category) => (
            <label key={category.value} className="checkbox-row">
              <input
                type="checkbox"
                checked={categories.includes(category.value)}
                onChange={() => toggleCategory(category.value)}
              />
              {category.label}
            </label>
          ))}
        </fieldset>

        <label className="checkbox-row">
          <input
            type="checkbox"
            checked={isPrimary}
            onChange={(e) => setIsPrimary(e.target.checked)}
          />
          Primary contact
        </label>

        <ErrorBanner message={error} />

        <div className="step-actions">
          <button type="button" onClick={onBack}>
            Back
          </button>
          <button
            type="button"
            className="secondary"
            onClick={() => updateDraft({ caregiverSkipped: true })}
          >
            Skip — no caregiver for this patient
          </button>
          <button type="submit" disabled={submitting}>
            {submitting ? "Saving…" : "Next: Consent"}
          </button>
        </div>
      </form>
    </section>
  );
}
