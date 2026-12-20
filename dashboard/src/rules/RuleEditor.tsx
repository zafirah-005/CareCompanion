import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { createRuleVersion, getFactCatalog } from "../api/rules";
import type { AlertSeverity, ConditionSet, PathwayRole, RuleScopeKind, RuleSummaryRead } from "../api/types";
import { ConditionBuilder } from "./ConditionBuilder";
import { decodeConditionSet } from "./conditionValue";
import { RulePreviewPanel } from "./RulePreviewPanel";
import { RuleVersionHistory } from "./RuleVersionHistory";

const SEVERITIES: AlertSeverity[] = ["critical", "high", "medium", "info"];
const PATHWAY_ROLES: PathwayRole[] = ["caregiver", "treating_doctor"];

interface Props {
  /** The rule being edited, or undefined when authoring a brand-new rule. */
  existing?: RuleSummaryRead;
  onSaved: (ruleKey: string) => void;
}

/** The form-based rule editor (CLAUDE.md: "clinicians never see JSON"). Saving
 * always creates the *next* version — packages/care-api/services/rules.py's
 * create_rule_version never updates a row in place, and this form doesn't either. */
export function RuleEditor({ existing, onSaved }: Props) {
  const latest = existing?.latest_version;
  const queryClient = useQueryClient();

  const { data: catalog, isLoading: catalogLoading } = useQuery({
    queryKey: ["fact-catalog"],
    queryFn: getFactCatalog,
  });

  const [ruleKey, setRuleKey] = useState(existing?.rule_key ?? "");
  const [scopeKind, setScopeKind] = useState<RuleScopeKind>(latest?.scope_kind ?? "global");
  const [scopeRef, setScopeRef] = useState(latest?.scope_ref ?? "");
  const [severity, setSeverity] = useState<AlertSeverity>(latest?.severity ?? "medium");
  const [slaMinutes, setSlaMinutes] = useState(String(latest?.sla_minutes ?? 60));
  const [pathway, setPathway] = useState<string[]>(latest?.pathway ?? []);
  const [hot, setHot] = useState(latest?.hot ?? false);
  const [emergencyContentKey, setEmergencyContentKey] = useState(latest?.emergency_content_key ?? "");
  const [conditions, setConditions] = useState<ConditionSet | null>(null);

  const mutation = useMutation({
    mutationFn: () =>
      createRuleVersion({
        rule_key: ruleKey,
        scope_kind: scopeKind,
        scope_ref: scopeKind === "patient" ? scopeRef : undefined,
        conditions: conditions as ConditionSet,
        severity,
        sla_minutes: Number(slaMinutes),
        pathway,
        hot,
        emergency_content_key: hot ? emergencyContentKey : undefined,
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["rules"] });
      await queryClient.invalidateQueries({ queryKey: ["rule-versions", ruleKey] });
      onSaved(ruleKey);
    },
  });

  const togglePathwayRole = (role: PathwayRole) =>
    setPathway((current) =>
      current.includes(role) ? current.filter((r) => r !== role) : [...current, role],
    );

  const hotOk = !hot || emergencyContentKey.trim() !== "";
  const scopeOk = scopeKind === "global" || scopeRef.trim() !== "";
  const canSave =
    ruleKey.trim() !== "" &&
    conditions !== null &&
    pathway.length > 0 &&
    hotOk &&
    scopeOk &&
    !mutation.isPending;

  if (catalogLoading || !catalog) {
    return <p>Loading fact catalog…</p>;
  }

  return (
    <div className="rule-editor">
      <h2>{existing ? `Edit rule: ${existing.rule_key}` : "New rule"}</h2>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          mutation.mutate();
        }}
      >
        <label>
          Rule key
          <input
            value={ruleKey}
            disabled={!!existing}
            onChange={(e) => setRuleKey(e.target.value)}
            placeholder="e.g. breathlessness-worsening"
          />
        </label>

        <fieldset>
          <legend>Scope</legend>
          <label>
            <input
              type="radio"
              name="scope-kind"
              checked={scopeKind === "global"}
              onChange={() => setScopeKind("global")}
            />
            All patients
          </label>
          <label>
            <input
              type="radio"
              name="scope-kind"
              checked={scopeKind === "patient"}
              onChange={() => setScopeKind("patient")}
            />
            One patient
          </label>
          {scopeKind === "patient" && (
            <label>
              Patient ID
              <input value={scopeRef} onChange={(e) => setScopeRef(e.target.value)} />
            </label>
          )}
        </fieldset>

        <ConditionBuilder
          catalog={catalog.entries}
          initial={latest ? (decodeConditionSet(latest.condition) ?? undefined) : undefined}
          onChange={setConditions}
        />

        <label>
          Severity
          <select value={severity} onChange={(e) => setSeverity(e.target.value as AlertSeverity)}>
            {SEVERITIES.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </label>

        <label>
          SLA (minutes)
          <input
            type="number"
            min={1}
            value={slaMinutes}
            onChange={(e) => setSlaMinutes(e.target.value)}
          />
        </label>

        <fieldset>
          <legend>Notify, in order</legend>
          {PATHWAY_ROLES.map((role) => (
            <label key={role}>
              <input
                type="checkbox"
                checked={pathway.includes(role)}
                onChange={() => togglePathwayRole(role)}
              />
              {role === "caregiver" ? "Caregiver" : "Treating doctor"}
              {pathway.includes(role) && ` (step ${pathway.indexOf(role) + 1})`}
            </label>
          ))}
        </fieldset>

        <label>
          <input type="checkbox" checked={hot} onChange={(e) => setHot(e.target.checked)} />
          Check this mid-call (red-flag / emergency rule)
        </label>
        {hot && (
          <label>
            Emergency content key
            <input
              value={emergencyContentKey}
              onChange={(e) => setEmergencyContentKey(e.target.value)}
              placeholder="approved content key spoken to the patient"
            />
          </label>
        )}

        {mutation.isError && <p role="alert">{(mutation.error as Error).message}</p>}

        <button type="submit" disabled={!canSave}>
          {existing ? "Save new version" : "Create rule"}
        </button>
      </form>

      <RulePreviewPanel scopeKind={scopeKind} scopeRef={scopeRef} conditions={conditions} />

      {existing && <RuleVersionHistory ruleKey={existing.rule_key} />}
    </div>
  );
}
