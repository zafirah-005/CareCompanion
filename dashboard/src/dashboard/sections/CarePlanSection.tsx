import type { CarePlanRead } from "../../api/types";

interface Props {
  carePlan: CarePlanRead;
}

/** Pure presentational — read-only render of the care plan already loaded by
 * PatientDetailPage's single query. No fetching of its own. */
export function CarePlanSection({ carePlan }: Props) {
  return (
    <div className="care-plan-section">
      <h3>Medications</h3>
      {carePlan.medications.length === 0 ? (
        <p>No medications on file.</p>
      ) : (
        <ul>
          {carePlan.medications.map(({ medication, schedules }) => (
            <li key={medication.id}>
              <strong>{medication.name}</strong>
              {medication.form ? ` (${medication.form})` : ""}
              {schedules.length > 0 && (
                <ul>
                  {schedules.map((schedule) => (
                    <li key={schedule.id}>
                      {schedule.quantity} at {schedule.times_of_day.join(", ") || "no fixed time"} —
                      from {new Date(schedule.effective_from).toLocaleDateString()}
                      {schedule.effective_to
                        ? ` to ${new Date(schedule.effective_to).toLocaleDateString()}`
                        : ""}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}

      <h3>Care activities</h3>
      {carePlan.care_activities.length === 0 ? (
        <p>No activities on file.</p>
      ) : (
        <ul>
          {carePlan.care_activities.map((activity) => (
            <li key={activity.id}>
              {activity.kind} — {activity.times_of_day.join(", ") || "no fixed time"}
            </li>
          ))}
        </ul>
      )}

      <h3>Vitals monitored</h3>
      {carePlan.vitals_config.length === 0 ? (
        <p>No vitals configured.</p>
      ) : (
        <ul>
          {carePlan.vitals_config.map((vital) => (
            <li key={vital.id}>
              {vital.vital} ({vital.unit}) — plausible range {vital.plausible_min}–
              {vital.plausible_max}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
