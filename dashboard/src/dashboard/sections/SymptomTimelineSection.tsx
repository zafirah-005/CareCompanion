import type { SymptomReportRead } from "../../api/types";

interface Props {
  symptoms: SymptomReportRead[];
}

/** Plain inline SVG sparkline of reported severity over time, grouped by
 * symptom — no charting library added (plan §4: "no new dependencies"),
 * sufficient at this data volume. Pure presentational; no fetching. */
export function SymptomTimelineSection({ symptoms }: Props) {
  if (symptoms.length === 0) {
    return <p>No symptom reports yet.</p>;
  }

  const bySymptom = new Map<string, SymptomReportRead[]>();
  for (const report of symptoms) {
    const list = bySymptom.get(report.symptom) ?? [];
    list.push(report);
    bySymptom.set(report.symptom, list);
  }

  return (
    <div className="symptom-timeline">
      {[...bySymptom.entries()].map(([symptom, reports]) => (
        <div className="symptom-timeline-row" key={symptom}>
          <h4>{symptom}</h4>
          <SymptomSparkline reports={reports} />
          <ul>
            {reports.map((report) => (
              <li key={report.id}>
                {new Date(report.reported_on).toLocaleDateString()} —{" "}
                {report.capture === "value"
                  ? `severity ${report.severity ?? "?"}, ${report.trend}`
                  : report.capture}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

function SymptomSparkline({ reports }: { reports: SymptomReportRead[] }) {
  const width = 200;
  const height = 32;
  const values = reports.map((report) =>
    report.capture === "value" && report.severity !== null ? report.severity : null,
  );
  const known = values.filter((value): value is number => value !== null);
  if (known.length === 0) {
    return null;
  }
  const max = Math.max(...known, 1);
  const step = values.length > 1 ? width / (values.length - 1) : 0;
  const points = values
    .map((value, i) => (value === null ? null : `${i * step},${height - (value / max) * height}`))
    .filter((point): point is string => point !== null)
    .join(" ");

  return (
    <svg width={width} height={height} role="img" aria-label={`${reports[0]?.symptom ?? ""} severity over time`}>
      <polyline points={points} fill="none" stroke="var(--accent)" strokeWidth={2} />
    </svg>
  );
}
