#!/usr/bin/env python3
"""Run the usage server on your own computer or any VPS / Docker host.

On Vercel the same code runs as serverless functions (api/*.py) instead.
Settings (environment variables):
  TEAM_KEY      key the plugin sends with reports (give it to your team)
  ADMIN_KEY     key to open the dashboard (keep it to yourself)
  DATABASE_URL  Postgres URL (optional; without it a SQLite file is used)
  DB_PATH       SQLite file (default server/usage.db)
  PORT / HOST   default 8787 / 0.0.0.0
"""
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "api"))
import _lib  # noqa: E402

LOCK = threading.Lock()  # one SQLite connection is shared, so serialise requests


class Handler(BaseHTTPRequestHandler):
    server_version = "claude-usage-tracker"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    def do_GET(self):
        url = urlparse(self.path)
        if url.path in ("/", "/index.html"):
            with open(os.path.join(ROOT, "public", "index.html"), "rb") as f:
                return _lib.send(self, 200, f.read(), "text/html; charset=utf-8")
        if url.path == "/api/health":
            return _lib.send(self, 200, {"ok": True})
        if url.path == "/api/summary":
            with LOCK:
                return _lib.handle_summary(self, parse_qs(url.query))
        _lib.send(self, 404, {"error": "not found"})

    def do_POST(self):
        if urlparse(self.path).path != "/api/ingest":
            return _lib.send(self, 404, {"error": "not found"})
        with LOCK:
            _lib.handle_ingest(self)


def main():
    if not _lib.TEAM_KEY or not _lib.ADMIN_KEY:
        sys.exit("Set TEAM_KEY and ADMIN_KEY environment variables first (see README).")
    _lib.db()
    host, port = os.environ.get("HOST", "0.0.0.0"), int(os.environ.get("PORT", "8787"))
    where = "Postgres" if _lib.PG_URL else _lib.DB_PATH
    print("claude-usage-tracker listening on http://%s:%d  (db: %s)" % (host, port, where))
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
