import type { AdherenceRead } from "../../api/types";

interface Props {
  adherence: AdherenceRead;
}

/** Pure presentational. `adherence_ratio === null` means there is no active
 * programme to compute it against yet — never rendered as a misleading 0%
 * (mirrors AdherenceResult's own None-iff-nothing-to-compute convention). */
export function AdherenceSection({ adherence }: Props) {
  if (adherence.adherence_ratio === null && adherence.scheduled === 0) {
    return <p>No active care programme to compute adherence against yet.</p>;
  }

  const percentage =
    adherence.adherence_ratio !== null
      ? `${Math.round(Number(adherence.adherence_ratio) * 100)}%`
      : "—";

  return (
    <dl className="recap">
      <dt>Adherence</dt>
      <dd>{percentage}</dd>
      <dt>Scheduled</dt>
      <dd>{adherence.scheduled}</dd>
      <dt>Taken</dt>
      <dd>{adherence.taken}</dd>
      <dt>Missed</dt>
      <dd>{adherence.missed}</dd>
      <dt>Pending</dt>
      <dd>{adherence.pending}</dd>
      <dt>Deferred</dt>
      <dd>{adherence.deferred}</dd>
    </dl>
  );
}
