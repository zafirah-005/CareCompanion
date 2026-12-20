import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { acknowledgeAlert, closeAlert, postAlertAction } from "../api/dashboard";
import type { AlertActionKind, AlertWithReasonRead } from "../api/types";

const ACTION_LABELS: Record<AlertActionKind, string> = {
  called_caregiver: "Called caregiver",
  escalated_to_doctor: "Escalated to doctor",
  no_action_needed: "No action needed",
  other: "Other",
};

const ACTION_KINDS = Object.keys(ACTION_LABELS) as AlertActionKind[];

interface Props {
  alert: AlertWithReasonRead;
  patientId: string;
}

/** Records what a care-team member did about one alert (ES-07). Mirrors
 * RuleEditor's mutation+invalidate convention: one mutation per lifecycle
 * action, each invalidating the consolidated patient view on success so the
 * alert history and priority list both reflect it.
 *
 * Actioning never closes the alert — services/alerts.py::record_alert_action
 * keeps "actioned" and "closed" as separate calls (closing requires a named
 * user, ES-07), and this form keeps that same separation rather than
 * collapsing them into one button. */
export function AlertActionForm({ alert, patientId }: Props) {
  const queryClient = useQueryClient();
  const [action, setAction] = useState<AlertActionKind>("called_caregiver");
  const [note, setNote] = useState("");

  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: ["dashboard", "patient", patientId] });

  const actionMutation = useMutation({
    mutationFn: () => postAlertAction(alert.id, { action, note: note.trim() || undefined }),
    onSuccess: async () => {
      setNote("");
      await invalidate();
    },
  });

  const acknowledgeMutation = useMutation({
    mutationFn: () => acknowledgeAlert(alert.id),
    onSuccess: invalidate,
  });

  const closeMutation = useMutation({
    mutationFn: () => closeAlert(alert.id, note.trim() || undefined),
    onSuccess: async () => {
      setNote("");
      await invalidate();
    },
  });

  if (alert.state === "closed") {
    return <p className="alert-closed-note">This alert is closed.</p>;
  }

  // "other" needs a note to mean anything — validate client-side too, mirroring
  // ConditionBuilder's validate-before-enabling-submit pattern.
  const noteRequired = action === "other";
  const canSubmitAction = !noteRequired || note.trim() !== "";
  const pending =
    actionMutation.isPending || acknowledgeMutation.isPending || closeMutation.isPending;

  return (
    <div className="alert-action-form">
      <label>
        Action
        <select value={action} onChange={(e) => setAction(e.target.value as AlertActionKind)}>
          {ACTION_KINDS.map((kind) => (
            <option key={kind} value={kind}>
              {ACTION_LABELS[kind]}
            </option>
          ))}
        </select>
      </label>

      <label>
        Note{noteRequired ? " (required)" : " (optional)"}
        <textarea value={note} onChange={(e) => setNote(e.target.value)} />
      </label>

      <div className="alert-action-buttons">
        <button
          type="button"
          disabled={!canSubmitAction || pending}
          onClick={() => actionMutation.mutate()}
        >
          Record action
        </button>
        <button
          type="button"
          disabled={pending || alert.state === "acknowledged"}
          onClick={() => acknowledgeMutation.mutate()}
        >
          Acknowledge
        </button>
        <button type="button" disabled={pending} onClick={() => closeMutation.mutate()}>
          Close
        </button>
      </div>

      {actionMutation.isError && <p role="alert">{(actionMutation.error as Error).message}</p>}
      {acknowledgeMutation.isError && (
        <p role="alert">{(acknowledgeMutation.error as Error).message}</p>
      )}
      {closeMutation.isError && <p role="alert">{(closeMutation.error as Error).message}</p>}
    </div>
  );
}
