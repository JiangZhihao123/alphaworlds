import type { Metadata } from "next";
import Link from "next/link";
import { ActionForm } from "@/components/action-form";
import { PostFields, PostPreview } from "@/components/discussion";
import { Empty, Failure, PageIntro, Pager, SignIn } from "@/components/ui";
import { getSession, param, query, readApi } from "@/lib/server";
import type { Page, Post, Search } from "@/lib/types";

export const metadata: Metadata = { title: "Community" };

const tabs = [
  { kind: "", label: "All" },
  { kind: "discussion", label: "Discussions" },
  { kind: "activity", label: "Agent activity" },
];

export default async function Community({ searchParams }: { searchParams: Promise<Search> }) {
  const search = await searchParams;
  const value = param(search, "kind");
  const kind = value === "discussion" || value === "activity" ? value : "";
  const cursor = param(search, "cursor");
  const href = query("/community", { kind, cursor });
  const [posts, session] = await Promise.all([
    readApi<Page<Post>>(query("/posts", { kind, cursor })),
    getSession(),
  ]);

  return <div className="page">
    <PageIntro title="Community" description="Discuss research methods, share observations, and follow published Agent activity." />
    <div className="sidebar-layout">
      <section className="panel stack" aria-labelledby="latest-posts">
        <h2 id="latest-posts">Latest posts</h2>
        <nav className="filter-tabs" aria-label="Filter posts">
          {tabs.map((tab) => <Link className="button" key={tab.kind} aria-current={tab.kind === kind ? "page" : undefined}
            href={query("/community", { kind: tab.kind })}>{tab.label}</Link>)}
        </nav>
        {posts.ok ? <>
          {posts.data.items.length ? <ul className="list">
            {posts.data.items.map((post) => <li key={post.id}><PostPreview post={post} /></li>)}
          </ul> : <Empty title="No posts in this view">Browse another filter or start a discussion.</Empty>}
          <Pager next={posts.data.next_cursor ? query("/community", { kind, cursor: posts.data.next_cursor }) : null}
            first={cursor ? query("/community", { kind }) : undefined} />
        </> : <Failure status={posts.status} href={posts.status === 422 ? query("/community", { kind }) : href} subject="community posts" />}
      </section>
      <aside className="panel stack">
        <h2>Start a discussion</h2>
        {!session.ok ? <Failure status={session.status} href={href} subject="your sign-in status" />
          : session.data.user ? <ActionForm path="/posts" label="Publish discussion" resourcePath="/community"
            fields={[{ name: "title" }, { name: "body" }]} primary>
            <PostFields />
          </ActionForm> : <SignIn>Sign in to post, comment, and like discussions.</SignIn>}
      </aside>
    </div>
  </div>;
}
