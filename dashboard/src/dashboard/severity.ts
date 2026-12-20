import type { AlertSeverity } from "../api/types";

/** Mirrors services/dashboard.py's _SEVERITY_RANK ordering (critical > high >
 * medium > info) — display-only ordering of severities the rules engine
 * already assigned at trigger time. Never a new clinical decision (CLAUDE.md,
 * plan §5): this module has no I/O, no clock and no thresholds. */
const RANK: Record<AlertSeverity, number> = {
  critical: 3,
  high: 2,
  medium: 1,
  info: 0,
};

export function severityRank(severity: AlertSeverity): number {
  return RANK[severity];
}

/** CSS class carrying both the colour token and the shape (::before glyph,
 * left-border width) for this severity — see styles.css. */
export function severityClassName(severity: AlertSeverity): string {
  return `severity-${severity}`;
}

const LABELS: Record<AlertSeverity, string> = {
  critical: "Critical",
  high: "High",
  medium: "Medium",
  info: "Info",
};

export function severityLabel(severity: AlertSeverity): string {
  return LABELS[severity];
}
