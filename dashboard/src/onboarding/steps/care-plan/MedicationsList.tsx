import type { MedicationDraft } from "../../draftTypes";
import { newLocalId } from "../../draftTypes";
import { TimesOfDayEditor } from "./TimesOfDayEditor";

interface Props {
  rows: MedicationDraft[];
  onChange: (rows: MedicationDraft[]) => void;
}

export function MedicationsList({ rows, onChange }: Props) {
  const addRow = () =>
    onChange([
      ...rows,
      {
        localId: newLocalId(),
        name: "",
        form: "",
        quantity: "",
        timesOfDay: ["08:00"],
        effectiveFrom: new Date().toISOString().slice(0, 10),
        saved: false,
      },
    ]);

  const updateRow = (localId: string, patch: Partial<MedicationDraft>) =>
    onChange(rows.map((r) => (r.localId === localId ? { ...r, ...patch } : r)));

  const removeRow = (localId: string) => onChange(rows.filter((r) => r.localId !== localId));

  return (
    <fieldset className="care-plan-section">
      <legend>Medications</legend>
      {rows.map((row) => (
        <div className="care-plan-row" key={row.localId}>
          {row.saved && <span className="saved-badge">Saved</span>}
          <label>
            Name
            <input
              value={row.name}
              disabled={row.saved}
              onChange={(e) => updateRow(row.localId, { name: e.target.value })}
            />
          </label>
          <label>
            Form
            <input
              placeholder="tablet, syrup, …"
              value={row.form}
              disabled={row.saved}
              onChange={(e) => updateRow(row.localId, { form: e.target.value })}
            />
          </label>
          <label>
            Dose
            <input
              placeholder="1 tablet, 5 ml, …"
              value={row.quantity}
              disabled={row.saved}
              onChange={(e) => updateRow(row.localId, { quantity: e.target.value })}
            />
          </label>
          <label>
            Starting from
            <input
              type="date"
              value={row.effectiveFrom}
              disabled={row.saved}
              onChange={(e) => updateRow(row.localId, { effectiveFrom: e.target.value })}
            />
          </label>
          <label>
            Times of day
            {row.saved ? (
              <span>{row.timesOfDay.join(", ")}</span>
            ) : (
              <TimesOfDayEditor
                value={row.timesOfDay}
                onChange={(timesOfDay) => updateRow(row.localId, { timesOfDay })}
              />
            )}
          </label>
          {!row.saved && (
            <button type="button" onClick={() => removeRow(row.localId)}>
              Remove
            </button>
          )}
        </div>
      ))}
      <button type="button" onClick={addRow}>
        + Add medication
      </button>
    </fieldset>
  );
}
