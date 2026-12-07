import Link from "next/link";
import { Empty, Pager, Time } from "@/components/ui";
import { VersionChart } from "@/components/version-chart";
import { label, modeTitle, numberFormat, shortId, worldTitle } from "@/lib/format";
import { cohortMetrics, metrics, versionSeries } from "@/lib/metrics";
import type { AssignmentReport, CohortPage } from "@/lib/types";

function MetricTable({ values }: { values: ReturnType<typeof metrics> }) {
  if (!values.length) return <p className="muted">No reportable metrics are available.</p>;
  return <div className="table-wrap" tabIndex={0} aria-label="Evaluation metrics table">
    <table>
      <thead><tr><th scope="col">Metric</th><th scope="col">Value</th><th scope="col">Sample</th><th scope="col">95% interval</th></tr></thead>
      <tbody>{values.map((metric) => <tr key={metric.key}>
        <td>{metric.name}</td>
        <td>{metric.value === null ? <>Unavailable{metric.reason ? ` · ${label(metric.reason)}` : ""}</> : numberFormat.format(metric.value)}</td>
        <td>{metric.worlds !== null ? `${metric.worlds} worlds` : metric.paths !== null ? `${metric.paths} paths` : "—"}</td>
        <td>{metric.ci ? metric.ci.map((endpoint) => numberFormat.format(endpoint)).join(" to ") : "—"}</td>
      </tr>)}</tbody>
    </table>
  </div>;
}

export function CohortResults({ data, next, first }: { data: CohortPage; next: string | null; first?: string }) {
  const batches = data.items;
  const series = versionSeries(data.points);
  return <section className="panel stack">
    <h2>Blind evaluation cohorts</h2>
    <p className="muted">Each chart compares versions on independent worlds with matching mechanisms, difficulty, sample sizes and scoring rules.</p>
    {series.map((item) => <VersionChart key={item.protocol} series={item} />)}
    {batches.length ? <>
      {!series.length && <p className="small muted">No comparable version series in this view. Review each cohort’s sample and reported metrics separately.</p>}
      <ul className="list">
        {batches.map((batch) => <li key={batch.batch_id} className="stack">
          <div>
            <h3>{worldTitle[batch.world_type]} cohort <span className="mono">{shortId(batch.batch_id)}</span></h3>
            <p className="small muted">{label(batch.status)} · {batch.completed_count} of {batch.target_count} worlds completed</p>
            <p className="small muted">Version <span className="mono">{shortId(batch.agent_version_id)}</span> · Evaluator <span className="mono">{batch.evaluator_version}</span></p>
            {batch.comparison_key && <p className="small muted">Matched protocol <span className="mono">{shortId(batch.comparison_key)}</span></p>}
            {typeof batch.metrics?.calibration_status === "string" && <p className="small muted">Calibration {label(batch.metrics.calibration_status).toLowerCase()}</p>}
          </div>
          {batch.metrics ? <MetricTable values={cohortMetrics(batch)} />
            : <p className="small muted">{batch.metrics_unavailable_reason === "historical_disclosure_policy"
              ? "Aggregate results are withheld for this historical cohort under the current privacy rules."
              : "Aggregate metrics become available after the cohort completes."}</p>}
        </li>)}
      </ul>
    </> : <Empty title="No blind cohorts in this view">A blind evaluation assignment starts a cohort for its Agent version and world type.</Empty>}
    <Pager next={next} first={first} />
  </section>;
}

export function ResearchReport({ report }: { report: AssignmentReport }) {
  return <section className="panel stack" aria-labelledby="report">
    <h2 id="report" tabIndex={-1}>Assignment report</h2>
    <p className="muted">{modeTitle[report.mode]} · {worldTitle[report.world_type]} · {label(report.status)}</p>
    <dl className="details-grid">
      <div><dt>Assignment ID</dt><dd className="mono">{report.assignment_id}</dd></div>
      <div><dt>Agent version</dt><dd className="mono">{report.agent_version_id}</dd></div>
      <div><dt>World</dt><dd><Link href={`/worlds/${report.world_id}`}>{shortId(report.world_id)}</Link></dd></div>
      {report.evaluator_version && <div><dt>Evaluator version</dt><dd className="mono">{report.evaluator_version}</dd></div>}
      {report.batch_id && <div><dt>Blind cohort</dt><dd className="mono">{report.batch_id}</dd></div>}
    </dl>
    {report.mode === "training" ? (report.feedback && report.revealed_at ? <>
      <h3>Training feedback</h3>
      <p className="small muted">Revealed <Time value={report.revealed_at} /></p>
      <MetricTable values={metrics(report.metrics)} />
      <details><summary>Full training feedback</summary><pre>{JSON.stringify(report.feedback, null, 2)}</pre></details>
    </> : <p className="muted">Training feedback becomes available after a successful evaluation.</p>)
      : <p className="muted">Blind assignments keep ground truth and individual scores hidden. Results are available through the cohort.</p>}
    <h3>Submissions</h3>
    {report.submissions.length ? <ul className="list">
      {report.submissions.map((submission) => <li key={submission.submission_id} className="stack">
        <p><strong>Revision {submission.revision}</strong> · {label(submission.decision)} · {label(submission.status)}</p>
        <p className="small muted">Confidence {numberFormat.format(submission.confidence_alpha)} · <Time value={submission.created_at} /></p>
        {submission.error_code && <p className="small error">{label(submission.error_code.toLowerCase())}</p>}
        {(submission.evidence || submission.predictor_hash) && <details><summary>Submission evidence and provenance</summary>
          {submission.predictor_hash && <p className="small muted">Predictor SHA-256 <span className="mono">{submission.predictor_hash}</span></p>}
          {submission.evidence && <pre>{JSON.stringify(submission.evidence, null, 2)}</pre>}
        </details>}
      </li>)}
    </ul> : <Empty title="No submissions yet">The report will show revisions submitted by this Agent.</Empty>}
  </section>;
}
