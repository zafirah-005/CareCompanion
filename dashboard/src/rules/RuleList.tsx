import type { RuleSummaryRead } from "../api/types";

interface Props {
  rules: RuleSummaryRead[];
  selectedRuleKey: string | null;
  onSelect: (ruleKey: string) => void;
  onNew: () => void;
}

export function RuleList({ rules, selectedRuleKey, onSelect, onNew }: Props) {
  return (
    <div className="rule-list">
      <button type="button" onClick={onNew}>
        + New rule
      </button>
      <table>
        <thead>
          <tr>
            <th>Rule</th>
            <th>Severity</th>
            <th>SLA</th>
            <th>Pathway</th>
            <th>Versions</th>
          </tr>
        </thead>
        <tbody>
          {rules.map((rule) => (
            <tr
              key={rule.rule_key}
              className={rule.rule_key === selectedRuleKey ? "selected" : undefined}
              onClick={() => onSelect(rule.rule_key)}
            >
              <td>{rule.rule_key}</td>
              <td>{rule.latest_version.severity}</td>
              <td>{rule.latest_version.sla_minutes}m</td>
              <td>{rule.latest_version.pathway.join(" → ") || "none"}</td>
              <td>{rule.version_count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
