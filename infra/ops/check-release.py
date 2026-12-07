"""Run on the candidate API without ingress, with submission/generation workers stopped."""
import http.client
import os
from urllib.parse import urlsplit

from sqlalchemy import text
from alphaworlds_core.scoring import EVALUATOR_VERSION
from aw_api.db import get_engine


with get_engine().connect() as conn:
    params = {"version": EVALUATOR_VERSION}
    active = conn.scalar(text("""
        SELECT count(*) FROM jobs j JOIN evaluations e ON e.id=j.target_id
        WHERE j.type='evaluate' AND j.status IN ('queued','retry_wait','running')
          AND e.evaluator_version <> :version
    """), params)
    open_batches = conn.scalar(text("""
        SELECT count(*) FROM evaluation_batches WHERE evaluator_version <> :version AND status='open'
    """), params)
print(f"Other evaluator versions: outstanding jobs={active}, open cohorts={open_batches}", flush=True)
if active:
    raise SystemExit("Drain the outstanding jobs with their matching evaluator before admission")

for peer, port, route, expected in [
    ("localhost", 8000, "/health/live", 200), ("localhost", 8000, "/health/ready", 200),
    ("web", 3000, "/", 200), ("localhost", 8000, "/mcp", 401),
]:
    conn = http.client.HTTPConnection(peer, port, timeout=8)
    headers = {"Host": urlsplit(os.environ["PUBLIC_BASE_URL"]).netloc}
    body = None
    if route == "/mcp":
        headers.update({"Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
        body = b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
    conn.request("POST" if body else "GET", route, body, headers)
    status = conn.getresponse().status
    conn.close()
    if status != expected:
        raise SystemExit(f"Candidate {route}: expected {expected}, got {status}")
