import type { VitalReadingRead } from "../../api/types";

interface Props {
  vitals: VitalReadingRead[];
}

/** Pure presentational — a missing reading is shown as its capture state
 * (refused / not_captured), never silently dropped or treated as normal
 * (VT-05/CI-04, CLAUDE.md). No fetching of its own. */
export function VitalsSection({ vitals }: Props) {
  if (vitals.length === 0) {
    return <p>No vitals recorded.</p>;
  }

  const byVital = new Map<string, VitalReadingRead[]>();
  for (const reading of vitals) {
    const list = byVital.get(reading.vital) ?? [];
    list.push(reading);
    byVital.set(reading.vital, list);
  }

  return (
    <div className="vitals-section">
      {[...byVital.entries()].map(([vital, readings]) => (
        <div key={vital}>
          <h4>{vital}</h4>
          <ul>
            {readings.map((reading) => (
              <li key={reading.id}>
                {new Date(reading.reported_at).toLocaleString()} —{" "}
                {reading.capture === "value"
                  ? `${reading.value}${reading.confirmed_by_readback ? " (confirmed)" : ""}`
                  : reading.capture}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}
