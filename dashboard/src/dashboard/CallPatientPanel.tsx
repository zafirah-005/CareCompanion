import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { getPatientCall, startPatientCall } from "../api/calls";
import { ApiError } from "../api/http";
import type { LanguageCode } from "../api/types";
import { LANGUAGE_LABELS } from "../onboarding/constants";
import { ErrorBanner } from "../onboarding/ErrorBanner";
import { answerText } from "./callAnswers";

const POLL_MS = 2000;

const FINISHED_TEXT: Record<string, string> = {
  completed: "Call finished.",
  partial: "Call ended early.",
  no_answer: "No answer.",
  busy: "The line was busy.",
  unreachable: "Could not connect the call.",
  disconnected: "The call dropped before the patient answered anything.",
};

interface Props {
  patientId: string;
  fullName: string;
  language: LanguageCode;
}

/** Starts an outbound check-in call to this patient and shows how it goes
 * (dev-only calling: the server refuses any number not on its allowlist).
 * The answers appear as the patient gives them, read back from what was saved
 * — not from the call audio. */
export function CallPatientPanel({ patientId, fullName, language }: Props) {
  const queryClient = useQueryClient();
  const [callId, setCallId] = useState<string | null>(null);

  const startMutation = useMutation({
    mutationFn: () => startPatientCall(patientId),
    onSuccess: (call) => {
      setCallId(call.call_id);
      // The new call is already in the database: show it in "Recent calls" now.
      void queryClient.invalidateQueries({ queryKey: ["calls", patientId] });
    },
  });

  const { data: call, error: pollError } = useQuery({
    queryKey: ["call", patientId, callId],
    queryFn: () => getPatientCall(patientId, callId as string),
    enabled: callId !== null,
    // Poll only while the call is still going; staleTime 0 so each poll refetches.
    refetchInterval: (query) => (query.state.data?.status === "calling" ? POLL_MS : false),
    staleTime: 0,
  });

  const finished = call !== undefined && call.status !== "calling";
  const callStatus = call?.status;
  const answerCount = call?.answers.length ?? 0;
  const calling = startMutation.isPending || (callId !== null && !finished && !pollError);

  // Once the call ends the saved answers are part of the patient's record:
  // refresh the consolidated view so the Symptoms and Calls tabs show them.
  useEffect(() => {
    if (finished) {
      void queryClient.invalidateQueries({ queryKey: ["dashboard", "patient", patientId] });
    }
  }, [finished, patientId, queryClient]);

  // Keep "Recent calls" in step with what this panel's own poll sees: a new answer, or the end.
  useEffect(() => {
    if (callId !== null && callStatus !== undefined) {
      void queryClient.invalidateQueries({ queryKey: ["calls", patientId] });
    }
  }, [callId, callStatus, answerCount, patientId, queryClient]);

  const error = startMutation.error ?? pollError;
  const errorMessage =
    error instanceof ApiError ? error.message : error ? "Something went wrong. Try again." : null;

  return (
    <section className="call-panel" aria-label="Call this patient">
      <p className="call-patient">
        <strong>{fullName}</strong> · preferred language: {LANGUAGE_LABELS[language]}
      </p>
      <button
        type="button"
        className="call-button"
        disabled={calling}
        onClick={() => {
          setCallId(null);
          startMutation.mutate();
        }}
      >
        {calling ? "Calling..." : "Generate call"}
      </button>
      <ErrorBanner message={errorMessage} />
      {finished && (
        <div className="call-result" role="status">
          <p>{FINISHED_TEXT[call.status] ?? `Call ended (${call.status}).`}</p>
          {call.answers.length > 0 && (
            <ul>
              {call.answers.map((answer, index) => (
                <li key={`${answer.symptom}-${index}`}>{answerText(answer)}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {calling && call !== undefined && call.answers.length > 0 && (
        <ul className="call-result" aria-label="Answers so far">
          {call.answers.map((answer, index) => (
            <li key={`${answer.symptom}-${index}`}>{answerText(answer)}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
