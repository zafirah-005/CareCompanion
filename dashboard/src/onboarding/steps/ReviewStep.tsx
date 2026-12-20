import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ApiError } from "../../api/http";
import { activateProgramme, getActivationReadiness } from "../../api/onboarding";
import { describeBlockingReasons } from "../activationReadinessText";
import { ErrorBanner } from "../ErrorBanner";
import type { WizardDraft } from "../OnboardingWizard";

interface Props {
  draft: WizardDraft;
  onBack: () => void;
}

export function ReviewStep({ draft, onBack }: Props) {
  const queryClient = useQueryClient();
  const [activating, setActivating] = useState(false);
  const [activateError, setActivateError] = useState<string | null>(null);
  const [activated, setActivated] = useState(false);

  const programmeId = draft.programme?.id;
  const readinessQuery = useQuery({
    queryKey: ["activation-readiness", programmeId],
    queryFn: () => getActivationReadiness(programmeId!),
    enabled: Boolean(programmeId),
  });

  if (!draft.patient || !draft.programme || !programmeId) return null;

  const medicationCount = draft.medications.filter((r) => r.saved).length;
  const activityCount = Object.values(draft.activities).reduce(
    (sum, rows) => sum + rows.filter((r) => r.saved).length,
    0,
  );
  const vitalsCount = draft.vitals.filter((r) => r.saved).length;
  const appointmentCount = draft.appointments.filter((r) => r.saved).length;
  const consentCount = Object.keys(draft.grantedConsents).length;

  const handleActivate = async () => {
    setActivateError(null);
    setActivating(true);
    try {
      await activateProgramme(programmeId);
      setActivated(true);
    } catch (err) {
      setActivateError(err instanceof ApiError ? err.message : (err as Error).message);
    } finally {
      setActivating(false);
    }
  };

  const readiness = readinessQuery.data;
  const blockingReasons = readiness ? describeBlockingReasons(readiness) : [];

  return (
    <section className="step">
      <h2>Review</h2>

      <dl className="recap">
        <dt>Patient</dt>
        <dd>{draft.patient.full_name}</dd>
        <dt>Care plan</dt>
        <dd>
          {medicationCount} medication(s), {activityCount} diet/hydration/activity/physio
          entr{activityCount === 1 ? "y" : "ies"}, {vitalsCount} vital(s), {appointmentCount}{" "}
          appointment(s)
        </dd>
        <dt>Caregiver</dt>
        <dd>{draft.caregiver ? draft.caregiver.full_name : "None"}</dd>
        <dt>Consents granted</dt>
        <dd>{consentCount}</dd>
      </dl>

      <h3>Activation readiness</h3>
      {readinessQuery.isLoading && <p>Checking…</p>}
      {readinessQuery.isError && (
        <ErrorBanner message="Could not check activation readiness. Try again." />
      )}
      {readiness && (
        <>
          {readiness.ready ? (
            <p className="ready-banner">Ready to activate.</p>
          ) : (
            <ul className="blocking-reasons">
              {blockingReasons.map((reason) => (
                <li key={reason}>{reason}</li>
              ))}
            </ul>
          )}
        </>
      )}

      {activated && <p className="ready-banner">Programme activated.</p>}
      <ErrorBanner message={activateError} />

      <div className="step-actions">
        <button type="button" onClick={onBack} disabled={activated}>
          Back
        </button>
        <button
          type="button"
          onClick={() => queryClient.invalidateQueries({ queryKey: ["activation-readiness", programmeId] })}
        >
          Re-check
        </button>
        <button
          type="button"
          onClick={handleActivate}
          disabled={!readiness?.ready || activating || activated}
        >
          {activated ? "Activated" : activating ? "Activating…" : "Activate"}
        </button>
      </div>
    </section>
  );
}
