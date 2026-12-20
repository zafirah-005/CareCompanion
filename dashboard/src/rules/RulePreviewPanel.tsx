import { useMutation } from "@tanstack/react-query";

import { previewRule } from "../api/rules";
import type { ConditionSet, RuleScopeKind } from "../api/types";

interface Props {
  scopeKind: RuleScopeKind;
  scopeRef: string;
  conditions: ConditionSet | null;
}

/** "Which patients would this fire for right now" — POST /rules/preview against the
 * in-progress (possibly unsaved) condition set, per CLAUDE.md's clinician-preview requirement. */
export function RulePreviewPanel({ scopeKind, scopeRef, conditions }: Props) {
  const mutation = useMutation({
    mutationFn: () =>
      previewRule({
        scope_kind: scopeKind,
        scope_ref: scopeKind === "patient" ? scopeRef : undefined,
        conditions: conditions as ConditionSet,
      }),
  });

  const disabled = conditions === null || (scopeKind === "patient" && scopeRef.trim() === "");

  return (
    <div className="rule-preview">
      <button type="button" disabled={disabled} onClick={() => mutation.mutate()}>
        Preview matching patients
      </button>
      {mutation.isPending && <p>Checking current patients…</p>}
      {mutation.isError && <p role="alert">{(mutation.error as Error).message}</p>}
      {mutation.isSuccess && (
        <div>
          <p>
            Matches {mutation.data.matches.length} of {mutation.data.candidate_count} patient(s)
            right now.
          </p>
          <ul>
            {mutation.data.matches.map((m) => (
              <li key={m.patient_id}>{m.patient_name}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
