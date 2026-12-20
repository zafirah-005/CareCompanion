import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { getRules } from "../api/rules";
import { RuleEditor } from "./RuleEditor";
import { RuleList } from "./RuleList";

/** The clinician-facing rule builder shell: list of rules + the form editor for
 * whichever one is selected (or a blank "new rule" form). No RBAC gate — that
 * lands with Phase 4 auth, per docs/phases.md. */
export function RulesPage() {
  const { data: rules, isLoading } = useQuery({ queryKey: ["rules"], queryFn: getRules });
  const [selected, setSelected] = useState<string | "new" | null>(null);

  if (isLoading || !rules) {
    return <p>Loading rules…</p>;
  }

  const existing = selected && selected !== "new" ? rules.find((r) => r.rule_key === selected) : undefined;

  return (
    <div className="rules-page">
      <RuleList
        rules={rules}
        selectedRuleKey={selected === "new" ? null : selected}
        onSelect={setSelected}
        onNew={() => setSelected("new")}
      />
      {selected && (
        <RuleEditor
          key={selected}
          existing={existing}
          onSaved={(ruleKey) => setSelected(ruleKey)}
        />
      )}
    </div>
  );
}
