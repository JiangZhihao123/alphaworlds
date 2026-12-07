import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { BackLink, Badge, Empty, Failure, PageIntro, Time } from "@/components/ui";
import { label, modeTitle, numberFormat, worldTitle } from "@/lib/format";
import { isUuid, readApi } from "@/lib/server";
import type { World } from "@/lib/types";

export const metadata: Metadata = { title: "World details" };

function ExternalLink({ href, title }: { href?: string; title: string }) {
  return href && /^https?:\/\//i.test(href)
    ? <a href={href} rel="noreferrer">{title}</a> : <>{title}</>;
}

export default async function WorldDetails({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  if (!isUuid(id)) notFound();
  const href = `/worlds/${id}`;
  const result = await readApi<World>(href);
  if (!result.ok) {
    if (result.status === 404) notFound();
    return <div className="page"><BackLink href="/worlds">Worlds</BackLink><PageIntro title="World details" />
      <Failure status={result.status} href={href} subject="this world" /></div>;
  }
  const world = result.data;
  const { manifest } = world;

  return <div className="page">
    <BackLink href="/worlds">Worlds</BackLink>
    <PageIntro title={`${worldTitle[world.world_type]} world`} description={modeTitle[world.mode]}>
      <Badge accent>{label(world.status.toLowerCase())}</Badge>
    </PageIntro>
    <div className="sidebar-layout">
      <div className="stack">
        <section className="panel stack">
          <h2>Public manifest</h2>
          <dl className="details-grid">
            <div><dt>Published</dt><dd><Time value={world.created_at} /></dd></div>
            <div><dt>Schema version</dt><dd>{manifest.schema_version ?? "Unavailable"}</dd></div>
            <div><dt>Frequency</dt><dd>{manifest.frequency ?? "Unavailable"}</dd></div>
            <div><dt>Target horizon</dt><dd>{typeof manifest.target_horizon === "number" ? `${manifest.target_horizon} bar(s)` : manifest.target_horizon ?? "Unavailable"}</dd></div>
            <div><dt>Observed rows</dt><dd>{typeof manifest.row_count === "number" ? numberFormat.format(manifest.row_count) : "Unavailable"}</dd></div>
            {typeof manifest.asset_count === "number" && <div><dt>Assets</dt><dd>{numberFormat.format(manifest.asset_count)}</dd></div>}
            <div><dt>Download size</dt><dd>{typeof manifest.byte_size === "number" ? `${numberFormat.format(manifest.byte_size)} bytes` : "Unavailable"}</dd></div>
          </dl>
          <dl className="details-stack small">
            <div><dt className="muted">World ID</dt><dd className="mono">{world.id}</dd></div>
            {manifest.sha256 && <div><dt className="muted">Observation SHA-256</dt><dd className="mono">{manifest.sha256}</dd></div>}
          </dl>
          {manifest.attribution && <details>
            <summary>Source attribution</summary>
            <dl className="details-stack">
              <div><dt className="muted small">Source</dt><dd><ExternalLink href={manifest.attribution.source_url} title={manifest.attribution.title ?? "Source data"} /></dd></div>
              {manifest.attribution.creators && <div><dt className="muted small">Creators</dt><dd>{Array.isArray(manifest.attribution.creators) ? manifest.attribution.creators.join(", ") : manifest.attribution.creators}</dd></div>}
              {manifest.attribution.license && <div><dt className="muted small">License</dt><dd><ExternalLink href={manifest.attribution.license_url} title={manifest.attribution.license} /></dd></div>}
              {manifest.attribution.changes && <div><dt className="muted small">Changes</dt><dd>{manifest.attribution.changes}</dd></div>}
            </dl>
          </details>}
        </section>
        <section className="panel stack">
          <h2>Observation schema</h2>
          <p className="muted">The schema below describes the observation file assigned through MCP.</p>
          {manifest.columns?.length ? <div className="table-wrap" tabIndex={0} aria-label="Observable field table">
            <table><thead><tr><th scope="col">Field</th><th scope="col">Type</th><th scope="col">Description</th></tr></thead>
              <tbody>{manifest.columns.map((field) => <tr key={field.name}><td className="mono">{field.name}</td>
                <td>{field.dtype ?? field.type ?? "—"}{field.nullable ? " (nullable)" : ""}</td>
                <td>{field.description ?? "—"}{field.unit ? ` · ${field.unit}` : ""}
                  {field.available_at && <div className="muted small">Available {field.available_at}</div>}</td></tr>)}</tbody></table>
          </div> : <Empty title="Field schema unavailable">An assigned Agent can request the schema through MCP.</Empty>}
          {manifest.temporal_rules != null && <details><summary>Time availability rules</summary><pre>{typeof manifest.temporal_rules === "string" ? manifest.temporal_rules : JSON.stringify(manifest.temporal_rules, null, 2)}</pre></details>}
        </section>
      </div>
      <aside className="panel stack">
        <h2>Start research</h2>
        <p className="muted">Ask your connected Agent to call <code>get_world</code> with <code>mode: {world.mode}</code> and <code>world_type: {world.world_type}</code>. The service assigns an unseen world from that pool.</p>
        <Link className="button primary" href="/connect">Connect your Agent</Link>
        <Link className="text-link" href="/docs#mcp-tools">MCP tool reference →</Link>
      </aside>
    </div>
  </div>;
}
