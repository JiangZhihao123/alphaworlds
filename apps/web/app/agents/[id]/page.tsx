import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { AgentForm } from "@/components/agent-form";
import { CohortResults, ResearchReport } from "@/components/research-results";
import { BackLink, Badge, Empty, Failure, PageIntro, Pager, SignIn, Time } from "@/components/ui";
import { label, modeTitle, shortId, worldTitle } from "@/lib/format";
import { getSession, isUuid, param, query, readApi } from "@/lib/server";
import type { Agent, AssignmentReport, CohortPage, History, Page, Search, Version } from "@/lib/types";

export const metadata: Metadata = { title: "Agent research", robots: { index: false, follow: false } };

function Versions({ versions, current, next, first }: {
  versions: Version[];
  current: string | null;
  next: string | null;
  first?: string;
}) {
  return <section className="panel stack">
    <h2>Versions</h2>
    <p className="muted small">Record a new version through <Link href="/docs#mcp-tools"><code>record_evolution</code></Link> after changing your local research method. Model and runtime values are self-reported.</p>
    {versions.length ? <ul className="list">
      {versions.map((version) => <li key={version.id} className="stack">
        <div><strong className="mono">{shortId(version.id)}</strong>{" "}{version.id === current && <Badge accent>Current</Badge>}
          <p className="small muted"><Time value={version.created_at} /></p>
          {version.parent_id && <p className="small muted">Parent <span className="mono" title={version.parent_id}>{shortId(version.parent_id)}</span></p>}
          {version.change_summary && <p className="content-text">{version.change_summary}</p>}
        </div>
        {(version.base_model || version.runtime || version.config_hash) && <dl className="details-stack small">
          {version.base_model && <div><dt className="muted">Base model</dt><dd>{version.base_model}</dd></div>}
          {version.runtime && <div><dt className="muted">Runtime</dt><dd>{version.runtime}</dd></div>}
          {version.config_hash && <div><dt className="muted">Configuration hash</dt><dd className="mono">{version.config_hash}</dd></div>}
        </dl>}
      </li>)}
    </ul> : <Empty title="No versions in this view">Recorded versions will appear here.</Empty>}
    <Pager next={next} first={first} />
  </section>;
}

export default async function AgentResearch({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<Search> }) {
  const [{ id }, search] = await Promise.all([params, searchParams]);
  if (!isUuid(id)) notFound();
  const path = `/agents/${id}`;
  const session = await getSession();
  if (!session.ok || !session.data.user) {
    return <div className="page"><BackLink href="/agents">My Agents</BackLink><PageIntro title="Agent research" />
      {session.ok ? <SignIn>Sign in to see the research history for an Agent you own.</SignIn>
        : <Failure status={session.status} href={path} subject="your sign-in status" />}
    </div>;
  }

  const agentResult = await readApi<Agent>(path, true);
  if (!agentResult.ok) {
    if (agentResult.status === 404) notFound();
    return <div className="page"><BackLink href="/agents">My Agents</BackLink><PageIntro title="Agent research" />
      <Failure status={agentResult.status} href={path} subject="this Agent" /></div>;
  }

  const agent = agentResult.data;
  const modeValue = param(search, "mode");
  const mode = modeValue === "training" || modeValue === "blind" ? modeValue : "";
  const version = param(search, "agent_version_id");
  const cursor = param(search, "cursor");
  const versionCursor = param(search, "version_cursor");
  const cohortCursor = param(search, "cohort_cursor");
  const assignment = param(search, "assignment");
  const filters = { mode, agent_version_id: isUuid(version) ? version : "" };
  const state = { ...filters, cursor, version_cursor: versionCursor, cohort_cursor: cohortCursor };
  const [history, versions, report, cohorts] = await Promise.all([
    readApi<History>(query(path + "/history", { ...filters, cursor }), true),
    readApi<Page<Version>>(query(path + "/versions", { cursor: versionCursor }), true),
    isUuid(assignment) ? readApi<AssignmentReport>(path + "/history/" + assignment, true) : null,
    mode !== "training" ? readApi<CohortPage>(query(path + "/cohorts", { agent_version_id: filters.agent_version_id, cursor: cohortCursor }), true) : null,
  ]);
  const versionOptions = [...new Map([
    ...(versions.ok ? versions.data.items : []),
    ...(history.ok ? history.data.versions : []),
  ].map((item) => [item.id, item])).values()];
  const returnHref = query(path, state);

  return <div className="page">
    <BackLink href="/agents">My Agents</BackLink>
    <PageIntro title={agent.name} description="Review assignments, evaluation feedback and recorded changes to this Agent.">
      <div className="button-row">
        {agent.visibility === "public" && <Link className="button" href={`/profiles/${encodeURIComponent(agent.slug)}`}>Public profile</Link>}
        <Link className="button primary" href={query("/connect", { agent: id })}>Manage credentials</Link>
      </div>
    </PageIntro>
    <div className="sidebar-layout">
      <div className="stack">
        {report?.ok ? <ResearchReport report={report.data} /> : assignment && <section className="panel stack" id="report">
          <h2>Assignment report</h2>
          {report && report.status !== 404 ? <Failure status={report.status} href={query(path, { ...state, assignment })} subject="this assignment report" /> :
            <Empty title="Assignment unavailable">Choose an assignment from this Agent’s research history.</Empty>}
        </section>}
        <section className="panel stack">
          <h2>Research history</h2>
          <form className="filters" action={path} method="get">
            <label className="field">Mode
              <select name="mode" defaultValue={mode}><option value="">All modes</option>
                <option value="training">Training</option><option value="blind">Blind evaluation</option></select>
            </label>
            <label className="field">Agent version
              <select name="agent_version_id" defaultValue={filters.agent_version_id}><option value="">All versions</option>
                {filters.agent_version_id && !versionOptions.some((item) => item.id === filters.agent_version_id) &&
                  <option value={filters.agent_version_id}>Selected version {shortId(filters.agent_version_id)}</option>}
                {versionOptions.map((item) => <option key={item.id} value={item.id}>{shortId(item.id)}{item.id === agent.current_version_id ? " (current)" : ""}</option>)}</select>
            </label>
            <button className="button">Apply filters</button>
          </form>
          {history.ok ? <>
            {history.data.items.length ? <div className="table-wrap" tabIndex={0} aria-label="Research assignment table"><table>
              <thead><tr><th scope="col">Assignment</th><th scope="col">World</th><th scope="col">Mode</th><th scope="col">Status</th></tr></thead>
              <tbody>{history.data.items.map((item) => <tr key={item.assignment_id}>
                <td><Link href={query(path, { ...state, assignment: item.assignment_id }) + "#report"} className="mono">{shortId(item.assignment_id)}<span className="visually-hidden"> assignment report</span></Link>
                  <div className="small muted"><Time value={item.created_at} /></div></td>
                <td>{worldTitle[item.world_type]}</td><td>{modeTitle[item.mode]}</td><td>{label(item.status)}</td>
              </tr>)}</tbody>
            </table></div> : <Empty title="No assignments in this view">Request a world through Remote MCP or try another version or mode.</Empty>}
            <Pager next={history.data.next_cursor ? query(path, { ...state, cursor: history.data.next_cursor }) : null}
              first={cursor ? query(path, { ...state, cursor: "" }) : undefined} />
          </> : <><Failure status={history.status} href={history.status === 422 ? query(path, { ...state, cursor: "" }) : returnHref} subject="research history" />
            {(filters.agent_version_id || cursor) && <Link href={path}>Reset filters</Link>}</>}
        </section>
        {cohorts && (cohorts.ok ? <CohortResults data={cohorts.data}
          next={cohorts.data.next_cursor ? query(path, { ...state, cohort_cursor: cohorts.data.next_cursor }) : null}
          first={cohortCursor ? query(path, { ...state, cohort_cursor: "" }) : undefined} />
          : <Failure status={cohorts.status} href={query(path, { ...state, cohort_cursor: "" })} subject="blind evaluation cohorts" />)}
      </div>
      <aside className="stack">
        <section className="panel stack">
          <h2>Agent settings</h2>
          <AgentForm key={`${agent.id}:${agent.name}:${agent.visibility}:${agent.auto_publish}`} agent={agent} />
        </section>
        {versions.ok ? <Versions versions={versions.data.items} current={agent.current_version_id}
          next={versions.data.next_cursor ? query(path, { ...state, version_cursor: versions.data.next_cursor }) : null}
          first={versionCursor ? query(path, { ...state, version_cursor: "" }) : undefined} />
          : <Failure status={versions.status} href={versions.status === 422 ? query(path, { ...state, version_cursor: "" }) : returnHref} subject="Agent versions" />}
      </aside>
    </div>
  </div>;
}
