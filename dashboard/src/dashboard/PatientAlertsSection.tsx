import { useQuery } from "@tanstack/react-query";

import { listPatientAlerts } from "../api/dashboard";
import { ApiError } from "../api/http";
import { ErrorBanner } from "../onboarding/ErrorBanner";
import { AlertsSection } from "./sections/AlertsSection";

export const ALERTS_POLL_MS = 3000;

interface Props {
  patientId: string;
}

/** The patient's alerts, read from the database and refreshed every few seconds so
 * an alert raised while a call is finishing shows up without a reload. The server
 * decides which alerts exist and writes each reason (the rules engine, never this
 * page): this component only displays them. The query key sits under
 * ["dashboard", "patient", id] so acknowledging or closing an alert refreshes it. */
export function PatientAlertsSection({ patientId }: Props) {
  const {
    data: alerts,
    error,
    isLoading,
  } = useQuery({
    queryKey: ["dashboard", "patient", patientId, "alerts"],
    queryFn: () => listPatientAlerts(patientId),
    staleTime: 0,
    refetchInterval: ALERTS_POLL_MS,
  });

  const errorMessage =
    error instanceof ApiError
      ? error.message
      : error
        ? "Could not load alerts. Try again."
        : null;

  return (
    <section className="patient-alerts" aria-label="Alerts">
      <h3>Alerts</h3>
      <ErrorBanner message={errorMessage} />
      {isLoading && <p>Loading alerts…</p>}
      {alerts !== undefined && <AlertsSection alerts={alerts} patientId={patientId} />}
    </section>
  );
}
