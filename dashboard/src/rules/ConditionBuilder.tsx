import { useEffect, useState } from "react";

import type { ConditionOp, ConditionRow, ConditionSet, FactCatalogEntry, FactValueKind } from "../api/types";
import { enumValuesForValueKind, opsForValueKind, validateConditionValue } from "./conditionValue";

let nextLocalId = 0;
function newLocalId(): string {
  nextLocalId += 1;
  return `cond-${nextLocalId}`;
}

interface DraftRow {
  localId: string;
  fact: string;
  op: ConditionOp;
  negate: boolean;
  /** number kind, single-value ops */
  numberValue: string;
  /** capture_state/trend/bool, single-value ops */
  singleValue: string;
  /** any kind, op === "in" */
  multiValues: string[];
}

function firstFact(catalog: FactCatalogEntry[]): FactCatalogEntry | undefined {
  return catalog.find((f) => f.available) ?? catalog[0];
}

function valueKindOf(catalog: FactCatalogEntry[], fact: string): FactValueKind {
  return catalog.find((f) => f.path === fact)?.value_kind ?? "number";
}

function draftRow(catalog: FactCatalogEntry[]): DraftRow {
  const entry = firstFact(catalog);
  const valueKind = entry?.value_kind ?? "number";
  const enumValues = enumValuesForValueKind(valueKind);
  return {
    localId: newLocalId(),
    fact: entry?.path ?? "",
    op: opsForValueKind(valueKind)[0],
    negate: false,
    numberValue: "",
    singleValue: enumValues ? enumValues[0] : "true",
    multiValues: [],
  };
}

/** Converts one draft row to the wire ConditionRow, or an error message. */
function toConditionRow(
  row: DraftRow,
  valueKind: FactValueKind,
): { row: ConditionRow } | { error: string } {
  let value: ConditionRow["value"];
  if (row.op === "in") {
    if (row.multiValues.length === 0) {
      return { error: `${row.fact}: pick at least one value for "in"` };
    }
    // care_api's ConditionRow.value only allows list[str] for "in" — even against a
    // numeric fact — so multi-values are sent as strings, never converted to numbers.
    value = row.multiValues;
  } else if (valueKind === "number") {
    if (row.numberValue.trim() === "") {
      return { error: `${row.fact}: enter a value` };
    }
    value = Number(row.numberValue);
  } else if (valueKind === "bool") {
    value = row.singleValue === "true";
  } else {
    value = row.singleValue;
  }

  const validationError = validateConditionValue(row.op, value);
  if (validationError) {
    return { error: `${row.fact}: ${validationError}` };
  }
  return { row: { fact: row.fact, op: row.op, value, negate: row.negate } };
}

/** Converts a saved ConditionSet back into draft rows for editing — the inverse of
 * toConditionRow. Only needed when opening an existing rule's builder pre-filled. */
function draftRowsFromConditionSet(conditions: ConditionSet, catalog: FactCatalogEntry[]): DraftRow[] {
  return conditions.rows.map((row) => {
    const valueKind = valueKindOf(catalog, row.fact);
    const base: DraftRow = {
      localId: newLocalId(),
      fact: row.fact,
      op: row.op,
      negate: row.negate,
      numberValue: "",
      singleValue: "",
      multiValues: [],
    };
    if (row.op === "in") {
      base.multiValues = (Array.isArray(row.value) ? row.value : [row.value]).map(String);
    } else if (valueKind === "number") {
      base.numberValue = String(row.value);
    } else {
      base.singleValue = String(row.value);
    }
    return base;
  });
}

interface Props {
  catalog: FactCatalogEntry[];
  /** Pre-fill the builder from an existing rule version's saved conditions. */
  initial?: ConditionSet;
  /** Called with the current, fully-valid ConditionSet, or null while incomplete/invalid. */
  onChange: (conditions: ConditionSet | null) => void;
}

export function ConditionBuilder({ catalog, initial, onChange }: Props) {
  const [join, setJoin] = useState<"all_of" | "any_of">(initial?.join ?? "all_of");
  const [rows, setRows] = useState<DraftRow[]>(() =>
    initial ? draftRowsFromConditionSet(initial, catalog) : [draftRow(catalog)],
  );

  useEffect(() => {
    if (rows.length === 0) {
      onChange(null);
      return;
    }
    const converted: ConditionRow[] = [];
    for (const row of rows) {
      const valueKind = valueKindOf(catalog, row.fact);
      const result = toConditionRow(row, valueKind);
      if ("error" in result) {
        onChange(null);
        return;
      }
      converted.push(result.row);
    }
    onChange({ join, rows: converted });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [join, rows, catalog]);

  const updateRow = (localId: string, patch: Partial<DraftRow>) =>
    setRows((current) => current.map((r) => (r.localId === localId ? { ...r, ...patch } : r)));

  const addRow = () => setRows((current) => [...current, draftRow(catalog)]);
  const removeRow = (localId: string) =>
    setRows((current) => current.filter((r) => r.localId !== localId));

  const onFactChange = (localId: string, fact: string) => {
    const valueKind = valueKindOf(catalog, fact);
    const enumValues = enumValuesForValueKind(valueKind);
    updateRow(localId, {
      fact,
      op: opsForValueKind(valueKind)[0],
      numberValue: "",
      singleValue: enumValues ? enumValues[0] : "true",
      multiValues: [],
    });
  };

  const groups = Array.from(new Set(catalog.map((f) => f.group)));

  return (
    <fieldset className="condition-builder">
      <legend>Conditions</legend>
      <label>
        Match
        <select value={join} onChange={(e) => setJoin(e.target.value as "all_of" | "any_of")}>
          <option value="all_of">all of these</option>
          <option value="any_of">any of these</option>
        </select>
      </label>

      {rows.map((row) => {
        const valueKind = valueKindOf(catalog, row.fact);
        const ops = opsForValueKind(valueKind);
        const enumValues = enumValuesForValueKind(valueKind);

        return (
          <div className="condition-row" key={row.localId}>
            <label>
              Fact
              <select value={row.fact} onChange={(e) => onFactChange(row.localId, e.target.value)}>
                {groups.map((group) => (
                  <optgroup key={group} label={group}>
                    {catalog
                      .filter((f) => f.group === group)
                      .map((f) => (
                        <option key={f.path} value={f.path} disabled={!f.available}>
                          {f.label}
                          {f.available ? "" : " (not available yet)"}
                        </option>
                      ))}
                  </optgroup>
                ))}
              </select>
            </label>

            <label>
              Operator
              <select
                value={row.op}
                onChange={(e) =>
                  updateRow(row.localId, { op: e.target.value as ConditionOp, multiValues: [] })
                }
              >
                {ops.map((op) => (
                  <option key={op} value={op}>
                    {op}
                  </option>
                ))}
              </select>
            </label>

            {row.op === "in" ? (
              enumValues ? (
                <fieldset className="value-checkboxes">
                  {enumValues.map((v) => (
                    <label key={v}>
                      <input
                        type="checkbox"
                        checked={row.multiValues.includes(v)}
                        onChange={(e) =>
                          updateRow(row.localId, {
                            multiValues: e.target.checked
                              ? [...row.multiValues, v]
                              : row.multiValues.filter((x) => x !== v),
                          })
                        }
                      />
                      {v}
                    </label>
                  ))}
                </fieldset>
              ) : (
                <label>
                  Values (comma-separated)
                  <input
                    value={row.multiValues.join(",")}
                    onChange={(e) =>
                      updateRow(row.localId, {
                        multiValues: e.target.value
                          .split(",")
                          .map((v) => v.trim())
                          .filter((v) => v.length > 0),
                      })
                    }
                  />
                </label>
              )
            ) : valueKind === "number" ? (
              <label>
                Value
                <input
                  type="number"
                  value={row.numberValue}
                  onChange={(e) => updateRow(row.localId, { numberValue: e.target.value })}
                />
              </label>
            ) : valueKind === "bool" ? (
              <label>
                Value
                <select
                  value={row.singleValue}
                  onChange={(e) => updateRow(row.localId, { singleValue: e.target.value })}
                >
                  <option value="true">true</option>
                  <option value="false">false</option>
                </select>
              </label>
            ) : (
              <label>
                Value
                <select
                  value={row.singleValue}
                  onChange={(e) => updateRow(row.localId, { singleValue: e.target.value })}
                >
                  {enumValues?.map((v) => (
                    <option key={v} value={v}>
                      {v}
                    </option>
                  ))}
                </select>
              </label>
            )}

            <label>
              <input
                type="checkbox"
                checked={row.negate}
                onChange={(e) => updateRow(row.localId, { negate: e.target.checked })}
              />
              NOT
            </label>

            {rows.length > 1 && (
              <button type="button" onClick={() => removeRow(row.localId)}>
                Remove
              </button>
            )}
          </div>
        );
      })}

      <button type="button" onClick={addRow}>
        + Add condition
      </button>
    </fieldset>
  );
}
