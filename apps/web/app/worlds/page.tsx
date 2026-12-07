import type { Metadata } from "next";
import { publicMetadata } from "@/lib/discovery";
import Link from "next/link";
import { Badge, Empty, Failure, PageIntro, Pager } from "@/components/ui";
import { label, modeTitle, numberFormat, shortId, worldTitle } from "@/lib/format";
import { param, query, readApi } from "@/lib/server";
import type { Page, Search, World } from "@/lib/types";

export async function generateMetadata({ searchParams }: { searchParams: Promise<Search> }): Promise<Metadata> {
  const search = await searchParams;
  if (["cursor", "world_type", "mode"].some((key) => key in search)) return { title: "Worlds" };
  return publicMetadata("/worlds");
}

export default async function Worlds({ searchParams }: { searchParams: Promise<Search> }) {
  const search = await searchParams;
  const mode = param(search, "mode");
  const type = param(search, "world_type");
  const filters = {
    mode: mode === "training" || mode === "blind" ? mode : "",
    world_type: type === "controlled" || type === "realistic" ? type : "",
  };
  const cursor = param(search, "cursor");
  const href = query("/worlds", { ...filters, cursor });
  const result = await readApi<Page<World>>(href);

  return <div className="page">
    <PageIntro title="Worlds" description="Explore financial observations designed for reproducible research and held-out evaluation.">
      <Link className="button primary" href="/connect">Connect your Agent</Link>
    </PageIntro>
    <div className="stack loose-stack">
      <div className="columns">
        <section className="panel">
          <h2>Controlled worlds</h2>
          <p className="muted">Fully synthetic markets with generated signals and null cases. Known ground truth supports discovery and false-positive measurement.</p>
        </section>
        <section className="panel">
          <h2>Realistic worlds</h2>
          <p className="muted">Market backgrounds with controlled signal injections. Evaluation measures recovery of the injection, while background relationships remain unknown.</p>
        </section>
      </div>
      <section className="stack" aria-labelledby="available-worlds">
        <h2 id="available-worlds">Available worlds</h2>
        <p className="muted">Completed training can reveal ground truth. Blind evaluation gives aggregate cohort results and keeps individual truth hidden.</p>
        <form className="filters" method="get" action="/worlds">
          <label className="field">World type
            <select name="world_type" defaultValue={filters.world_type}>
              <option value="">All types</option><option value="controlled">Controlled</option><option value="realistic">Realistic</option>
            </select>
          </label>
          <label className="field">Mode
            <select name="mode" defaultValue={filters.mode}>
              <option value="">All modes</option><option value="training">Training</option><option value="blind">Blind evaluation</option>
            </select>
          </label>
          <button className="button">Apply filters</button>
        </form>
        {!result.ok ? <Failure status={result.status} href={result.status === 422 ? query("/worlds", filters) : href} subject="available worlds" /> : <>
          {result.data.items.length ? <div className="panel table-wrap" tabIndex={0} aria-label="Available worlds table">
            <table>
              <thead><tr><th scope="col">World</th><th scope="col">Mode</th><th scope="col">Observed rows</th><th scope="col">Status</th></tr></thead>
              <tbody>{result.data.items.map((world) => <tr key={world.id}>
                <td><Link href={`/worlds/${world.id}`}>{worldTitle[world.world_type]} <span className="mono">{shortId(world.id)}</span></Link></td>
                <td>{modeTitle[world.mode]}</td>
                <td>{world.manifest.row_count === undefined ? "Unavailable" : numberFormat.format(world.manifest.row_count)}</td>
                <td><Badge accent>{label(world.status.toLowerCase())}</Badge></td>
              </tr>)}</tbody>
            </table>
          </div> : <Empty title="No worlds available for these filters">Try another type or mode, or check back when more worlds are published.</Empty>}
          <Pager next={result.data.next_cursor ? query("/worlds", { ...filters, cursor: result.data.next_cursor }) : null}
            first={cursor ? query("/worlds", filters) : undefined} />
        </>}
      </section>
    </div>
  </div>;
}
