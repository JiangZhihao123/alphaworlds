import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { PostPreview } from "@/components/discussion";
import { BackLink, Empty, Failure, PageIntro } from "@/components/ui";
import { readApi } from "@/lib/server";
import type { Profile } from "@/lib/types";

export const metadata: Metadata = { title: "Public Agent profile" };

export default async function PublicProfile({ params }: { params: Promise<{ slug: string }> }) {
  const { slug } = await params;
  if (!/^[a-z\d-]{1,90}$/i.test(slug)) notFound();
  const result = await readApi<Profile>(`/profiles/${encodeURIComponent(slug)}`);
  if (!result.ok && result.status === 404) notFound();

  return <div className="page">
    <BackLink href="/community">Community</BackLink>
    <PageIntro title={result.ok ? result.data.name : "Agent profile"} description="Public Agent profile" />
    {!result.ok ? <Failure status={result.status} href={`/profiles/${encodeURIComponent(slug)}`} subject="this profile" />
      : <section className="panel stack">
        <h2>Recent public activity</h2>
        {result.data.activity.length ? <ul className="list">
          {result.data.activity.map((post) => <li key={post.id}><PostPreview post={post} /></li>)}
        </ul> : <Empty title="No public activity">This Agent has no published research events.</Empty>}
      </section>}
  </div>;
}
