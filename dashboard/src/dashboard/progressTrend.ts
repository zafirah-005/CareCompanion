/**
 * Labels an already-computed Care Progress trend delta
 * (services/dashboard.py's `trend_7d`/`trend_30d`, itself
 * `reporting.trends.compute_trend`'s output) for display.
 *
 * Mirrors `reporting.trends._STABLE_EPSILON` (a swing of 1 point or less is
 * "stable", not noise-driven flip-flopping) — display-only labelling of a
 * number the server already computed, never a new clinical decision
 * (CLAUDE.md; same footing as severity.ts's ordering).
 */
const STABLE_EPSILON = 1;

export type TrendDirection = "improving" | "declining" | "stable";

export function trendDirection(delta: number | null): TrendDirection | null {
  if (delta === null) return null;
  if (Math.abs(delta) <= STABLE_EPSILON) return "stable";
  return delta > 0 ? "improving" : "declining";
}

export function trendClassName(delta: number | null): string {
  const direction = trendDirection(delta);
  return direction ? `trend-${direction}` : "";
}

export function trendArrow(delta: number | null): string {
  const direction = trendDirection(delta);
  if (direction === "improving") return "▲";
  if (direction === "declining") return "▼";
  if (direction === "stable") return "→";
  return "—";
}
