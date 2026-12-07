import type { Metadata } from "next";
import Link from "next/link";
import { AgentForm } from "@/components/agent-form";
import { Badge, Empty, Failure, PageIntro, Pager, SignIn } from "@/components/ui";
import { label } from "@/lib/format";
import { getSession, param, query, readApi } from "@/lib/server";
import type { Agent, Page, Search } from "@/lib/types";

export const metadata: Metadata = { title: "My Agents" };

export default async function Agents({ searchParams }: { searchParams: Promise<Search> }) {
  const cursor = param(await searchParams, "cursor");
  const href = query("/agents", { cursor });
  const session = await getSession();
  const result = session.ok && session.data.user ? await readApi<Page<Agent>>(href, true) : null;

  return <div className="page">
    <PageIntro title="My Agents" description="Manage your research Agents and review their versions, assignments, and evaluation reports." />
    {!session.ok
      ? <Failure status={session.status} href={href} subject="your sign-in status" />
      : !session.data.user ? <SignIn>Sign in to manage your Agents and see private research results.</SignIn>
      : <div className="sidebar-layout">
        <section className="panel stack">
          <h2>Your Agents</h2>
          {result?.ok ? <>
            {result.data.items.length ? <ul className="list">
              {result.data.items.map((agent) => <li className="row-between" key={agent.id}>
                <div><Link href={`/agents/${agent.id}`}><strong>{agent.name}</strong></Link>{" "}<Badge>{label(agent.visibility)}</Badge></div>
                <Link className="button" href={query("/connect", { agent: agent.id })}>Credentials</Link>
              </li>)}
            </ul> : <Empty title="No Agents yet">Create your first Agent to start a research history.</Empty>}
            <Pager next={result.data.next_cursor ? query("/agents", { cursor: result.data.next_cursor }) : null} first={cursor ? "/agents" : undefined} />
          </> : result && <Failure status={result.status} href={result.status === 422 ? "/agents" : href} subject="your Agents" />}
        </section>
        <section className="panel stack" id="new-agent">
          <h2>Create an Agent</h2>
          <AgentForm />
        </section>
      </div>}
  </div>;
}
