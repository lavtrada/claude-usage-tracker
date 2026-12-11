"""Shared logic for the usage server: pricing, validation, storage, summaries.

Storage: Postgres when DATABASE_URL (or POSTGRES_URL) is set, as on Vercel;
otherwise a local SQLite file (DB_PATH, default server/usage.db).
"""
import hmac
import json
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEAM_KEY = os.environ.get("TEAM_KEY", "")
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
PG_URL = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL") or ""
DB_PATH = os.environ.get("DB_PATH", os.path.join(ROOT, "server", "usage.db"))
MAX_BODY = 4 * 1024 * 1024   # Vercel caps request bodies at 4.5 MB
MAX_EVENTS = 2000

# USD per 1M tokens: (input, output, cache read). API list prices, used only to
# estimate an "API-equivalent" cost so people can be compared. Cache writes
# cost 1.25x input (5-minute) or 2x input (1-hour). Fast mode doubles the rate.
# Longest matching prefix wins.
PRICES = {
    "claude-fable-5-2": (8.00, 40.00, 0.20),
    "claude-mythos-5-2": (8.00, 40.00, 0.20),
    "claude-fable-5": (10.00, 50.00, 1.00),
    "claude-mythos-5": (10.00, 50.00, 1.00),
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-opus-5": (5.00, 25.00, 0.50),
    "claude-opus-4": (5.00, 25.00, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-sonnet-5": (2.00, 10.00, 0.20),
    "claude-sonnet-4": (3.00, 15.00, 0.30),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-haiku-4": (1.00, 5.00, 0.10),
    "claude-3": (3.00, 15.00, 0.30),
}
DEFAULT_PRICE = (4.00, 20.00, 0.20)


def price_for(model):
    best = None
    for prefix in PRICES:
        if model.startswith(prefix) and (best is None or len(prefix) > len(best)):
            best = prefix
    return PRICES[best] if best else DEFAULT_PRICE


def estimate_cost(ev):
    p_in, p_out, p_read = price_for(ev["model"])
    mult = 2.0 if ev.get("speed") == "fast" else 1.0
    usd = (ev["input_tokens"] * p_in + ev["output_tokens"] * p_out
           + ev["cache_read_tokens"] * p_read
           + ev["cache_write_5m_tokens"] * p_in * 1.25
           + ev["cache_write_1h_tokens"] * p_in * 2.0) / 1e6
    return round(usd * mult, 6)


def key_ok(given, expected):
    return bool(expected) and hmac.compare_digest((given or "").encode(), expected.encode())


# ---------------------------------------------------------------- database
SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    "user" TEXT NOT NULL,
    session_id TEXT,
    ts TEXT NOT NULL,
    day TEXT NOT NULL,
    model TEXT,
    speed TEXT,
    input_tokens BIGINT, output_tokens BIGINT, cache_read_tokens BIGINT,
    cache_write_5m_tokens BIGINT, cache_write_1h_tokens BIGINT,
    cost_usd DOUBLE PRECISION,
    project TEXT,
    subagent INTEGER,
    received_at TEXT,
    account TEXT,
    device TEXT
);
CREATE INDEX IF NOT EXISTS events_day ON events(day);
CREATE INDEX IF NOT EXISTS events_user ON events("user");
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
"""

_conn = None


class DB:
    """Tiny wrapper so the same SQL (with ? placeholders) runs on both backends."""

    def __init__(self):
        if PG_URL:
            import psycopg
            self.pg = True
            self.conn = psycopg.connect(PG_URL, autocommit=True, connect_timeout=10)
            self.conn.execute(SCHEMA)
            for col in ("account", "device"):     # databases created before these columns
                self.conn.execute("ALTER TABLE events ADD COLUMN IF NOT EXISTS %s TEXT" % col)
            self.conn.execute("CREATE INDEX IF NOT EXISTS events_account ON events(account)")
        else:
            self.pg = False
            os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
            self.conn = sqlite3.connect(DB_PATH, timeout=15, check_same_thread=False)
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.executescript(SCHEMA)
            have = {r[1] for r in self.conn.execute("PRAGMA table_info(events)")}
            for col in ("account", "device"):
                if col not in have:
                    self.conn.execute("ALTER TABLE events ADD COLUMN %s TEXT" % col)
            self.conn.execute("CREATE INDEX IF NOT EXISTS events_account ON events(account)")

    def sql(self, s):
        return s.replace("?", "%s") if self.pg else s

    def rows(self, s, *args):
        cur = self.conn.execute(self.sql(s), args)
        cols = [c[0] for c in cur.description]
        return [{k: (float(v) if type(v).__name__ == "Decimal" else v)
                 for k, v in zip(cols, r)} for r in cur.fetchall()]

    def insert_events(self, rows):
        cols = ("id", "user", "session_id", "ts", "day", "model", "speed", "input_tokens",
                "output_tokens", "cache_read_tokens", "cache_write_5m_tokens",
                "cache_write_1h_tokens", "cost_usd", "project", "subagent", "received_at",
                "account", "device")
        names = ", ".join('"user"' if c == "user" else c for c in cols)
        marks = ", ".join("?" for _ in cols)
        values = [tuple(r[c] for c in cols) for r in rows]
        if not values:
            return 0
        if self.pg:
            sql = "INSERT INTO events (%s) VALUES (%s) ON CONFLICT (id) DO NOTHING" % (names, marks)
            with self.conn.cursor() as cur:
                cur.executemany(self.sql(sql), values)
                return cur.rowcount
        cur = self.conn.executemany(
            "INSERT OR IGNORE INTO events (%s) VALUES (%s)" % (names, marks), values)
        self.conn.commit()
        return cur.rowcount


def db():
    global _conn
    if _conn is None:
        _conn = DB()
    return _conn


def reset_connection():
    global _conn
    _conn = None


# ---------------------------------------------------------------- ingest
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")


def clean_event(raw, user, now, account="", device=""):
    if not isinstance(raw, dict):
        return None
    ev_id = str(raw.get("id") or "")[:128]
    ts = str(raw.get("ts") or "")[:40]
    if not ev_id or not TS_RE.match(ts):
        return None

    def n(key):
        try:
            return max(0, min(int(raw.get(key) or 0), 10**9))
        except (TypeError, ValueError):
            return 0
    ev = {
        "id": ev_id, "user": user,
        "session_id": str(raw.get("session_id") or "")[:128],
        "ts": ts, "day": ts[:10],
        "model": str(raw.get("model") or "unknown")[:80],
        "speed": "fast" if raw.get("speed") == "fast" else "standard",
        "input_tokens": n("input_tokens"), "output_tokens": n("output_tokens"),
        "cache_read_tokens": n("cache_read_tokens"),
        "cache_write_5m_tokens": n("cache_write_5m_tokens"),
        "cache_write_1h_tokens": n("cache_write_1h_tokens"),
        "project": str(raw.get("project") or "")[:120],
        "subagent": 1 if raw.get("subagent") else 0,
        "received_at": now,
        "account": account,
        "device": device,
    }
    ev["cost_usd"] = estimate_cost(ev)
    return ev


def ingest(body):
    if not isinstance(body, dict):
        return None
    user = str(body.get("user") or "").strip()[:80]
    events = body.get("events")
    if not user or not isinstance(events, list) or len(events) > MAX_EVENTS:
        return None
    now = datetime.now(timezone.utc).isoformat()
    account = str(body.get("account") or "").strip().lower()[:254]
    device = str(body.get("device") or "").strip()[:80]
    rows = [e for e in (clean_event(r, user, now, account, device) for r in events) if e]
    return {"accepted": db().insert_events(rows), "received": len(events)}


# ---------------------------------------------------------------- summary
WINDOWS = {"h5": timedelta(hours=5), "d1": timedelta(days=1), "d7": timedelta(days=7)}
TOKENS_SQL = ("SUM(input_tokens + output_tokens + cache_read_tokens + cache_write_5m_tokens "
              "+ cache_write_1h_tokens)")


def windows(d, acct, acct_args):
    """Per-person usage in rolling windows: last 5 hours, 24 hours and 7 days."""
    now = datetime.now(timezone.utc)
    out = {}
    for name, span in WINDOWS.items():
        cutoff = (now - span).strftime("%Y-%m-%dT%H:%M:%S")
        out[name] = d.rows(
            'SELECT "user", SUM(cost_usd) AS cost_usd, COUNT(*) AS replies, '
            '%s AS tokens FROM events WHERE ts >= ?%s GROUP BY "user"' % (TOKENS_SQL, acct),
            cutoff, *acct_args)
    return out


def accounts():
    """Every Claude account seen, with how many people use it."""
    return db().rows("SELECT COALESCE(account, '') AS account, COUNT(DISTINCT \"user\") AS people, "
                     "MAX(ts) AS last_active FROM events GROUP BY COALESCE(account, '') "
                     "ORDER BY last_active DESC")


def summary(days, account=None):
    """Usage for the last `days` days; only one Claude account when `account` is given."""
    start = (datetime.now(timezone.utc) - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    d = db()
    acct, acct_args = ("", ()) if account is None else (" AND COALESCE(account, '') = ?", (account,))
    W = "WHERE day >= ?" + acct          # every query below filters by period (+ account)
    args = (start,) + acct_args
    tok = ("SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens, "
           "SUM(cache_read_tokens) AS cache_read_tokens, "
           "SUM(cache_write_5m_tokens + cache_write_1h_tokens) AS cache_write_tokens, "
           "SUM(cost_usd) AS cost_usd, COUNT(*) AS replies, "
           "COUNT(DISTINCT session_id) AS sessions")
    people = d.rows('SELECT "user", %s, MAX(ts) AS last_active, MAX(device) AS device '
                    'FROM events %s GROUP BY "user" ORDER BY cost_usd DESC' % (tok, W), *args)
    top = {}
    for r in d.rows('SELECT "user", model, SUM(cost_usd) AS c FROM events %s '
                    'GROUP BY "user", model' % W, *args):
        if r["user"] not in top or r["c"] > top[r["user"]][1]:
            top[r["user"]] = (r["model"], r["c"])
    for p in people:
        p["top_model"] = top.get(p["user"], ("", 0))[0]
    all_users_sql = 'SELECT DISTINCT "user" FROM events%s ORDER BY "user"' % (
        " WHERE COALESCE(account, '') = ?" if account is not None else "")
    return {
        "days": days, "start": start, "account": account,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "totals": d.rows('SELECT %s, COUNT(DISTINCT "user") AS people FROM events %s'
                         % (tok, W), *args)[0],
        "people": people,
        "daily": d.rows('SELECT day, "user", SUM(cost_usd) AS cost_usd, %s AS tokens '
                        'FROM events %s GROUP BY day, "user" ORDER BY day' % (TOKENS_SQL, W),
                        *args),
        "models": d.rows("SELECT model, %s FROM events %s GROUP BY model "
                         "ORDER BY cost_usd DESC" % (tok, W), *args),
        "projects": d.rows('SELECT "user", project, %s FROM events %s '
                           "AND project != '' GROUP BY \"user\", project "
                           "ORDER BY cost_usd DESC LIMIT 200" % (tok, W), *args),
        "user_models": d.rows('SELECT "user", model, SUM(cost_usd) AS cost_usd, '
                              'SUM(output_tokens) AS output_tokens, COUNT(*) AS replies '
                              'FROM events %s GROUP BY "user", model '
                              'ORDER BY cost_usd DESC' % W, *args),
        "windows": windows(d, acct, acct_args),
        "all_users": [r["user"] for r in d.rows(all_users_sql, *acct_args)],
        "accounts": accounts(),
    }


# ---------------------------------------------------------------- requests
def handle(method, path, query, headers, body):
    """Route one request. headers: dict with lower-case keys. Returns (status, body, type)."""
    if path in ("/", "/index.html") and method == "GET":
        with open(os.path.join(ROOT, "public", "index.html"), "rb") as f:
            return 200, f.read(), "text/html; charset=utf-8"
    if path == "/api/health":
        return 200, {"ok": True}, None
    if path == "/api/ingest":
        if method != "POST":
            return 405, {"error": "use POST"}, None
        if not TEAM_KEY:
            return 500, {"error": "TEAM_KEY is not configured on the server"}, None
        if not key_ok(headers.get("x-team-key"), TEAM_KEY):
            return 401, {"error": "wrong team key"}, None
        if not body or len(body) > MAX_BODY:
            return 413, {"error": "body too large or empty"}, None
        try:
            data = json.loads(body)
        except ValueError:
            return 400, {"error": "invalid JSON"}, None
        result = _with_retry(lambda: ingest(data))
        if result is None:
            return 400, {"error": "expected {user, events: [...]}"}, None
        return 200, result, None
    if path == "/api/summary" and method == "GET":
        if not ADMIN_KEY:
            return 500, {"error": "ADMIN_KEY is not configured on the server"}, None
        if not key_ok(headers.get("x-admin-key"), ADMIN_KEY):
            return 401, {"error": "wrong admin key"}, None
        try:
            days = max(1, min(int(query.get("days", ["30"])[0]), 365))
        except ValueError:
            days = 30
        account = query.get("account", [None])[0]
        account = account.strip().lower() if account is not None else None
        return 200, _with_retry(lambda: summary(days, account)), None
    return 404, {"error": "not found"}, None


def _with_retry(fn):
    """Serverless containers are reused; a stale DB connection is retried once."""
    try:
        return fn()
    except Exception:
        reset_connection()
        return fn()
