#!/usr/bin/env python3
"""Run the usage server on your own computer, a VPS or Docker.

On Vercel the same app (app.py) runs as a serverless function.
Settings (environment variables):
  TEAM_KEY      key the plugin sends with reports (give it to your team)
  ADMIN_KEY     key to open the dashboard (keep it to yourself)
  DATABASE_URL  Postgres URL (optional; without it a SQLite file is used)
  DB_PATH       SQLite file (default server/usage.db)
  PORT / HOST   default 8787 / 0.0.0.0
"""
import os
import sys
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import app  # noqa: E402
from usage_tracker import core  # noqa: E402


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


def main():
    if not core.TEAM_KEY or not core.ADMIN_KEY:
        sys.exit("Set TEAM_KEY and ADMIN_KEY environment variables first (see README).")
    core.db()
    host, port = os.environ.get("HOST", "0.0.0.0"), int(os.environ.get("PORT", "8787"))
    where = "Postgres" if core.PG_URL else core.DB_PATH
    print("claude-usage-tracker listening on http://%s:%d  (db: %s)" % (host, port, where))
    make_server(host, port, app, server_class=ThreadingWSGIServer,
                handler_class=WSGIRequestHandler).serve_forever()


if __name__ == "__main__":
    main()
