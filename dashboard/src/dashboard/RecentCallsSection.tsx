import { useQuery } from "@tanstack/react-query";

import { listPatientCalls } from "../api/calls";
import { ApiError } from "../api/http";
import type { RecentCallRead } from "../api/types";
import { LANGUAGE_LABELS } from "../onboarding/constants";
import { ErrorBanner } from "../onboarding/ErrorBanner";
import { answerText } from "./callAnswers";

export const RECENT_CALLS_POLL_MS = 3000;

const STATUS_LABELS: Record<string, string> = {
  calling: "In progress",
  completed: "Completed",
  partial: "Partial",
  disconnected: "Disconnected",
  no_answer: "No answer",
  busy: "Busy",
  unreachable: "Could not connect",
  declined: "Declined",
  wrong_person: "Wrong person",
  ended: "Ended",
};

function statusLabel(status: string): string {
  return STATUS_LABELS[status] ?? status.replaceAll("_", " ");
}

/** Dates are stored in UTC and shown in India time. */
function formatPlacedAt(iso: string): string {
  return new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" });
}

/** True while any call is still going: the one condition that keeps this list refreshing. */
function anyCallInProgress(calls: RecentCallRead[] | undefined): boolean {
  return calls?.some((call) => call.status === "calling") ?? false;
}

interface Props {
  patientId: string;
}

/** The patient's recent calls, newest first, read from the database — so the same
 * answers show after a reload and for any nurse who opens the page. While a call is
 * in progress the list refreshes every few seconds so answers appear as they are
 * saved; once no call is in progress it stops. */
export function RecentCallsSection({ patientId }: Props) {
  const { data: calls, error, isLoading } = useQuery({
    queryKey: ["calls", patientId],
    queryFn: () => listPatientCalls(patientId),
    // Always show what is saved now, not what was fetched a while ago.
    staleTime: 0,
    refetchInterval: (query) => (anyCallInProgress(query.state.data) ? RECENT_CALLS_POLL_MS : false),
  });

  const errorMessage =
    error instanceof ApiError
      ? error.message
      : error
        ? "Could not load recent calls. Try again."
        : null;

  return (
    <section className="recent-calls" aria-label="Recent calls">
      <h3>Recent calls</h3>
      <ErrorBanner message={errorMessage} />
      {isLoading && <p>Loading recent calls…</p>}
      {calls !== undefined && calls.length === 0 && <p>No calls yet.</p>}
      {calls !== undefined && calls.length > 0 && (
        <ul>
          {calls.map((call) => (
            <li key={call.call_id} className="recent-call">
              <p className="recent-call-head">
                <strong>{formatPlacedAt(call.placed_at)}</strong>
                {" · "}
                <span className={`call-status call-status-${call.status}`}>
                  {statusLabel(call.status)}
                </span>
                {" · "}
                {call.language ? LANGUAGE_LABELS[call.language] : "Language not set"}
              </p>
              {call.answers.length > 0 ? (
                <ul aria-label="Saved answers">
                  {call.answers.map((answer, index) => (
                    <li key={`${answer.symptom}-${index}`}>{answerText(answer)}</li>
                  ))}
                </ul>
              ) : (
                <p className="step-hint">
                  {call.status === "calling" ? "No answers yet." : "No answers saved."}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
