"""Validation and stable pagination shared by browser identity routes."""

import base64
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import Connection, text


PRIVATE_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
MAX_BROWSER_BODY_BYTES = 192 * 1024


class BrowserRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            received = 0

            async def bounded_receive():
                nonlocal received
                message = await request.receive()
                received += len(message.get("body", b""))
                if received > MAX_BROWSER_BODY_BYTES:
                    raise HTTPException(413, "The request body is too large.")
                return message

            try:
                response = await handler(Request(request.scope, receive=bounded_receive))
            except RequestValidationError:
                raise HTTPException(422, "The request fields are invalid.", headers=PRIVATE_HEADERS) from None
            except StarletteHTTPException as error:
                error.headers = {**PRIVATE_HEADERS, **(error.headers or {})}
                raise
            response.headers.update(PRIVATE_HEADERS)
            return response

        return handle


class BrowserInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("*", mode="after")
    @classmethod
    def valid_text(cls, value):
        if isinstance(value, str):
            value.encode("utf-8")
            if "\x00" in value:
                raise ValueError("Text cannot contain null characters.")
        return value


class Page:
    def __init__(self, limit: Annotated[int, Query(ge=1, le=100)] = 25,
                 cursor: Annotated[str | None, Query(max_length=160)] = None):
        self.limit = limit
        self.before_time: datetime | None = None
        self.before_id: UUID | None = None
        if cursor is not None:
            try:
                decoded = base64.b64decode(cursor, altchars=b"-_", validate=True).decode("ascii")
                timestamp, row_id = decoded.split("|")
                self.before_time = datetime.fromisoformat(timestamp)
                self.before_id = UUID(row_id)
                if self.before_time.tzinfo is None:
                    raise ValueError
            except (ValueError, OverflowError):
                raise HTTPException(422, "The pagination cursor is invalid.") from None


def select_page(conn: Connection, sql: str, args: dict, page: Page) -> dict:
    if page.before_time is not None:
        sql = f"SELECT * FROM ({sql}) AS page_rows WHERE (created_at, id) < (:before_time, :before_id)"
    rows = conn.execute(text(f"{sql} ORDER BY created_at DESC, id DESC LIMIT :page_limit"), {
        **args, "before_time": page.before_time, "before_id": page.before_id, "page_limit": page.limit + 1,
    }).mappings().all()
    cursor = None
    if len(rows) > page.limit:
        last = rows[page.limit - 1]
        stamp = last["created_at"].astimezone(timezone.utc).isoformat()
        cursor = base64.urlsafe_b64encode(f"{stamp}|{last['id']}".encode("ascii")).decode("ascii")
    return {"items": [wire_row(row) for row in rows[:page.limit]], "next_cursor": cursor}


def wire_row(row) -> dict:
    return {
        key: value.astimezone(timezone.utc) if isinstance(value, datetime) else value
        for key, value in row.items()
    }


def audit(conn: Connection, actor_id: UUID, action: str, subject_type: str, subject_id: UUID,
          reason: str | None = None) -> None:
    conn.execute(text("""
        INSERT INTO audit_events (actor_id, action, subject_type, subject_id, reason)
        VALUES (:actor, :action, :subject_type, :subject, :reason)
    """), {"actor": actor_id, "action": action, "subject_type": subject_type, "subject": subject_id,
           "reason": reason})
