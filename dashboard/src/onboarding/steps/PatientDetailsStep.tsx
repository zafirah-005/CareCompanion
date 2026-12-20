import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { createFacility, createPatient, listFacilities } from "../../api/onboarding";
import { ApiError } from "../../api/http";
import type { LanguageCode } from "../../api/types";
import { LANGUAGE_LABELS } from "../constants";
import { ErrorBanner } from "../ErrorBanner";
import type { WizardDraft } from "../OnboardingWizard";

const NEW_FACILITY = "__new__";

interface Props {
  draft: WizardDraft;
  updateDraft: (patch: Partial<WizardDraft>) => void;
  onNext: () => void;
}

export function PatientDetailsStep({ draft, updateDraft, onNext }: Props) {
  const facilitiesQuery = useQuery({ queryKey: ["facilities"], queryFn: listFacilities });

  const [facilityChoice, setFacilityChoice] = useState<string>("");
  const [newFacilityName, setNewFacilityName] = useState("");
  const [fullName, setFullName] = useState("");
  const [phone, setPhone] = useState("");
  const [diagnosis, setDiagnosis] = useState("");
  const [language, setLanguage] = useState<LanguageCode>("mr");
  const [startsOn, setStartsOn] = useState("");
  const [endsOn, setEndsOn] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Already submitted (e.g. nurse navigated back) — nothing to edit, no PATCH
  // endpoint exists for a patient once created.
  if (draft.patient && draft.programme) {
    return (
      <section className="step">
        <h2>Patient details</h2>
        <dl className="recap">
          <dt>Name</dt>
          <dd>{draft.patient.full_name}</dd>
          <dt>Phone</dt>
          <dd>{draft.patient.phone_e164}</dd>
          <dt>Diagnosis</dt>
          <dd>{draft.patient.diagnosis || "—"}</dd>
          <dt>Preferred language</dt>
          <dd>{LANGUAGE_LABELS[draft.patient.preferred_language]}</dd>
          <dt>Programme dates</dt>
          <dd>
            {draft.programme.starts_on} to {draft.programme.ends_on}
          </dd>
        </dl>
        <div className="step-actions">
          <button type="button" onClick={onNext}>
            Next: Care plan
          </button>
        </div>
      </section>
    );
  }

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      let facilityId = facilityChoice;
      let facility = facilitiesQuery.data?.find((f) => f.id === facilityChoice) ?? null;
      if (facilityChoice === NEW_FACILITY) {
        if (!newFacilityName.trim()) {
          throw new Error("Enter a name for the new facility.");
        }
        facility = await createFacility({ name: newFacilityName.trim() });
        facilityId = facility.id;
      }
      if (!facilityId || !facility) {
        throw new Error("Choose or add a facility.");
      }

      const result = await createPatient({
        facility_id: facilityId,
        full_name: fullName.trim(),
        phone_e164: phone.trim(),
        preferred_language: language,
        starts_on: startsOn,
        ends_on: endsOn,
        ...(diagnosis.trim() ? { diagnosis: diagnosis.trim() } : {}),
      });

      updateDraft({ facility, patient: result.patient, programme: result.programme });
      onNext();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : (err as Error).message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <section className="step">
      <h2>Patient details</h2>
      <form onSubmit={handleSubmit}>
        <label>
          Facility
          <select
            value={facilityChoice}
            onChange={(e) => setFacilityChoice(e.target.value)}
            required
          >
            <option value="" disabled>
              Select a facility…
            </option>
            {facilitiesQuery.data?.map((f) => (
              <option key={f.id} value={f.id}>
                {f.name}
              </option>
            ))}
            <option value={NEW_FACILITY}>+ Add a new facility</option>
          </select>
        </label>

        {facilityChoice === NEW_FACILITY && (
          <label>
            New facility name
            <input
              value={newFacilityName}
              onChange={(e) => setNewFacilityName(e.target.value)}
              required
            />
          </label>
        )}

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
          Diagnosis
          <input value={diagnosis} onChange={(e) => setDiagnosis(e.target.value)} />
        </label>

        <label>
          Preferred language
          <select value={language} onChange={(e) => setLanguage(e.target.value as LanguageCode)}>
            {Object.entries(LANGUAGE_LABELS).map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </select>
        </label>

        <label>
          Programme start date
          <input
            type="date"
            value={startsOn}
            onChange={(e) => setStartsOn(e.target.value)}
            required
          />
        </label>

        <label>
          Programme end date
          <input type="date" value={endsOn} onChange={(e) => setEndsOn(e.target.value)} required />
        </label>

        <ErrorBanner message={error} />

        <div className="step-actions">
          <button type="submit" disabled={submitting}>
            {submitting ? "Saving…" : "Next: Care plan"}
          </button>
        </div>
      </form>
    </section>
  );
}
