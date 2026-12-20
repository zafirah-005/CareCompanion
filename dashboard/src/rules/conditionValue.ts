import type {
  CaptureState,
  ConditionOp,
  ConditionRow,
  ConditionSet,
  FactValueKind,
  SymptomTrend,
} from "../api/types";

/**
 * Which operators the flat form offers per fact value_kind, and what value
 * widget/options to show. Mirrors ConditionRow._ordering_ops_need_numbers
 * (care_api/schemas/rules.py:65-74) client-side for immediate feedback — the
 * server remains the source of truth and still rejects an invalid combination.
 */
const ORDERING_OPS: ConditionOp[] = ["lt", "lte", "gt", "gte"];

export const CAPTURE_STATE_VALUES: CaptureState[] = ["value", "refused", "not_captured"];
export const SYMPTOM_TREND_VALUES: SymptomTrend[] = [
  "improved",
  "unchanged",
  "worsened",
  "new",
  "unknown",
];

export function opsForValueKind(valueKind: FactValueKind): ConditionOp[] {
  switch (valueKind) {
    case "number":
      return ["eq", "ne", "lt", "lte", "gt", "gte", "in"];
    case "capture_state":
    case "trend":
      return ["eq", "ne", "in"];
    case "bool":
      return ["eq", "ne"];
  }
}

export function enumValuesForValueKind(valueKind: FactValueKind): string[] | null {
  switch (valueKind) {
    case "capture_state":
      return CAPTURE_STATE_VALUES;
    case "trend":
      return SYMPTOM_TREND_VALUES;
    default:
      return null;
  }
}

/** Inverse of care_api ConditionSet.to_condition_dict() — decodes a saved rule
 * version's engine-shaped condition tree back into the flat form, for pre-filling
 * the builder when editing an existing rule. Returns null for any shape the flat
 * form itself couldn't have produced (e.g. a nested tree authored outside this
 * UI) — the builder then starts empty rather than misrepresenting it. */
export function decodeConditionSet(condition: Record<string, unknown>): ConditionSet | null {
  function decodeRow(node: Record<string, unknown>): ConditionRow | null {
    if (node.kind === "not") {
      const inner = decodeRow(node.condition as Record<string, unknown>);
      if (!inner || inner.negate) return null;
      return { ...inner, negate: true };
    }
    if (node.kind === "comparison") {
      return {
        fact: node.fact as string,
        op: node.op as ConditionOp,
        value: node.value as ConditionRow["value"],
        negate: false,
      };
    }
    return null;
  }

  if (condition.kind === "comparison" || condition.kind === "not") {
    const row = decodeRow(condition);
    return row ? { join: "all_of", rows: [row] } : null;
  }
  if (condition.kind === "all_of" || condition.kind === "any_of") {
    const nodes = (condition.conditions as Record<string, unknown>[] | undefined) ?? [];
    const rows = nodes.map(decodeRow);
    if (rows.some((r) => r === null)) return null;
    return { join: condition.kind, rows: rows as ConditionRow[] };
  }
  return null;
}

/** Returns an error message, or null if the op/value combination is valid. */
export function validateConditionValue(
  op: ConditionOp,
  value: number | string | boolean | string[],
): string | null {
  if (ORDERING_OPS.includes(op) && typeof value !== "number") {
    return `"${op}" requires a numeric value`;
  }
  if (op === "in" && !Array.isArray(value)) {
    return `"in" requires a list of values`;
  }
  return null;
}
