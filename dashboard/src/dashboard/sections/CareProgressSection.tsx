import { useQuery } from "@tanstack/react-query";

import { getPatientProgress } from "../../api/dashboard";
import { trendArrow, trendClassName } from "../progressTrend";

interface Props {
  patientId: string;
}

/** The 7-day trend view and 30-day recovery journey (PR-01). Its own query
 * (GET /dashboard/patients/{id}/progress) rather than part of the composed
 * patient-detail payload — a 30-day time series is a different shape and
 * only needed when this tab is actually open. Renders the trend numbers the
 * server already computed (reporting.trends.compute_trend) verbatim — never
 * re-derives them client-side. */
export function CareProgressSection({ patientId }: Props) {
  const { data, isLoading } = useQuery({
    queryKey: ["dashboard", "patient", patientId, "progress"],
    queryFn: () => getPatientProgress(patientId, 30),
  });

  if (isLoading || !data) {
    return <p>Loading care progress…</p>;
  }

  if (data.daily.length === 0) {
    return <p>No Care Progress score has been computed for this patient yet.</p>;
  }

  const trend7d = data.trend_7d === null ? null : Number(data.trend_7d);
  const trend30d = data.trend_30d === null ? null : Number(data.trend_30d);

  return (
    <div className="care-progress">
      <dl className="recap">
        <dt>Latest score</dt>
        <dd>{data.latest_score ?? "—"}</dd>
        <dt>7-day trend</dt>
        <dd className={trendClassName(trend7d)}>
          {trendArrow(trend7d)} {data.trend_7d ?? "not enough data yet"}
        </dd>
        <dt>30-day trend</dt>
        <dd className={trendClassName(trend30d)}>
          {trendArrow(trend30d)} {data.trend_30d ?? "not enough data yet"}
        </dd>
      </dl>

      <h4>30-day recovery journey</h4>
      <table className="progress-table">
        <thead>
          <tr>
            <th>Date</th>
            <th>Score</th>
          </tr>
        </thead>
        <tbody>
          {data.daily.map((row) => (
            <tr key={row.on_date}>
              <td>{new Date(row.on_date).toLocaleDateString()}</td>
              <td>{row.score}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
