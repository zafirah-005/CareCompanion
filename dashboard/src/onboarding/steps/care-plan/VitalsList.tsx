import { VITAL_OPTIONS } from "../../constants";
import type { VitalsDraft } from "../../draftTypes";
import { newLocalId } from "../../draftTypes";

interface Props {
  rows: VitalsDraft[];
  onChange: (rows: VitalsDraft[]) => void;
}

export function VitalsList({ rows, onChange }: Props) {
  const addRow = () => {
    const first = VITAL_OPTIONS[0];
    onChange([
      ...rows,
      { localId: newLocalId(), vital: first.value, unit: first.unit, min: "", max: "", saved: false },
    ]);
  };

  const updateRow = (localId: string, patch: Partial<VitalsDraft>) =>
    onChange(rows.map((r) => (r.localId === localId ? { ...r, ...patch } : r)));

  const removeRow = (localId: string) => onChange(rows.filter((r) => r.localId !== localId));

  return (
    <fieldset className="care-plan-section">
      <legend>Vitals to monitor</legend>
      {rows.map((row) => (
        <div className="care-plan-row" key={row.localId}>
          {row.saved && <span className="saved-badge">Saved</span>}
          <label>
            Vital
            <select
              value={row.vital}
              disabled={row.saved}
              onChange={(e) => {
                const option = VITAL_OPTIONS.find((v) => v.value === e.target.value);
                updateRow(row.localId, { vital: e.target.value, unit: option?.unit ?? row.unit });
              }}
            >
              {VITAL_OPTIONS.map((v) => (
                <option key={v.value} value={v.value}>
                  {v.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Unit
            <input
              value={row.unit}
              disabled={row.saved}
              onChange={(e) => updateRow(row.localId, { unit: e.target.value })}
            />
          </label>
          <label>
            Plausible min
            <input
              type="number"
              value={row.min}
              disabled={row.saved}
              onChange={(e) => updateRow(row.localId, { min: e.target.value })}
            />
          </label>
          <label>
            Plausible max
            <input
              type="number"
              value={row.max}
              disabled={row.saved}
              onChange={(e) => updateRow(row.localId, { max: e.target.value })}
            />
          </label>
          {!row.saved && (
            <button type="button" onClick={() => removeRow(row.localId)}>
              Remove
            </button>
          )}
        </div>
      ))}
      <button type="button" onClick={addRow}>
        + Add vital
      </button>
    </fieldset>
  );
}
