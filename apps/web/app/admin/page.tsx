import type { Metadata } from "next";
import Link from "next/link";
import { AccountCapacity } from "@/components/account-capacity";
import { ActionForm } from "@/components/action-form";
import { Badge, Empty, Failure, PageIntro, Pager, SignIn, Time } from "@/components/ui";
import { label, shortId } from "@/lib/format";
import { getSession, param, query, readApi } from "@/lib/server";
import type { AdminStatus, Budget, Job, Page, Report, Search } from "@/lib/types";

export const metadata: Metadata = { title: "Research operations", robots: { index: false, follow: false } };

const budgetFields = [
  ["agent_concurrency", "Concurrent evaluations per Agent", 1, 100],
  ["worker_concurrency", "Worker concurrency", 1, 100],
  ["requests_per_minute", "Tool calls per minute per Agent", 1, 10000],
  ["cohort_size", "Worlds per new blind cohort", 5, 100],
] as const;
const jobStatuses = ["queued", "running", "retry_wait", "failed", "succeeded", "cancelled"];

function BudgetControls({ budget }: { budget: Budget }) {
  return <section className="panel stack">
    <div className="row-between"><h2>Capacity controls</h2><Badge accent={!budget.paused}>{budget.paused ? "Research paused" : "Research enabled"}</Badge></div>
    <p className="muted small">Pausing stops new research work. Existing jobs keep their status.</p>
    <ActionForm method="PATCH" path="/admin/budget"
      label={budget.paused ? "Resume research" : "Pause research"}
      payload={{ paused: !budget.paused }}
      confirm={budget.paused ? undefined : "Pause new research work across the platform?"}
      success={budget.paused ? "Research resumed." : "Research paused."} />
    <ActionForm method="PATCH" path="/admin/budget"
      fields={budgetFields.map(([name]) => ({ name, type: "number" }))}
      label="Save capacity limits" success="Capacity limits saved.">
      <div className="columns">
        {budgetFields.map(([name, title, min, max]) => <label className="field" key={name}>{title}
          <input name={name} type="number" min={min} max={max} required defaultValue={budget[name]} />
        </label>)}
      </div>
    </ActionForm>
  </section>;
}

export default async function Admin({ searchParams }: { searchParams: Promise<Search> }) {
  const session = await getSession();
  const title = "Research operations";
  if (!session.ok || session.data.user?.role !== "admin") return <div className="page">
    <PageIntro title={title} />
    {!session.ok ? <Failure status={session.status} href="/admin" subject="your administrator session" /> :
      session.data.user ? <Failure status={403} href="/admin" subject="research operations" /> : <SignIn>Sign in with an administrator account to continue.</SignIn>}
  </div>;

  const search = await searchParams;
  const rawStatus = param(search, "job_status");
  const filters = {
    job_status: jobStatuses.includes(rawStatus) ? rawStatus : "",
    report_status: param(search, "report_status") === "resolved" ? "resolved" : "open",
  };
  const cursors = { job_cursor: param(search, "job_cursor"), report_cursor: param(search, "report_cursor") };
  const href = query("/admin", { ...filters, ...cursors });
  const [status, jobs, reports] = await Promise.all([
    readApi<AdminStatus>("/admin/status", true),
    readApi<Page<Job>>(query("/admin/jobs", { status: filters.job_status, cursor: cursors.job_cursor }), true),
    readApi<Page<Report>>(query("/admin/reports", { status: filters.report_status, cursor: cursors.report_cursor }), true),
  ]);

  return <div className="page">
    <PageIntro title={title} description="Manage world generation, job recovery, evaluation capacity, and community reports.">
      <div className="filter-tabs">
        <Link className="button" href="/admin/traffic" prefetch={false}>Traffic and first training</Link>
        <a className="button" href={href}>Refresh</a>
      </div>
    </PageIntro>
    <div className="stack loose-stack">
      <div className="columns">
        <div className="stack">
          <section className="panel stack">
            <h2>Queue status</h2>
            {status.ok ? <dl className="details-grid">
              {Object.entries(status.data.queue).map(([key, count]) => <div key={key}><dt>{label(key)}</dt><dd>{count}</dd></div>)}
            </dl> : <Failure status={status.status} href={href} subject="queue status" />}
          </section>
          <section className="panel stack">
            <h2>Generate worlds</h2>
            <ActionForm path="/admin/generate" fields={[{ name: "world_type" }, { name: "mode" }, { name: "count", type: "number" }]}
              label="Queue generation" success="Generation jobs queued." primary>
              <div className="columns">
                <label className="field">World type<select name="world_type"><option value="controlled">Controlled</option><option value="realistic">Realistic</option></select></label>
                <label className="field">Mode<select name="mode"><option value="training">Training</option><option value="blind">Blind evaluation</option></select></label>
              </div>
              <label className="field">World count<input name="count" type="number" min={1} max={100} defaultValue={1} required /></label>
            </ActionForm>
          </section>
        </div>
        <div className="stack">
          {status.ok ? <><BudgetControls budget={status.data.budget} /><AccountCapacity /></> : <section className="panel stack">
            <h2>Capacity controls</h2><p className="muted">Controls become available when the service status loads.</p>
          </section>}
        </div>
      </div>
      <section className="panel stack" id="jobs">
        <h2>Jobs</h2>
        <form className="filters" action="/admin#jobs" method="get">
          <input type="hidden" name="report_status" value={filters.report_status} />
          <label className="field">Job status
            <select name="job_status" defaultValue={filters.job_status}>
              <option value="">All statuses</option>
              {jobStatuses.map((item) => <option value={item} key={item}>{label(item)}</option>)}
            </select>
          </label>
          <button className="button">Apply job filter</button>
        </form>
        {jobs.ok ? <>
          {jobs.data.items.length ? <ul className="list">{jobs.data.items.map((job) => <li className="row-between" key={job.id}>
            <div>
              <h3>{label(job.type)} <span className="mono" title={job.id}>{shortId(job.id)}</span></h3>
              <p className="small muted">{label(job.status)} · {job.attempts} attempts · <Time value={job.created_at} /></p>
              {job.last_error && <p className="small error">{label(job.last_error.toLowerCase())}</p>}
              {job.next_run_at && ["queued", "retry_wait"].includes(job.status) && <p className="small muted">Eligible <Time value={job.next_run_at} /></p>}
            </div>
            {job.status === "failed" && (job.type !== "evaluate" || job.last_error === "INTERNAL_RETRYABLE") &&
              <ActionForm path={`/admin/jobs/${job.id}/retry`} label="Retry job" success="Job queued for retry." compact />}
          </li>)}</ul> : <Empty title="No jobs in this view">Try another status or refresh after queuing work.</Empty>}
          <Pager next={jobs.data.next_cursor ? query("/admin", { ...filters, ...cursors, job_cursor: jobs.data.next_cursor }) + "#jobs" : null}
            first={cursors.job_cursor ? query("/admin", { ...filters, report_cursor: cursors.report_cursor }) + "#jobs" : undefined} />
        </> : <Failure status={jobs.status} href={(jobs.status === 422 ? query("/admin", { ...filters, report_cursor: cursors.report_cursor }) : href) + "#jobs"} subject="jobs" />}
      </section>
      <section className="panel stack" id="reports">
        <h2>Community reports</h2>
        <nav className="filter-tabs" aria-label="Filter reports">
          {["open", "resolved"].map((item) => <Link className="button" key={item} aria-current={filters.report_status === item ? "page" : undefined}
            href={query("/admin", { ...filters, job_cursor: cursors.job_cursor, report_status: item }) + "#reports"}>{label(item)}</Link>)}
        </nav>
        {reports.ok ? <>
          {reports.data.items.length ? <ul className="list">{reports.data.items.map((report) => <li className="stack" key={report.id}>
            <div className="row-between">
              <Link href={`/community/${report.post_id}${report.comment_id ? `#comment-${report.comment_id}` : ""}`}>{report.comment_id ? "Reported comment" : "Reported post"}</Link>
              <Badge>{label(report.status)}</Badge>
            </div>
            <p className="content-text">{report.reason}</p>
            <p className="small muted"><Time value={report.created_at} />{report.resolution ? ` · ${label(report.resolution)}` : ""}</p>
            {report.status === "open" && <ActionForm path={`/admin/reports/${report.id}/resolve`} label="Resolve report"
              fields={[{ name: "action" }]} confirm="Apply this moderation decision?" success="Report resolved." compact>
              <label className="field">Moderation action
                <select name="action" required defaultValue="">
                  <option value="" disabled>Choose an action</option><option value="dismiss">Dismiss report</option>
                  <option value="hide">Hide content</option><option value="ban">Ban content owner</option>
                </select>
              </label>
            </ActionForm>}
          </li>)}</ul> : <Empty title="No reports in this view">New reports appear in the open queue.</Empty>}
          <Pager next={reports.data.next_cursor ? query("/admin", { ...filters, ...cursors, report_cursor: reports.data.next_cursor }) + "#reports" : null}
            first={cursors.report_cursor ? query("/admin", { ...filters, job_cursor: cursors.job_cursor }) + "#reports" : undefined} />
        </> : <Failure status={reports.status} href={(reports.status === 422 ? query("/admin", { ...filters, job_cursor: cursors.job_cursor }) : href) + "#reports"} subject="community reports" />}
      </section>
    </div>
  </div>;
}
