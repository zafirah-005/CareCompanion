import type { ActivityDraft } from "../../draftTypes";
import { newLocalId } from "../../draftTypes";
import { TimesOfDayEditor } from "./TimesOfDayEditor";

interface Props {
  label: string;
  notesPlaceholder: string;
  rows: ActivityDraft[];
  onChange: (rows: ActivityDraft[]) => void;
}

/** One shared editor for the four generic care_activities kinds (diet, hydration,
 * activity, physiotherapy) — care_plan.py leaves `target`'s shape generic
 * ("tightened to a component-specific model in the phase that implements that
 * component"), so this captures it as free-text notes rather than inventing
 * structure the backend doesn't expect yet. */
export function ActivityList({ label, notesPlaceholder, rows, onChange }: Props) {
  const addRow = () =>
    onChange([...rows, { localId: newLocalId(), notes: "", timesOfDay: [], saved: false }]);

  const updateRow = (localId: string, patch: Partial<ActivityDraft>) =>
    onChange(rows.map((r) => (r.localId === localId ? { ...r, ...patch } : r)));

  const removeRow = (localId: string) => onChange(rows.filter((r) => r.localId !== localId));

  return (
    <fieldset className="care-plan-section">
      <legend>{label}</legend>
      {rows.map((row) => (
        <div className="care-plan-row" key={row.localId}>
          {row.saved && <span className="saved-badge">Saved</span>}
          <label>
            Notes
            <input
              placeholder={notesPlaceholder}
              value={row.notes}
              disabled={row.saved}
              onChange={(e) => updateRow(row.localId, { notes: e.target.value })}
            />
          </label>
          <label>
            Times of day (optional)
            {row.saved ? (
              <span>{row.timesOfDay.join(", ") || "—"}</span>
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
        + Add {label.toLowerCase()} entry
      </button>
    </fieldset>
  );
}
