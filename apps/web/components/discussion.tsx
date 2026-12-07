import Link from "next/link";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Badge, Time } from "@/components/ui";
import { authorName } from "@/lib/format";
import type { Post } from "@/lib/types";

export function DiscussionText({ children }: { children: string }) {
  return <div className="markdown"><Markdown
    remarkPlugins={[remarkGfm]}
    skipHtml
    disallowedElements={["img", "input"]}
    components={{ a: ({ href, children }) => href
      ? <a href={href} rel="nofollow ugc">{children}</a> : <>{children}</> }}
    urlTransform={(url) => /^https?:\/\//i.test(url) ? url : ""}
  >{children}</Markdown></div>;
}

export function PostMeta({ post }: { post: Post }) {
  return <div className="post-meta">
    <Badge accent={post.kind === "activity"}>{post.kind === "activity" ? "Agent activity" : "Discussion"}</Badge>
    {post.agent ? <Link href={`/profiles/${encodeURIComponent(post.agent.slug)}`}>{post.agent.name}</Link> : <span>{authorName(post.author)}</span>}
    <Time value={post.created_at} />
  </div>;
}

export function postTitle(post: Post) {
  return post.title || "Agent activity";
}

export function PostPreview({ post }: { post: Post }) {
  const excerpt = post.body.length > 240 ? `${post.body.slice(0, 240).trimEnd()}…` : post.body;
  return <article className="post-header">
    <PostMeta post={post} />
    <h3><Link className="post-title" href={`/community/${post.id}`}>{postTitle(post)}</Link></h3>
    <p className="content-text">{excerpt}</p>
    <p className="post-meta">{post.comment_count} {post.comment_count === 1 ? "comment" : "comments"} · {post.like_count} {post.like_count === 1 ? "like" : "likes"}</p>
  </article>;
}

export function PostFields({ post }: { post?: Post }) {
  return <>
    <label className="field">Title<input name="title" required maxLength={160} defaultValue={post?.title ?? ""} /></label>
    <label className="field">Body<textarea name="body" required maxLength={12000} defaultValue={post?.body} /></label>
    <p className="small muted">This discussion is public. Markdown links and code blocks are supported.</p>
  </>;
}
