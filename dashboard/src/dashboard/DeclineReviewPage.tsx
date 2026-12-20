import { useQuery } from "@tanstack/react-query";

import { getDeclineReview } from "../api/dashboard";
import { trendArrow, trendClassName } from "./progressTrend";

interface Props {
  onSelectPatient: (patientId: string) => void;
}

/** Decline-pattern surfacing for clinical review (PR-01): active patients
 * ordered by 7-day Care Progress trend, most declining first — already
 * sorted server-side (services/dashboard.py::list_declining_patients). This
 * is a SORT for a clinician to look at, never a fired alert — CLAUDE.md
 * keeps threshold/severity logic in rules-engine as data; a clinician who
 * wants this to actually alert authors a rule against `progress.trend_7d`. */
export function DeclineReviewPage({ onSelectPatient }: Props) {
  const { data: patients, isLoading } = useQuery({
    queryKey: ["dashboard", "decline-review"],
    queryFn: getDeclineReview,
  });

  if (isLoading || !patients) {
    return <p>Loading decline review…</p>;
  }

  if (patients.length === 0) {
    return <p>No active patients to review yet.</p>;
  }

  return (
    <div className="patient-list">
      <table>
        <thead>
          <tr>
            <th>Patient</th>
            <th>Latest score</th>
            <th>7-day trend</th>
            <th>30-day trend</th>
          </tr>
        </thead>
        <tbody>
          {patients.map((patient) => {
            const trend7d = patient.trend_7d === null ? null : Number(patient.trend_7d);
            const trend30d = patient.trend_30d === null ? null : Number(patient.trend_30d);
            return (
              <tr key={patient.patient_id} onClick={() => onSelectPatient(patient.patient_id)}>
                <td>{patient.full_name}</td>
                <td>{patient.latest_score ?? "—"}</td>
                <td className={trendClassName(trend7d)}>
                  {trendArrow(trend7d)} {patient.trend_7d ?? "not enough data yet"}
                </td>
                <td className={trendClassName(trend30d)}>
                  {trendArrow(trend30d)} {patient.trend_30d ?? "not enough data yet"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
