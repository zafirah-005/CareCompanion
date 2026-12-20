import { useQuery } from "@tanstack/react-query";

import { getRuleVersions } from "../api/rules";
import type { RuleVersionSummary } from "../api/types";

/** Fields worth showing a clinician a change in, between two adjacent versions. */
function changedFields(current: RuleVersionSummary, previous: RuleVersionSummary | undefined) {
  if (!previous) return null;
  const changed: string[] = [];
  if (current.severity !== previous.severity) changed.push("severity");
  if (current.sla_minutes !== previous.sla_minutes) changed.push("SLA");
  if (JSON.stringify(current.pathway) !== JSON.stringify(previous.pathway)) {
    changed.push("pathway");
  }
  if (JSON.stringify(current.condition) !== JSON.stringify(previous.condition)) {
    changed.push("conditions");
  }
  if (current.hot !== previous.hot) changed.push("hot");
  return changed;
}

interface Props {
  ruleKey: string;
}

/** rule_versions is append-only server-side, so this is a straight render of an
 * already-immutable audit trail (services/rules.py::list_rule_versions). */
export function RuleVersionHistory({ ruleKey }: Props) {
  const { data: versions, isLoading } = useQuery({
    queryKey: ["rule-versions", ruleKey],
    queryFn: () => getRuleVersions(ruleKey),
  });

  if (isLoading) return <p>Loading version history…</p>;
  if (!versions || versions.length === 0) return null;

  return (
    <section className="rule-version-history">
      <h3>Version history</h3>
      <ol>
        {versions.map((version, i) => {
          const previous = versions[i + 1];
          const changed = changedFields(version, previous);
          return (
            <li key={version.id}>
              <strong>v{version.version}</strong> — {new Date(version.effective_from).toLocaleString()}
              {" · "}
              {version.severity} severity, {version.sla_minutes}m SLA, pathway:{" "}
              {version.pathway.join(" → ") || "none"}
              {version.hot && " · hot (in-call)"}
              {changed && changed.length > 0 && (
                <span className="version-diff"> — changed: {changed.join(", ")}</span>
              )}
              {changed && changed.length === 0 && <span className="version-diff"> — no change</span>}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
