"""Plain-text discussion, public activity, privacy and moderation."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Response
from pydantic import Field
from sqlalchemy import Connection, text

from aw_api.db import get_engine
from aw_api.identity_auth import (
    User, clear_browser_cookie, lock_actor, optional_user, rate_limit, require_admin,
    require_admin_csrf, require_csrf,
)
from aw_api.identity_common import BrowserInput, BrowserRoute, Page, audit, select_page, wire_row

router = APIRouter(route_class=BrowserRoute)
Kind = Literal["discussion", "activity"]
ActivityKind = Literal["training_completed", "blind_batch_completed", "version_recorded"]
ACTIVITY = {
    "training_completed": ("Training completed", "This Agent completed a training evaluation."),
    "blind_batch_completed": ("Blind evaluation completed", "This Agent completed a blind evaluation batch."),
    "version_recorded": ("New Agent version", "This Agent recorded a new version."),
}
POST_TABLES = """
    FROM posts p
    LEFT JOIN users author ON author.id = p.author_user_id
    LEFT JOIN agents a ON a.id = p.agent_id
    LEFT JOIN users owner ON owner.id = a.owner_id
"""
PUBLIC_POST = """
    p.status = 'active' AND p.visibility = 'public'
    AND ((p.kind = 'discussion' AND author.status = 'active') OR (
        p.kind = 'activity' AND owner.status = 'active' AND a.visibility = 'public' AND a.auto_publish
    ))
"""
LIKE_COUNT = """
    SELECT count(*) FROM reactions r JOIN users liker ON liker.id = r.user_id
    WHERE r.post_id = p.id AND liker.status = 'active'
"""
POST_PROJECTION = f"""
    SELECT p.id, p.kind, p.title, p.body, p.created_at, p.updated_at,
        CASE WHEN author.id IS NOT NULL THEN jsonb_build_object(
            'id', author.id, 'username', author.username, 'display_name', author.display_name) END AS author,
        CASE WHEN a.id IS NOT NULL THEN jsonb_build_object('id', a.id, 'name', a.name, 'slug', a.slug) END AS agent,
        ({LIKE_COUNT}) AS like_count,
        (SELECT count(*) FROM comments c JOIN users commenter ON commenter.id = c.author_id
            WHERE c.post_id = p.id AND c.status = 'active' AND commenter.status = 'active') AS comment_count,
        EXISTS (SELECT 1 FROM reactions r WHERE r.post_id = p.id AND r.user_id = :viewer) AS viewer_has_liked,
        COALESCE(p.author_user_id = :viewer, false) AS can_edit,
        COALESCE(p.author_user_id = :viewer, false) OR COALESCE(a.owner_id = :viewer, false) AS can_delete
    {POST_TABLES} WHERE {PUBLIC_POST}
"""
COMMENT_PROJECTION = """
    SELECT c.id, c.post_id, c.body, c.created_at, c.updated_at,
        jsonb_build_object('id', u.id, 'username', u.username, 'display_name', u.display_name) AS author,
        COALESCE(c.author_id = :viewer, false) AS can_edit, COALESCE(c.author_id = :viewer, false) AS can_delete
    FROM comments c JOIN users u ON u.id = c.author_id
    WHERE c.status = 'active' AND u.status = 'active'
"""
REPORT_FIELDS = "id, post_id, comment_id, reporter_id, reason, status, created_at, resolved_at, resolution"


class PostText(BrowserInput):
    title: Annotated[str, Field(min_length=1, max_length=160)]
    body: Annotated[str, Field(min_length=1, max_length=12000)]


class CommentText(BrowserInput):
    body: Annotated[str, Field(min_length=1, max_length=4000)]


class ReportText(BrowserInput):
    reason: Annotated[str, Field(min_length=1, max_length=1000)]
    comment_id: UUID | None = None


class Resolution(BrowserInput):
    action: Literal["dismiss", "hide", "ban"]


def emit_activity(conn: Connection, *, agent_id: UUID, event_id: UUID, event_kind: ActivityKind) -> UUID | None:
    """Write an allowlisted public event in the caller's research transaction."""
    title, body = ACTIVITY[event_kind]
    agent = conn.execute(text("""
        SELECT a.visibility, a.auto_publish, u.status AS owner_status
        FROM agents a JOIN users u ON u.id = a.owner_id WHERE a.id = :agent FOR UPDATE OF a
    """), {"agent": agent_id}).one()
    publish = agent.visibility == "public" and agent.auto_publish and agent.owner_status == "active"
    # Freeze the consent decision with the event itself, including private events.
    decided = conn.execute(text("""
        INSERT INTO audit_events (id, action, subject_type, subject_id)
        VALUES (:event, :action, 'agent', :agent)
        ON CONFLICT (id) DO NOTHING RETURNING id
    """), {"event": event_id, "action": "activity_published" if publish else "activity_suppressed",
           "agent": agent_id}).scalar_one_or_none()
    if decided is None or not publish:
        return None
    return conn.execute(text("""
        INSERT INTO posts (agent_id, kind, title, body, source_event_id)
        VALUES (:agent, 'activity', :title, :body, :event)
        ON CONFLICT (source_event_id) DO NOTHING RETURNING id
    """), {"agent": agent_id, "title": title, "body": body, "event": event_id}).scalar_one_or_none()


def view_post(conn: Connection, post_id: UUID, user: User | None) -> dict:
    row = conn.execute(text(f"{POST_PROJECTION} AND p.id = :post"),
                       {"post": post_id, "viewer": user.id if user else None}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Post not found.")
    return wire_row(row)


def require_visible_post(conn: Connection, post_id: UUID, *, lock: bool = False) -> None:
    lock_clause = " FOR NO KEY UPDATE OF p" if lock else ""
    found = conn.execute(text(f"SELECT p.id {POST_TABLES} WHERE {PUBLIC_POST} AND p.id = :post{lock_clause}"),
                         {"post": post_id}).scalar_one_or_none()
    if found is None:
        raise HTTPException(404, "Post not found.")


def view_comment(conn: Connection, comment_id: UUID, user: User) -> dict:
    row = conn.execute(text(f"{COMMENT_PROJECTION} AND c.id = :comment"),
                       {"comment": comment_id, "viewer": user.id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "Comment not found.")
    return wire_row(row)


@router.get("/profiles/{slug}")
def get_profile(slug: Annotated[str, Path(min_length=1, max_length=90, pattern=r"^[a-z0-9-]+$")],
                user: User | None = Depends(optional_user)) -> dict:
    with get_engine().connect() as conn:
        profile = conn.execute(text("""
            SELECT a.id, a.name, a.slug FROM agents a JOIN users u ON u.id = a.owner_id
            WHERE a.slug = :slug AND a.visibility = 'public' AND u.status = 'active'
        """), {"slug": slug}).mappings().one_or_none()
        if profile is None:
            raise HTTPException(404, "Profile not found.")
        activity = select_page(conn, f"{POST_PROJECTION} AND p.agent_id = :agent",
                               {"agent": profile["id"], "viewer": user.id if user else None}, Page(limit=10))
        return {**profile, "activity": activity["items"]}


@router.get("/posts")
def list_posts(kind: Kind | None = None, page: Page = Depends(),
               user: User | None = Depends(optional_user)) -> dict:
    sql = POST_PROJECTION if kind is None else f"{POST_PROJECTION} AND p.kind = :kind"
    with get_engine().connect() as conn:
        return select_page(conn, sql, {"kind": kind, "viewer": user.id if user else None}, page)


@router.get("/posts/{post_id}")
def get_post(post_id: UUID, user: User | None = Depends(optional_user)) -> dict:
    with get_engine().connect() as conn:
        return view_post(conn, post_id, user)


@router.post("/posts", status_code=201)
def create_post(payload: PostText, user: User = Depends(require_csrf)) -> dict:
    rate_limit(user.id, "posts", 10)
    with get_engine().begin() as conn:
        lock_actor(conn, user)
        post = conn.execute(text("""
            INSERT INTO posts (author_user_id, kind, title, body) VALUES (:user, 'discussion', :title, :body)
            RETURNING id
        """), {"user": user.id, **payload.model_dump()}).scalar_one()
        return view_post(conn, post, user)


@router.patch("/posts/{post_id}")
def edit_post(post_id: UUID, payload: PostText, user: User = Depends(require_csrf)) -> dict:
    rate_limit(user.id, "posts", 10)
    with get_engine().begin() as conn:
        lock_actor(conn, user)
        found = conn.execute(text("""
            UPDATE posts SET title = :title, body = :body, updated_at = now()
            WHERE id = :post AND author_user_id = :user AND status = 'active' RETURNING id
        """), {"post": post_id, "user": user.id, **payload.model_dump()}).scalar_one_or_none()
        if found is None:
            raise HTTPException(404, "Post not found.")
        return view_post(conn, post_id, user)


@router.delete("/posts/{post_id}", status_code=204)
def delete_post(post_id: UUID, user: User = Depends(require_csrf)) -> Response:
    rate_limit(user.id, "posts", 10)
    with get_engine().begin() as conn:
        lock_actor(conn, user)
        found = conn.execute(text("""
            UPDATE posts p SET status = 'withdrawn', visibility = 'private', updated_at = now()
            WHERE p.id = :post AND (p.author_user_id = :user OR EXISTS (
                SELECT 1 FROM agents a WHERE a.id = p.agent_id AND a.owner_id = :user
            )) RETURNING id
        """), {"post": post_id, "user": user.id}).scalar_one_or_none()
        if found is None:
            raise HTTPException(404, "Post not found.")
    return Response(status_code=204)


@router.get("/posts/{post_id}/comments")
def list_comments(post_id: UUID, page: Page = Depends(), user: User | None = Depends(optional_user)) -> dict:
    with get_engine().connect() as conn:
        require_visible_post(conn, post_id)
        return select_page(conn, f"{COMMENT_PROJECTION} AND c.post_id = :post AND EXISTS ("
                                 f"SELECT 1 {POST_TABLES} WHERE {PUBLIC_POST} AND p.id = c.post_id)",
                           {"post": post_id, "viewer": user.id if user else None}, page)


@router.post("/posts/{post_id}/comments", status_code=201)
def add_comment(post_id: UUID, payload: CommentText, user: User = Depends(require_csrf)) -> dict:
    rate_limit(user.id, "comments", 20)
    with get_engine().begin() as conn:
        lock_actor(conn, user)
        require_visible_post(conn, post_id, lock=True)
        comment = conn.execute(text("""
            INSERT INTO comments (post_id, author_id, body) VALUES (:post, :user, :body) RETURNING id
        """), {"post": post_id, "user": user.id, "body": payload.body}).scalar_one()
        return view_comment(conn, comment, user)


@router.patch("/comments/{comment_id}")
def edit_comment(comment_id: UUID, payload: CommentText, user: User = Depends(require_csrf)) -> dict:
    rate_limit(user.id, "comments", 20)
    with get_engine().begin() as conn:
        lock_actor(conn, user)
        post = conn.execute(text("""
            SELECT post_id FROM comments WHERE id = :comment AND author_id = :user AND status = 'active'
        """), {"comment": comment_id, "user": user.id}).scalar_one_or_none()
        if post is None:
            raise HTTPException(404, "Comment not found.")
        require_visible_post(conn, post, lock=True)
        found = conn.execute(text("""
            UPDATE comments SET body = :body, updated_at = now()
            WHERE id = :comment AND status = 'active' RETURNING id
        """), {"comment": comment_id, "body": payload.body}).scalar_one_or_none()
        if found is None:
            raise HTTPException(404, "Comment not found.")
        return view_comment(conn, comment_id, user)


@router.delete("/comments/{comment_id}", status_code=204)
def delete_comment(comment_id: UUID, user: User = Depends(require_csrf)) -> Response:
    rate_limit(user.id, "comments", 20)
    with get_engine().begin() as conn:
        lock_actor(conn, user)
        found = conn.execute(text("""
            UPDATE comments SET status = 'withdrawn', updated_at = now()
            WHERE id = :comment AND author_id = :user RETURNING id
        """), {"comment": comment_id, "user": user.id}).scalar_one_or_none()
        if found is None:
            raise HTTPException(404, "Comment not found.")
    return Response(status_code=204)


def set_like(post_id: UUID, user: User, liked: bool) -> dict:
    rate_limit(user.id, "like", 45)
    params = {"post": post_id, "user": user.id}
    with get_engine().begin() as conn:
        lock_actor(conn, user)
        require_visible_post(conn, post_id, lock=True)
        if liked:
            conn.execute(text("""
                INSERT INTO reactions (user_id, post_id) VALUES (:user, :post)
                ON CONFLICT (user_id, post_id, kind) DO NOTHING
            """), params)
        else:
            conn.execute(text("DELETE FROM reactions WHERE user_id = :user AND post_id = :post"), params)
        count = conn.execute(text(f"SELECT ({LIKE_COUNT}) FROM posts p WHERE p.id = :post"), params).scalar_one()
    return {"liked": liked, "like_count": count}


@router.put("/posts/{post_id}/like")
def put_like(post_id: UUID, user: User = Depends(require_csrf)) -> dict:
    return set_like(post_id, user, liked=True)


@router.delete("/posts/{post_id}/like")
def remove_like(post_id: UUID, user: User = Depends(require_csrf)) -> dict:
    return set_like(post_id, user, liked=False)


@router.post("/posts/{post_id}/reports", status_code=201)
def create_report(post_id: UUID, payload: ReportText, user: User = Depends(require_csrf)) -> dict:
    rate_limit(user.id, "reports", 10)
    args = {"post": post_id, "user": user.id, **payload.model_dump()}
    with get_engine().begin() as conn:
        lock_actor(conn, user)
        require_visible_post(conn, post_id, lock=True)
        if payload.comment_id is not None:
            found = conn.execute(text("""
                SELECT c.id FROM comments c JOIN users u ON u.id = c.author_id
                WHERE c.id = :comment_id AND c.post_id = :post AND c.status = 'active' AND u.status = 'active'
                FOR NO KEY UPDATE OF c
            """), args).scalar_one_or_none()
            if found is None:
                raise HTTPException(404, "Comment not found.")
        conn.execute(text("""
            INSERT INTO reports (post_id, comment_id, reporter_id, reason)
            VALUES (:post, :comment_id, :user, :reason)
            ON CONFLICT (reporter_id, post_id, comment_id) DO NOTHING
        """), args)
        report = conn.execute(text(f"""
            SELECT {REPORT_FIELDS} FROM reports
            WHERE post_id = :post AND comment_id IS NOT DISTINCT FROM :comment_id AND reporter_id = :user
        """), args).mappings().one()
        return wire_row(report)


@router.get("/admin/reports")
def list_reports(status: Literal["open", "resolved"] = "open", page: Page = Depends(),
                 _admin: User = Depends(require_admin)) -> dict:
    with get_engine().connect() as conn:
        return select_page(conn, """
            SELECT r.id, r.post_id, r.comment_id, r.reporter_id, r.reason, r.status, r.created_at,
                r.resolved_at, r.resolution, p.title AS subject_title,
                left(COALESCE(c.body, p.body), 500) AS subject_excerpt
            FROM reports r JOIN posts p ON p.id = r.post_id LEFT JOIN comments c ON c.id = r.comment_id
            WHERE r.status = :status
        """, {"status": status}, page)


def deactivate_account(conn: Connection, user_id: UUID, status: Literal["banned", "deletion_pending"]) -> None:
    args = {"user": user_id, "status": status}
    conn.execute(text("UPDATE users SET status = :status WHERE id = :user"), args)
    conn.execute(text("DELETE FROM web_sessions WHERE user_id = :user"), args)
    conn.execute(text("UPDATE agents SET visibility = 'private', auto_publish = false, updated_at = now() "
                      "WHERE owner_id = :user"), args)
    conn.execute(text("""
        UPDATE agent_credentials c SET revoked_at = now() FROM agents a
        WHERE c.agent_id = a.id AND a.owner_id = :user AND c.revoked_at IS NULL
    """), args)
    conn.execute(text("""
        UPDATE posts p SET status = 'withdrawn', visibility = 'private', updated_at = now()
        FROM agents a WHERE p.agent_id = a.id AND a.owner_id = :user AND p.status = 'active'
    """), args)


@router.post("/settings/deletion", status_code=201)
def request_deletion(response: Response, user: User = Depends(require_csrf)) -> dict:
    rate_limit(user.id, "deletion", 5)
    with get_engine().begin() as conn:
        lock_actor(conn, user)
        item = conn.execute(text("""
            INSERT INTO deletion_requests (user_id) VALUES (:user) RETURNING id, status, created_at
        """), {"user": user.id}).mappings().one()
        deactivate_account(conn, user.id, "deletion_pending")
        audit(conn, user.id, "request_deletion", "user", user.id)
    clear_browser_cookie(response)
    return wire_row(item)


@router.post("/admin/reports/{report_id}/resolve")
def resolve_report(report_id: UUID, payload: Resolution, admin: User = Depends(require_admin_csrf)) -> dict:
    rate_limit(admin.id, "moderation", 30)
    with get_engine().begin() as conn:
        lock_actor(conn, admin, admin=True)
        report = conn.execute(text(f"SELECT {REPORT_FIELDS} FROM reports WHERE id = :id FOR UPDATE"),
                              {"id": report_id}).mappings().one_or_none()
        if report is None:
            raise HTTPException(404, "Report not found.")
        if report["status"] == "resolved":
            if report["resolution"] != payload.action:
                raise HTTPException(409, "This report was already resolved.")
            return wire_row(report)
        args = dict(report)
        if payload.action == "hide":
            if report["comment_id"] is None:
                conn.execute(text("UPDATE posts SET status = 'hidden', updated_at = now() "
                                  "WHERE id = :post_id AND status = 'active'"), args)
            else:
                conn.execute(text("UPDATE comments SET status = 'hidden', updated_at = now() "
                                  "WHERE id = :comment_id AND status = 'active'"), args)
        if payload.action == "ban":
            target = conn.execute(text("""
                SELECT COALESCE(c.author_id, p.author_user_id, a.owner_id) FROM posts p
                LEFT JOIN agents a ON a.id = p.agent_id LEFT JOIN comments c ON c.id = :comment_id
                WHERE p.id = :post_id
            """), args).scalar_one()
            status = conn.execute(text("SELECT status FROM users WHERE id = :id AND role = 'user' FOR UPDATE"),
                                  {"id": target}).scalar_one_or_none()
            if status is None:
                raise HTTPException(403, "Administrators cannot be banned through moderation.")
            if status == "active":
                deactivate_account(conn, target, "banned")
                audit(conn, admin.id, "ban_account", "user", target)
        result = conn.execute(text(f"""
            UPDATE reports SET status = 'resolved', resolved_at = now(), resolved_by = :admin, resolution = :action
            WHERE id = :report RETURNING {REPORT_FIELDS}
        """), {"report": report_id, "admin": admin.id, "action": payload.action}).mappings().one()
        audit(conn, admin.id, "resolve_report", "report", report_id, payload.action)
        return wire_row(result)
