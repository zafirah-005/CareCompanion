import { useQuery } from "@tanstack/react-query";

import { getPatientSummaries } from "../api/dashboard";
import { severityClassName, severityLabel } from "./severity";

interface Props {
  onSelectPatient: (patientId: string) => void;
}

/** Active-patient list (Phase 4 §3/§4). Pure list rendering that lifts row
 * selection up via a callback prop — mirrors RuleList's own convention of
 * never owning navigation itself. */
export function PatientListPage({ onSelectPatient }: Props) {
  const { data: patients, isLoading } = useQuery({
    queryKey: ["dashboard", "patients"],
    queryFn: getPatientSummaries,
  });

  if (isLoading || !patients) {
    return <p>Loading patients…</p>;
  }

  if (patients.length === 0) {
    return <p>No active patients yet.</p>;
  }

  return (
    <div className="patient-list">
      <table>
        <thead>
          <tr>
            <th>Patient</th>
            <th>Adherence</th>
            <th>Missed (7d)</th>
            <th>Open alerts</th>
            <th>Symptom trend</th>
            <th>Next appointment</th>
          </tr>
        </thead>
        <tbody>
          {patients.map((patient) => (
            <tr key={patient.patient_id} onClick={() => onSelectPatient(patient.patient_id)}>
              <td>{patient.full_name}</td>
              <td>
                {patient.adherence_ratio !== null
                  ? `${Math.round(Number(patient.adherence_ratio) * 100)}%`
                  : "—"}
              </td>
              <td>{patient.missed_count_7d}</td>
              <td>
                {patient.open_alert_count > 0 && patient.highest_open_alert_severity ? (
                  <span
                    className={`severity-badge ${severityClassName(patient.highest_open_alert_severity)}`}
                  >
                    {severityLabel(patient.highest_open_alert_severity)} · {patient.open_alert_count}
                  </span>
                ) : (
                  "None"
                )}
              </td>
              <td>{patient.symptom_trend_summary ?? "—"}</td>
              <td>
                {patient.next_appointment_at
                  ? new Date(patient.next_appointment_at).toLocaleString()
                  : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
