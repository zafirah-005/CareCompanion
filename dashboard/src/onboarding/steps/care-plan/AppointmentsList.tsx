import { APPOINTMENT_KIND_LABELS } from "../../constants";
import type { AppointmentDraft } from "../../draftTypes";
import { newLocalId } from "../../draftTypes";

interface Props {
  rows: AppointmentDraft[];
  onChange: (rows: AppointmentDraft[]) => void;
}

export function AppointmentsList({ rows, onChange }: Props) {
  const addRow = () =>
    onChange([
      ...rows,
      {
        localId: newLocalId(),
        kind: "doctor",
        scheduledFor: "",
        location: "",
        preparation: "",
        saved: false,
      },
    ]);

  const updateRow = (localId: string, patch: Partial<AppointmentDraft>) =>
    onChange(rows.map((r) => (r.localId === localId ? { ...r, ...patch } : r)));

  const removeRow = (localId: string) => onChange(rows.filter((r) => r.localId !== localId));

  return (
    <fieldset className="care-plan-section">
      <legend>Appointments</legend>
      {rows.map((row) => (
        <div className="care-plan-row" key={row.localId}>
          {row.saved && <span className="saved-badge">Saved</span>}
          <label>
            Kind
            <select
              value={row.kind}
              disabled={row.saved}
              onChange={(e) =>
                updateRow(row.localId, { kind: e.target.value as AppointmentDraft["kind"] })
              }
            >
              {Object.entries(APPOINTMENT_KIND_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Date &amp; time
            <input
              type="datetime-local"
              value={row.scheduledFor}
              disabled={row.saved}
              onChange={(e) => updateRow(row.localId, { scheduledFor: e.target.value })}
            />
          </label>
          <label>
            Location
            <input
              value={row.location}
              disabled={row.saved}
              onChange={(e) => updateRow(row.localId, { location: e.target.value })}
            />
          </label>
          <label>
            Preparation notes
            <input
              placeholder="fasting, bring reports, …"
              value={row.preparation}
              disabled={row.saved}
              onChange={(e) => updateRow(row.localId, { preparation: e.target.value })}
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
        + Add appointment
      </button>
    </fieldset>
  );
}
