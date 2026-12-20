import type { AlertWithReasonRead } from "../../api/types";
import { AlertActionForm } from "../AlertActionForm";
import { severityClassName, severityLabel } from "../severity";

interface Props {
  alerts: AlertWithReasonRead[];
  patientId: string;
}

/** Renders each alert with its rule_key, a severity badge (colour + shape,
 * see styles.css), state, event history, and an embedded AlertActionForm.
 * Pure presentational aside from AlertActionForm itself, which owns its own
 * mutations. */
export function AlertsSection({ alerts, patientId }: Props) {
  if (alerts.length === 0) {
    return <p>No alerts for this patient.</p>;
  }

  return (
    <ul className="alerts-section">
      {alerts.map((alert) => (
        <li key={alert.id} className={`alert-card ${severityClassName(alert.severity)}`}>
          <div className="alert-card-header">
            <span className={`severity-badge ${severityClassName(alert.severity)}`}>
              {severityLabel(alert.severity)}
            </span>
            <strong>{alert.rule_key}</strong>
            <span className="alert-state">{alert.state}</span>
          </div>
          <p className="alert-reason">{alert.reason}</p>
          <p>SLA due {new Date(alert.sla_due_at).toLocaleString()}</p>
          {alert.events.length > 0 && (
            <ul className="alert-events">
              {alert.events.map((event) => (
                <li key={event.id}>
                  {new Date(event.occurred_at).toLocaleString()} — {event.kind}
                  {event.note ? `: ${event.note}` : ""}
                </li>
              ))}
            </ul>
          )}
          <AlertActionForm alert={alert} patientId={patientId} />
        </li>
      ))}
    </ul>
  );
}
