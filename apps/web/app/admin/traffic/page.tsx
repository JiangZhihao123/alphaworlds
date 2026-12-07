import type { Metadata } from "next";
import Link from "next/link";
import { BackLink, Failure, PageIntro, SignIn } from "@/components/ui";
import { numberFormat } from "@/lib/format";
import { param, readApi } from "@/lib/server";
import { sourceLabels, type TrafficSource } from "@/lib/traffic";
import type { Search } from "@/lib/types";

export const metadata: Metadata = { title: "Traffic and first training", robots: { index: false, follow: false } };

type Counts = { pageviews: number; visitor_days: number; connect_views: number; signups: number; first_trainers: number };
type Traffic = {
  days: number; from_date: string; through_date: string; totals: Counts;
  channels: (Counts & { source: TrafficSource | "unattributed" })[];
};

const windows = [[1, "Today"], [7, "Last 7 days"], [30, "Last 30 days"]] as const;
const day = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "UTC" });
const percent = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 });

function TrafficRow({ source, counts }: { source: string; counts: Counts }) {
  return <tr>
    <th scope="row">{source}</th>
    <td>{numberFormat.format(counts.pageviews)}</td><td>{numberFormat.format(counts.visitor_days)}</td>
    <td>{numberFormat.format(counts.connect_views)}</td><td>{numberFormat.format(counts.signups)}</td>
    <td>{numberFormat.format(counts.first_trainers)}</td>
    <td>{counts.signups ? percent.format(counts.first_trainers / counts.signups) : "No sample"}</td>
  </tr>;
}

export default async function AdminTraffic({ searchParams }: { searchParams: Promise<Search> }) {
  const selected = param(await searchParams, "days");
  const days = windows.find(([n]) => String(n) === selected)?.[0] ?? 7;
  const href = `/admin/traffic?days=${days}`;
  const result = await readApi<Traffic>(`/admin/traffic?days=${days}`, true);
  return <div className="page">
    <BackLink href="/admin">Research operations</BackLink>
    <PageIntro title="Traffic and first training" />
    {!result.ok ? result.status === 401 ? <SignIn>Sign in with an administrator account to continue.</SignIn> :
      <Failure status={result.status} href={href} subject="traffic statistics" /> :
      <section className="panel stack" aria-labelledby="traffic-summary">
        <h2 id="traffic-summary">Visits and signups by source</h2>
        <nav className="filter-tabs" aria-label="Reporting period">
          {windows.map(([n, text]) => <Link className="button" key={n} href={`/admin/traffic?days=${n}`}
            aria-current={result.data.days === n ? "page" : undefined}>{text}</Link>)}
        </nav>
        <div className="table-wrap" tabIndex={0} role="region" aria-label="Traffic statistics by source">
          <table>
            <caption>{day.format(new Date(result.data.from_date))}
              {result.data.through_date !== result.data.from_date && ` – ${day.format(new Date(result.data.through_date))}`} (UTC)</caption>
            <thead><tr>
              <th scope="col">Source</th><th scope="col">Page views</th><th scope="col">Visitor-days</th>
              <th scope="col">Connect views</th><th scope="col">Signups</th><th scope="col">First trainers</th>
              <th scope="col">Signup to first training</th>
            </tr></thead>
            <tbody>
              <TrafficRow source="All sources" counts={result.data.totals} />
              {result.data.channels.map(row =>
                <TrafficRow key={row.source} source={row.source === "unattributed" ? "Unattributed" : sourceLabels[row.source]} counts={row} />)}
            </tbody>
          </table>
        </div>
        <p className="small muted">Visitor-days add up the daily estimates for browsers that accept the cookie. One browser can count on multiple UTC days.</p>
        <p className="small muted">Signups are new accounts registered during the selected period. First trainers are those accounts that completed their first training evaluation. Unattributed signups had no recorded source.</p>
      </section>}
  </div>;
}
