import { useQuery } from "@tanstack/react-query";

import { getPriorityPatients } from "../api/dashboard";
import { severityClassName, severityLabel } from "./severity";

interface Props {
  onSelectPatient: (patientId: string) => void;
}

/** Priority ranking, already computed server-side
 * (services/dashboard.py::list_priority_patients). This renders rank,
 * reasons and severity verbatim — it never touches fact_snapshot or
 * re-derives severity/reasons client-side (CLAUDE.md, plan §5). */
export function PriorityListPage({ onSelectPatient }: Props) {
  const { data: patients, isLoading } = useQuery({
    queryKey: ["dashboard", "priority"],
    queryFn: getPriorityPatients,
  });

  if (isLoading || !patients) {
    return <p>Loading priority list…</p>;
  }

  if (patients.length === 0) {
    return <p>No open alerts right now.</p>;
  }

  return (
    <ol className="priority-list">
      {patients.map((patient) => (
        <li
          key={patient.patient_id}
          className={`priority-row ${severityClassName(patient.highest_severity)}`}
          onClick={() => onSelectPatient(patient.patient_id)}
        >
          <span className="priority-rank">#{patient.rank}</span>
          <span className={`severity-badge ${severityClassName(patient.highest_severity)}`}>
            {severityLabel(patient.highest_severity)}
          </span>
          <strong>{patient.full_name}</strong>
          <span className="priority-meta">
            {patient.open_alert_count} open · oldest {patient.oldest_open_alert_age_minutes}m
          </span>
          <ul className="priority-reasons">
            {/* Reasons carry no stable id of their own (formatted strings, not
                rows) — index is fine since this list only ever re-renders
                from a fresh fetch and never reorders in place. */}
            {patient.reasons.map((reason, i) => (
              <li key={i}>{reason}</li>
            ))}
          </ul>
        </li>
      ))}
    </ol>
  );
}
