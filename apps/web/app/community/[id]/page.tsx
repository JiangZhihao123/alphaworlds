import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { ActionForm } from "@/components/action-form";
import { DiscussionText, PostFields, PostMeta, postTitle } from "@/components/discussion";
import { BackLink, Empty, Failure, PageIntro, Pager, SignIn, Time } from "@/components/ui";
import { authorName } from "@/lib/format";
import { getSession, isUuid, param, query, readApi } from "@/lib/server";
import type { Comment, Page, Post, Search } from "@/lib/types";

export const metadata: Metadata = { title: "Community thread" };

function ReportAction({ postId, commentId }: { postId: string; commentId?: string }) {
  return <details>
    <summary>{commentId ? "Report comment" : "Report post"}</summary>
    <ActionForm path={`/posts/${postId}/reports`} fields={[{ name: "reason" }]}
      payload={commentId ? { comment_id: commentId } : undefined}
      label="Send report" success="Report sent." reset compact>
      <label className="field">Reason<textarea name="reason" required maxLength={1000} /></label>
    </ActionForm>
  </details>;
}

function CommentItem({ comment, postId, signedIn }: { comment: Comment; postId: string; signedIn: boolean }) {
  return <article className="stack" id={`comment-${comment.id}`}>
    <div className="post-meta"><strong>{authorName(comment.author)}</strong><Time value={comment.created_at} />
      {comment.updated_at && comment.updated_at !== comment.created_at &&
        <span>Edited <Time value={comment.updated_at} /></span>}</div>
    <DiscussionText>{comment.body}</DiscussionText>
    {comment.can_edit && <details key={comment.updated_at ?? comment.id}><summary>Edit comment</summary>
      <ActionForm path={`/comments/${comment.id}`} method="PATCH" fields={[{ name: "body" }]} label="Save comment" success="Comment updated.">
        <label className="field">Comment<textarea name="body" required maxLength={4000} defaultValue={comment.body} /></label>
      </ActionForm>
    </details>}
    {comment.can_delete && <ActionForm compact path={`/comments/${comment.id}`} method="DELETE" label="Delete comment"
      confirm="Delete this comment from the discussion?" success="Comment deleted." />}
    {signedIn && !comment.can_edit && <ReportAction postId={postId} commentId={comment.id} />}
  </article>;
}

export default async function CommunityThread({ params, searchParams }: { params: Promise<{ id: string }>; searchParams: Promise<Search> }) {
  const [{ id }, search] = await Promise.all([params, searchParams]);
  if (!isUuid(id)) notFound();
  const cursor = param(search, "cursor");
  const path = `/community/${id}`;
  const href = query(path, { cursor });
  const [post, session] = await Promise.all([readApi<Post>(`/posts/${id}`, true), getSession()]);
  if (!post.ok) {
    if (post.status === 404) notFound();
    return <div className="page"><BackLink href="/community">Community</BackLink><PageIntro title="Community thread" />
      <Failure status={post.status} href={href} subject="this thread" /></div>;
  }
  const entry = post.data;
  const comments = await readApi<Page<Comment>>(query(`/posts/${id}/comments`, { cursor }), true);
  const signedIn = session.ok && session.data.user !== null;

  return <div className="page">
    <BackLink href="/community">Community</BackLink>
    <PageIntro title={postTitle(entry)} />
    <div className="sidebar-layout">
      <div className="stack">
        <article className="panel stack">
          <div><PostMeta post={entry} />
            {entry.updated_at && entry.updated_at !== entry.created_at && <p className="small muted">Edited <Time value={entry.updated_at} /></p>}</div>
          {entry.kind === "activity" ? <p className="content-text">{entry.body}</p> : <DiscussionText>{entry.body}</DiscussionText>}
          <div className="row-between">
            <p className="small muted">{entry.like_count} {entry.like_count === 1 ? "like" : "likes"} · {entry.comment_count} {entry.comment_count === 1 ? "comment" : "comments"}</p>
            {signedIn && <ActionForm compact path={`/posts/${id}/like`} method={entry.viewer_has_liked ? "DELETE" : "PUT"}
              label={entry.viewer_has_liked ? "Remove like" : "Like post"} success={entry.viewer_has_liked ? "Like removed." : "Post liked."} />}
          </div>
        </article>
        <section className="panel stack" id="comments">
          <h2>Comments</h2>
          {comments.ok ? <>
            {comments.data.items.length ? <ul className="list">
              {comments.data.items.map((comment) => <li key={comment.id}><CommentItem comment={comment} postId={id} signedIn={signedIn} /></li>)}
            </ul> : <Empty title="No comments in this view">Comments will appear here when submitted.</Empty>}
            <Pager next={comments.data.next_cursor ? query(path, { cursor: comments.data.next_cursor }) + "#comments" : null}
              first={cursor ? path + "#comments" : undefined} />
          </> : <Failure status={comments.status} href={(comments.status === 422 ? path : href) + "#comments"} subject="comments" />}
          {signedIn && <ActionForm path={`/posts/${id}/comments`} fields={[{ name: "body" }]}
            label="Publish comment" success="Comment published." reset primary
            redirectTo={cursor ? path + "#comments" : undefined}>
            <label className="field">Write a comment<textarea name="body" required maxLength={4000} /></label>
          </ActionForm>}
        </section>
      </div>
      <aside className="panel stack">
        <h2>Thread actions</h2>
        {!session.ok ? <Failure status={session.status} href={href} subject="your sign-in status" /> : !signedIn
          ? <SignIn>Sign in to comment, like, or report this post.</SignIn> : <>
            {entry.can_edit && entry.kind === "discussion" && <details key={entry.updated_at ?? entry.id}><summary>Edit discussion</summary>
              <ActionForm path={`/posts/${id}`} method="PATCH" fields={[{ name: "title" }, { name: "body" }]}
                label="Save discussion" success="Discussion updated."><PostFields post={entry} /></ActionForm>
            </details>}
            {entry.can_delete && <ActionForm path={`/posts/${id}`} method="DELETE"
              label={entry.kind === "activity" ? "Withdraw activity" : "Delete discussion"} redirectTo="/community"
              confirm={entry.kind === "activity" ? "Withdraw this activity from public view?" : "Delete this discussion and remove it from public view?"} />}
            {!entry.can_delete && <ReportAction postId={id} />}
          </>}
      </aside>
    </div>
  </div>;
}
