"""First-party public-page counts and aggregate signup-cohort reporting."""

import argparse
import json
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal, get_args

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import text

from .db import get_engine
from .identity_auth import public_origin, require_admin
from .identity_common import BrowserRoute

Source = Literal[
    "direct", "reddit_mcp", "reddit_claudecode", "reddit", "finrl", "github", "v2ex",
    "hackernews", "x", "linkedin", "search", "ai", "other", "qa",
]
ReportDays = Literal["1", "7", "30"]
METRICS = ("pageviews", "visitor_days", "connect_views", "signups", "first_trainers")
router = APIRouter(prefix="/internal", route_class=BrowserRoute, include_in_schema=False)


class View(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    page: Literal["/", "/connect", "/docs", "/worlds", "/research"]
    source: Source
    can_store: bool


def utc_today() -> date:
    return datetime.now(UTC).date()


def opted_out(request: Request) -> bool:
    signals = request.headers.getlist("dnt") + request.headers.getlist("sec-gpc")
    return any(token.strip() == "1" for value in signals for token in value.split(","))


def marker_name(secure: bool) -> str:
    return "__Host-aw_traffic" if secure else "aw_traffic"


def marked_source(request: Request, day: date, secure: bool) -> str | None:
    value = request.cookies.get(marker_name(secure), "")
    stamp, _, source = value.partition(".")
    return source if stamp == day.isoformat() and source in get_args(Source) else None


def signup_source(request: Request) -> str | None:
    if opted_out(request):
        return None
    return marked_source(request, utc_today(), public_origin().startswith("https://")) or "unattributed"


async def view_payload(request: Request) -> View:
    if request.headers.getlist("origin") != [public_origin()]:
        raise HTTPException(403, "This request must come from the AlphaWorlds site.")
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "A JSON body is required.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 512:
            raise HTTPException(413, "The request body is too large.")
        body.extend(chunk)
    try:
        return View.model_validate_json(body)
    except ValidationError:
        raise HTTPException(422, "The traffic fields are invalid.") from None


@router.post("/traffic/view", status_code=204)
def record_view(request: Request, view: Annotated[View, Depends(view_payload)]) -> Response:
    response = Response(status_code=204)
    if opted_out(request):
        return response
    day = utc_today()
    secure = public_origin().startswith("https://")
    first_source = marked_source(request, day, secure)
    new_visitor = view.can_store and first_source is None
    source = first_source or view.source
    with get_engine().begin() as conn:
        conn.execute(text("""
            INSERT INTO traffic_daily (day, source, page, pageviews, visitor_days)
            VALUES (:day, :source, :page, 1, :visitor)
            ON CONFLICT (day, source, page) DO UPDATE SET
                pageviews = traffic_daily.pageviews + 1,
                visitor_days = traffic_daily.visitor_days + EXCLUDED.visitor_days
        """), {"day": day, "source": source, "page": view.page, "visitor": int(new_visitor)})
    if new_visitor:
        # Every browser in this day/channel receives the same value. Rejected writes or
        # concurrent first visits before a cookie arrives can overcount visitor-days.
        response.set_cookie(marker_name(secure), f"{day.isoformat()}.{source}",
                            expires=datetime.combine(day + timedelta(days=1), time.min, UTC),
                            path="/", secure=secure, httponly=True, samesite="lax")
    return response


def traffic_report(days: int) -> dict:
    through = utc_today()
    start = through - timedelta(days=days - 1)
    with get_engine().connect() as conn:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        rows = conn.execute(text("""
            WITH visits AS (
                SELECT source, sum(pageviews)::bigint AS pageviews, sum(visitor_days)::bigint AS visitor_days,
                    coalesce(sum(pageviews) FILTER (WHERE page = '/connect'), 0)::bigint AS connect_views
                FROM traffic_daily WHERE day BETWEEN :start AND :through AND source <> 'qa'
                GROUP BY source
            ), cohorts AS (
                SELECT u.signup_source AS source, count(*) AS signups, count(*) FILTER (WHERE EXISTS (
                    SELECT 1 FROM agents g JOIN assignments a ON a.agent_id = g.id
                    JOIN evaluations e ON e.assignment_id = a.id
                    WHERE g.owner_id = u.id AND e.mode = 'training' AND e.status = 'completed'
                )) AS first_trainers
                FROM users u WHERE u.created_at >= :begin_utc AND u.created_at < :end_utc
                    AND u.signup_source <> 'qa'
                GROUP BY u.signup_source
            )
            SELECT source, coalesce(pageviews, 0) AS pageviews, coalesce(visitor_days, 0) AS visitor_days,
                coalesce(connect_views, 0) AS connect_views, coalesce(signups, 0) AS signups,
                coalesce(first_trainers, 0) AS first_trainers
            FROM visits FULL JOIN cohorts USING (source) ORDER BY pageviews DESC, source
        """), {"start": start, "through": through, "begin_utc": datetime.combine(start, time.min, UTC),
               "end_utc": datetime.combine(through + timedelta(days=1), time.min, UTC)}).mappings().all()
    channels = [dict(row) for row in rows]
    totals = {field: sum(row[field] for row in channels) for field in METRICS}
    return {"days": days, "from_date": start.isoformat(), "through_date": through.isoformat(),
            "totals": totals, "channels": channels}


@router.get("/admin/traffic", dependencies=[Depends(require_admin)])
def admin_traffic(days: ReportDays = "7") -> dict:
    return traffic_report(int(days))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Read aggregate AlphaWorlds traffic for UTC calendar days.",
        epilog="Visitor-days count first cookie-enabled views. Concurrent first views or rejected cookies "
               "can count the same browser more than once.",
    )
    parser.add_argument("--days", choices=get_args(ReportDays), default="7")
    print(json.dumps(traffic_report(int(parser.parse_args().days))))


if __name__ == "__main__":
    main()
