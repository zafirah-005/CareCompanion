import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { callInOneMinute, getCallSchedule, setCallSchedule } from "../api/callSchedule";
import { ApiError } from "../api/http";
import type { CallScheduleRead } from "../api/types";
import { ErrorBanner } from "../onboarding/ErrorBanner";

export const SCHEDULE_POLL_MS = 5000;

/** Times are stored in UTC and shown in India time. */
function formatNextCall(iso: string): string {
  return new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata" });
}

/** "09:00:00" from the server -> "09:00" for a time input. */
function toInputTime(serverTime: string | null): string {
  return serverTime ? serverTime.slice(0, 5) : "";
}

interface Props {
  patientId: string;
}

/** When this patient is scheduled to be called: a daily time with an on/off switch,
 * and a "call in 1 minute" for demos. The server decides when a call is actually
 * due and enforces the dev-safety limits (off by default, at most 2 attempts a day,
 * never outside the scheduled time); this section only edits and shows the schedule. */
export function ScheduleSection({ patientId }: Props) {
  const queryClient = useQueryClient();
  const queryKey = ["dashboard", "patient", patientId, "call-schedule"];
  const { data: schedule, error, isLoading } = useQuery({
    queryKey,
    queryFn: () => getCallSchedule(patientId),
    staleTime: 0,
    refetchInterval: SCHEDULE_POLL_MS,
  });

  // What the nurse has typed but not saved yet; null = show what the server has.
  const [draft, setDraft] = useState<{ enabled: boolean; time: string } | null>(null);
  const enabled = draft?.enabled ?? schedule?.enabled ?? false;
  const time = draft?.time ?? toInputTime(schedule?.daily_time ?? null);

  const onSaved = (saved: CallScheduleRead) => {
    queryClient.setQueryData(queryKey, saved);
    setDraft(null);
  };
  const save = useMutation({
    mutationFn: () => setCallSchedule(patientId, enabled, time || null),
    onSuccess: onSaved,
  });
  const callSoon = useMutation({
    mutationFn: () => callInOneMinute(patientId),
    onSuccess: onSaved,
  });

  const failure = error ?? save.error ?? callSoon.error;
  const errorMessage =
    failure instanceof ApiError
      ? failure.message
      : failure
        ? "Could not load or change the schedule. Try again."
        : null;

  return (
    <section className="call-schedule" aria-label="Schedule">
      <h3>Schedule</h3>
      <ErrorBanner message={errorMessage} />
      {isLoading && <p>Loading schedule…</p>}
      {schedule !== undefined && (
        <>
          <p>
            {schedule.next_call_at
              ? `Next call at ${formatNextCall(schedule.next_call_at)}`
              : "No call scheduled."}
          </p>
          <div className="call-schedule-form">
            <label>
              <input
                type="checkbox"
                checked={enabled}
                onChange={(event) => setDraft({ enabled: event.target.checked, time })}
              />{" "}
              Call every day
            </label>
            <label>
              Time (India){" "}
              <input
                type="time"
                value={time}
                onChange={(event) => setDraft({ enabled, time: event.target.value })}
              />
            </label>
            <button
              type="button"
              disabled={save.isPending || (enabled && time === "") || draft === null}
              onClick={() => save.mutate()}
            >
              Save schedule
            </button>
            <button type="button" disabled={callSoon.isPending} onClick={() => callSoon.mutate()}>
              Call in 1 minute
            </button>
          </div>
          <p className="step-hint">
            Off by default. Calls today: {schedule.attempts_today} of {schedule.max_attempts_per_day}.
            {schedule.last_message ? ` Last: ${schedule.last_message}` : ""}
          </p>
        </>
      )}
    </section>
  );
}
