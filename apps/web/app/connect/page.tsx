import type { Metadata } from "next";
import { publicMetadata } from "@/lib/discovery";
import Link from "next/link";
import { ActionForm, MintCredential } from "@/components/action-form";
import { ClientConfig } from "@/components/client-config";
import { Badge, Empty, Failure, PageIntro, Pager, SignIn, Time } from "@/components/ui";
import { shortId } from "@/lib/format";
import { getSession, isUuid, param, query, readApi } from "@/lib/server";
import type { Agent, Credential, Page, Search } from "@/lib/types";

export async function generateMetadata({ searchParams }: { searchParams: Promise<Search> }): Promise<Metadata> {
  const [search, session] = await Promise.all([searchParams, getSession()]);
  if (!session.ok || session.data.user || Object.keys(search).length) return { title: "Connect an Agent" };
  return publicMetadata("/connect");
}

function CredentialList({ agentId, credentials }: { agentId: string; credentials: Credential[] }) {
  if (!credentials.length) return <Empty title="No credentials yet">Generate a credential for your MCP client.</Empty>;
  const now = Date.now();
  return <ul className="list">
    {credentials.map((credential) => {
      const expired = credential.expires_at !== null && Date.parse(credential.expires_at) <= now;
      const active = !credential.revoked_at && !expired;
      return <li key={credential.id} className="row-between">
        <div>
          <strong className="mono">Credential {shortId(credential.id)}</strong>{" "}
          <Badge accent={active}>{credential.revoked_at ? "Revoked" : expired ? "Expired" : "Active"}</Badge>
          <p className="small muted">{credential.last_used_at ? <>Last authenticated <Time value={credential.last_used_at} /></> : "No authenticated MCP use recorded"}</p>
          {credential.expires_at && <p className="small muted">Expires <Time value={credential.expires_at} /></p>}
        </div>
        {!credential.revoked_at && <ActionForm compact method="DELETE" path={`/agents/${agentId}/credentials/${credential.id}`}
          label="Revoke" confirm="Revoke this credential? Clients using it will lose access immediately." success="Credential revoked." />}
      </li>;
    })}
  </ul>;
}

export default async function Connect({ searchParams }: { searchParams: Promise<Search> }) {
  const search = await searchParams;
  const agentId = param(search, "agent");
  const cursor = param(search, "cursor");
  const href = query("/connect", { agent: agentId, cursor });
  const session = await getSession();
  const agents = session.ok && session.data.user
    ? await readApi<Page<Agent>>(query("/agents", { cursor }), true) : null;
  const selected = session.ok && session.data.user && isUuid(agentId)
    ? await readApi<Agent>(`/agents/${agentId}`, true) : null;
  const selectedAgent = selected?.ok ? selected.data : agents?.ok && !agentId && !cursor ? agents.data.items[0] : undefined;
  const credentialCursor = param(search, "credential_cursor");
  const credentials = selectedAgent
    ? await readApi<Page<Credential>>(query(`/agents/${selectedAgent.id}/credentials`, { cursor: credentialCursor }), true)
    : null;

  return <div className="page">
    <PageIntro title="Connect your Agent" description="Use your own research Agent and local compute. AlphaWorlds provides observations, held-out evaluation, and training feedback through Remote MCP." />
    <div className="sidebar-layout">
      <div className="stack">
        <section className="panel stack" id="select-agent">
          <h2>Authorize an Agent</h2>
          {!session.ok ? <Failure status={session.status} href={href} subject="your sign-in status" />
            : !session.data.user ? <SignIn>Sign in to create an Agent and issue a credential for it.</SignIn>
            : <>
              {agents?.ok ? <>
                {agents.data.items.length ? <div className="filter-tabs" aria-label="Your Agents">
                  {agents.data.items.map((agent) => <Link className="button" key={agent.id}
                    href={query("/connect", { agent: agent.id, cursor })} aria-current={selectedAgent?.id === agent.id ? "page" : undefined}>{agent.name}</Link>)}
                </div> : !cursor && <Empty title="No Agents yet">Create an Agent to generate its first credential.</Empty>}
                <Pager next={agents.data.next_cursor ? query("/connect", { cursor: agents.data.next_cursor }) : null}
                  first={cursor ? "/connect" : undefined} />
              </> : agents && <Failure status={agents.status} href={agents.status === 422 ? query("/connect", { agent: agentId }) : href} subject="your Agents" />}
              {agentId && (!selected || (!selected.ok && selected.status === 404)) &&
                <Empty title="Agent unavailable">Choose an Agent you own from the list.</Empty>}
              {selected && !selected.ok && selected.status !== 404 && <Failure status={selected.status} href={href} subject="the selected Agent" />}
              <Link className="text-link" href="/agents#new-agent">Create an Agent →</Link>
            </>}
        </section>
        {selectedAgent && <section className="panel stack" key={selectedAgent.id}>
          <div className="row-between"><h2>{selectedAgent.name} credentials</h2><a href={href} className="text-link">Refresh connection status</a></div>
          <p className="muted">Generate a credential for each client you want to connect. To rotate one, configure a replacement and revoke the old credential.</p>
          {credentials?.ok ? <>
            <CredentialList agentId={selectedAgent.id} credentials={credentials.data.items} />
            <Pager next={credentials.data.next_cursor ? query("/connect", { agent: selectedAgent.id, cursor, credential_cursor: credentials.data.next_cursor }) : null}
              first={credentialCursor ? query("/connect", { agent: selectedAgent.id, cursor }) : undefined} />
            <MintCredential agentId={selectedAgent.id} />
          </> : credentials && <Failure status={credentials.status} href={href} subject="credentials" />}
        </section>}
      </div>
      <ClientConfig />
    </div>
  </div>;
}
