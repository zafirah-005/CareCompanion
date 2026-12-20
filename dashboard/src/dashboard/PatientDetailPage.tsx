import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { getPatientDetail } from "../api/dashboard";
import { ApiError } from "../api/http";
import { ErrorBanner } from "../onboarding/ErrorBanner";
import { CallPatientPanel } from "./CallPatientPanel";
import { PatientAlertsSection } from "./PatientAlertsSection";
import { RecentCallsSection } from "./RecentCallsSection";
import { ScheduleSection } from "./ScheduleSection";
import { AdherenceSection } from "./sections/AdherenceSection";
import { AlertsSection } from "./sections/AlertsSection";
import { CallHistorySection } from "./sections/CallHistorySection";
import { CarePlanSection } from "./sections/CarePlanSection";
import { CareProgressSection } from "./sections/CareProgressSection";
import { SymptomTimelineSection } from "./sections/SymptomTimelineSection";
import { VitalsSection } from "./sections/VitalsSection";

type Tab =
  | "care-plan"
  | "calls"
  | "symptoms"
  | "vitals"
  | "adherence"
  | "progress"
  | "alerts";

interface Props {
  patientId: string;
  /** Returns to whichever list this patient was opened from — see App.tsx. */
  onBack: () => void;
}

/** The consolidated patient view: one composed payload
 * (GET /dashboard/patients/{id}), in-page tabs via local useState — the same
 * pattern App.tsx itself uses for its top-level tabs. */
export function PatientDetailPage({ patientId, onBack }: Props) {
  const [tab, setTab] = useState<Tab>("care-plan");
  const {
    data: patient,
    isLoading,
    error,
    refetch,
  } = useQuery({
    queryKey: ["dashboard", "patient", patientId],
    queryFn: () => getPatientDetail(patientId),
  });

  // A failed load must say so: without this the page sat on "Loading patient…" forever.
  if (!patient && error) {
    return (
      <div className="patient-detail">
        <button type="button" onClick={onBack}>
          ← Back
        </button>
        <ErrorBanner
          message={
            error instanceof ApiError
              ? `Could not load this patient: ${error.message}`
              : "Could not load this patient. Check that care-api is running."
          }
        />
        <button type="button" onClick={() => void refetch()}>
          Retry
        </button>
      </div>
    );
  }

  if (isLoading || !patient) {
    return <p>Loading patient…</p>;
  }

  const hasOpenAlerts = patient.alerts.some((alert) => alert.state !== "closed");

  return (
    <div className="patient-detail">
      <button type="button" onClick={onBack}>
        ← Back
      </button>
      <h2>{patient.full_name}</h2>
      <p className="step-hint">
        {patient.preferred_language.toUpperCase()}
        {patient.diagnosis ? ` · ${patient.diagnosis}` : ""}
        {patient.discharged_on
          ? ` · discharged ${new Date(patient.discharged_on).toLocaleDateString()}`
          : ""}
      </p>

      <CallPatientPanel
        patientId={patientId}
        fullName={patient.full_name}
        language={patient.preferred_language}
      />

      <ScheduleSection patientId={patientId} />

      <RecentCallsSection patientId={patientId} />

      <PatientAlertsSection patientId={patientId} />

      <nav className="tabs">
        <button type="button" disabled={tab === "care-plan"} onClick={() => setTab("care-plan")}>
          Care plan
        </button>
        <button type="button" disabled={tab === "calls"} onClick={() => setTab("calls")}>
          Calls
        </button>
        <button type="button" disabled={tab === "symptoms"} onClick={() => setTab("symptoms")}>
          Symptoms
        </button>
        <button type="button" disabled={tab === "vitals"} onClick={() => setTab("vitals")}>
          Vitals
        </button>
        <button type="button" disabled={tab === "adherence"} onClick={() => setTab("adherence")}>
          Adherence
        </button>
        <button type="button" disabled={tab === "progress"} onClick={() => setTab("progress")}>
          Care progress
        </button>
        <button type="button" disabled={tab === "alerts"} onClick={() => setTab("alerts")}>
          Alerts{hasOpenAlerts ? " ●" : ""}
        </button>
      </nav>

      {tab === "care-plan" && <CarePlanSection carePlan={patient.care_plan} />}
      {tab === "calls" && <CallHistorySection calls={patient.call_history} />}
      {tab === "symptoms" && <SymptomTimelineSection symptoms={patient.symptom_timeline} />}
      {tab === "vitals" && <VitalsSection vitals={patient.vitals} />}
      {tab === "adherence" && <AdherenceSection adherence={patient.adherence} />}
      {tab === "progress" && <CareProgressSection patientId={patientId} />}
      {tab === "alerts" && <AlertsSection alerts={patient.alerts} patientId={patientId} />}
    </div>
  );
}
