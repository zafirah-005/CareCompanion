import { useState } from "react";

import type { CallHistoryEntryRead } from "../../api/types";

interface Props {
  calls: CallHistoryEntryRead[];
}

/** Each call row expands to its CallTurns — the actual transcript data
 * (CallAttempt.transcript_uri is a separate, currently-unpopulated external
 * blob reference; schemas/dashboard.py::CallHistoryEntryRead's turns list IS
 * the MVP transcript). Pure presentational aside from its own expand/collapse
 * state; no fetching of its own. */
export function CallHistorySection({ calls }: Props) {
  const [expandedIds, setExpandedIds] = useState<Set<string>>(new Set());

  const toggle = (id: string) =>
    setExpandedIds((current) => {
      const next = new Set(current);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });

  if (calls.length === 0) {
    return <p>No calls yet.</p>;
  }

  return (
    <ul className="call-history">
      {calls.map((call) => {
        const expanded = expandedIds.has(call.id);
        return (
          <li key={call.id}>
            <button type="button" onClick={() => toggle(call.id)}>
              {expanded ? "▾" : "▸"} {call.purpose} —{" "}
              {call.started_at ? new Date(call.started_at).toLocaleString() : "not started"}
              {" · "}
              {call.disposition ?? "pending"}
              {call.language_used ? ` · ${call.language_used}` : ""}
            </button>
            {expanded && (
              <ol className="call-transcript">
                {call.turns.length === 0 ? (
                  <li>No turns recorded.</li>
                ) : (
                  call.turns.map((turn) => (
                    <li key={turn.id}>
                      <strong>{turn.node_id}</strong>
                      {turn.raw_asr ? `: "${turn.raw_asr}"` : " — no speech captured"} (
                      {turn.capture})
                    </li>
                  ))
                )}
              </ol>
            )}
          </li>
        );
      })}
    </ul>
  );
}
