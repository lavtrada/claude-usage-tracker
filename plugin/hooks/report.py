#!/usr/bin/env python3
"""claude-usage-tracker client.

Reads Claude Code session logs on this computer, extracts token counts for each
Claude reply, and sends them to the team usage server. Only numbers and
metadata are sent (your name, the email of the Claude account you are signed in
to, computer name, model, token counts, time, session id, project folder name);
prompts, replies and code never leave the computer.

Modes:
  (no args)    hook mode: reads the hook JSON from stdin, reports this session
  --sync       report every session log on this computer (backfill)
  --status     print settings, pending count and a server connection check
"""
import glob
import json
import os
import socket
import sqlite3
import sys
import time
import urllib.error
import urllib.request

DEFAULT_SERVER = "https://claude-usage-tracker.vercel.app"
BATCH = 500
TIMEOUT = 5


# ---------------------------------------------------------------- settings
# USAGE_TRACKER_<NAME> env var > plugin option (CLAUDE_PLUGIN_OPTION_<NAME>).
def setting(name, default=""):
    for var in ("USAGE_TRACKER_" + name.upper(), "CLAUDE_PLUGIN_OPTION_" + name,
                "CLAUDE_PLUGIN_OPTION_" + name.upper()):
        value = os.environ.get(var)
        if value is not None and value.strip():
            return value.strip()
    return default


def user_name():
    name = setting("user_name")
    if name:
        return name
    try:
        import subprocess
        out = subprocess.run(["git", "config", "--global", "user.name"],
                             capture_output=True, text=True, timeout=3).stdout.strip()
        if out:
            return out
    except Exception:
        pass
    return os.environ.get("USER") or os.environ.get("USERNAME") or socket.gethostname()


def claude_settings():
    """Claude Code's own settings file (~/.claude.json), or {}."""
    home = os.path.expanduser("~")
    candidates = []
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        candidates.append(os.path.join(os.environ["CLAUDE_CONFIG_DIR"], ".claude.json"))
    candidates += [os.path.join(home, ".claude.json"), os.path.join(home, ".claude", ".claude.json")]
    for path in candidates:
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("oauthAccount"):
                return data
        except (OSError, ValueError):
            continue
    return {}


def plan_limits():
    """The plan-limit percentages Claude Code last fetched for /usage (5-hour session
    and weekly), or None. This is Claude Code's internal cache, so read it defensively."""
    try:
        data = claude_settings()
        cache = data.get("cachedUsageUtilization") or {}
        account_uuid = (data.get("oauthAccount") or {}).get("accountUuid")
        if cache.get("accountUuid") and account_uuid and cache["accountUuid"] != account_uuid:
            return None  # cached for a different login
        util = cache.get("utilization") or {}
        out = {}
        for key in ("five_hour", "seven_day"):
            v = util.get(key) or {}
            pct = v.get("utilization_precise")
            if pct is None:
                pct = v.get("utilization")
            if isinstance(pct, (int, float)) and v.get("resets_at"):
                out[key] = {"percent": float(pct), "resets_at": str(v["resets_at"])}
        fetched = cache.get("fetchedAtMs")
        if not out or not isinstance(fetched, (int, float)):
            return None
        out["fetched_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(fetched / 1000))
        return out
    except Exception:
        return None


def account_email():
    """Email of the Claude account this computer is signed in to (from Claude Code's
    own settings file). Empty when Claude Code uses an API key instead of a login."""
    override = setting("account_email")
    if override:
        return override.lower()
    email = ((claude_settings().get("oauthAccount") or {}).get("emailAddress") or "").strip()
    return email.lower()


def share_projects():
    return setting("share_project_names", "true").lower() not in ("0", "false", "no", "off")


def data_dir():
    d = os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.join(
        os.path.expanduser("~"), ".claude", "usage-tracker")
    os.makedirs(d, exist_ok=True)
    return d


def projects_dir():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(base, "projects")


# ---------------------------------------------------------------- local state
def open_db():
    db = sqlite3.connect(os.path.join(data_dir(), "state.db"), timeout=10)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, offset INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS sent (id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS pending (id TEXT PRIMARY KEY, event TEXT NOT NULL);
    """)
    return db


# ---------------------------------------------------------------- parsing
def event_from_line(entry, is_subagent, fallback_session):
    """Turn one transcript line into a usage event, or None."""
    if entry.get("type") != "assistant":
        return None
    msg = entry.get("message") or {}
    usage = msg.get("usage")
    model = msg.get("model") or ""
    msg_id = msg.get("id") or entry.get("requestId")
    if not usage or not msg_id or model.startswith("<"):  # "<synthetic>" = no API call
        return None
    cc = usage.get("cache_creation") or {}
    write_total = int(usage.get("cache_creation_input_tokens") or 0)
    write_1h = int(cc.get("ephemeral_1h_input_tokens") or 0)
    write_5m = int(cc.get("ephemeral_5m_input_tokens") or max(write_total - write_1h, 0))
    cwd = entry.get("cwd") or ""
    return {
        "id": msg_id,
        "session_id": entry.get("sessionId") or fallback_session,
        "ts": entry.get("timestamp") or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "model": model,
        "speed": usage.get("speed") or "standard",
        "input_tokens": int(usage.get("input_tokens") or 0),
        "output_tokens": int(usage.get("output_tokens") or 0),
        "cache_read_tokens": int(usage.get("cache_read_input_tokens") or 0),
        "cache_write_5m_tokens": write_5m,
        "cache_write_1h_tokens": write_1h,
        "project": os.path.basename(cwd.rstrip("/\\")) if (cwd and share_projects()) else "",
        "subagent": bool(is_subagent or entry.get("isSidechain")),
        "version": entry.get("version") or "",
    }


def scan_file(db, path):
    """Read new complete lines of a transcript since the last run into `pending`."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return 0
    row = db.execute("SELECT offset FROM files WHERE path=?", (path,)).fetchone()
    offset = row[0] if row else 0
    if offset > size:  # file was rewritten
        offset = 0
    if offset == size:
        return 0
    is_subagent = os.sep + "subagents" + os.sep in path
    session = os.path.splitext(os.path.basename(path))[0]
    added = 0
    with open(path, "rb") as f:
        f.seek(offset)
        data = f.read()
    end = data.rfind(b"\n")
    if end < 0:
        return 0  # no complete line yet
    for raw in data[:end].split(b"\n"):
        if b'"usage"' not in raw:
            continue
        try:
            ev = event_from_line(json.loads(raw), is_subagent, session)
        except (ValueError, TypeError, AttributeError):
            continue
        if not ev:
            continue
        if db.execute("SELECT 1 FROM sent WHERE id=?", (ev["id"],)).fetchone():
            continue
        cur = db.execute("INSERT OR IGNORE INTO pending (id, event) VALUES (?, ?)",
                         (ev["id"], json.dumps(ev)))
        added += cur.rowcount
    db.execute("INSERT OR REPLACE INTO files (path, offset) VALUES (?, ?)",
               (path, offset + end + 1))
    db.commit()
    return added


def session_files(transcript_path, session_id):
    files = [transcript_path] if transcript_path else []
    if transcript_path and session_id:
        sub = os.path.join(os.path.dirname(transcript_path), session_id, "subagents")
        files += glob.glob(os.path.join(sub, "*.jsonl"))
    return [f for f in files if os.path.isfile(f)]


# ---------------------------------------------------------------- sending
def post(url, payload):
    req = urllib.request.Request(
        url.rstrip("/") + "/api/ingest",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "User-Agent": "claude-usage-tracker/1.2"},
        method="POST")
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read() or b"{}")


def flush(db, deadline=None):
    """Send pending events. Returns (sent_count, error or None)."""
    url = setting("server_url", DEFAULT_SERVER)
    account = account_email()
    if not account:
        return 0, ("no Claude account email found: sign in to Claude Code with /login "
                   "(usage from an API key can't be grouped by email)")
    total = 0
    first = True
    while True:
        if deadline and time.time() > deadline:
            return total, None
        rows = db.execute("SELECT id, event FROM pending LIMIT ?", (BATCH,)).fetchall()
        if not rows and not first:
            return total, None
        limits = plan_limits() if first else None
        first = False
        if not rows and not limits:
            return total, None
        try:
            post(url, {"user": user_name(), "account": account,
                            "device": socket.gethostname(), "limits": limits,
                            "events": [json.loads(e) for _, e in rows]})
        except urllib.error.HTTPError as e:
            return total, "server answered HTTP %d" % e.code
        except Exception as e:  # offline, DNS, timeout: keep for next time
            return total, "could not reach server: %s" % e
        ids = [(i,) for i, _ in rows]
        db.executemany("INSERT OR IGNORE INTO sent (id) VALUES (?)", ids)
        db.executemany("DELETE FROM pending WHERE id=?", ids)
        db.commit()
        total += len(rows)


# ---------------------------------------------------------------- modes
def hook_mode():
    try:
        hook = json.load(sys.stdin)
    except Exception:
        return
    db = open_db()
    for f in session_files(hook.get("transcript_path"), hook.get("session_id")):
        scan_file(db, f)
    _, err = flush(db, deadline=time.time() + 8)
    err_file = os.path.join(data_dir(), "last_error.txt")
    if err:
        with open(err_file, "w") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + err + "\n")
    elif os.path.exists(err_file):
        os.remove(err_file)


def sync_mode():
    db = open_db()
    files = glob.glob(os.path.join(projects_dir(), "**", "*.jsonl"), recursive=True)
    found = sum(scan_file(db, f) for f in files)
    sent, err = flush(db)
    print("Scanned %d session logs, found %d new replies, sent %d." % (len(files), found, sent))
    if err:
        print("Not everything was sent: " + err + ". It will retry after your next reply.")


def status_mode():
    db = open_db()
    pending = db.execute("SELECT COUNT(*) FROM pending").fetchone()[0]
    sent = db.execute("SELECT COUNT(*) FROM sent").fetchone()[0]
    url = setting("server_url", DEFAULT_SERVER)
    print("Reporting as:   %s" % user_name())
    print("Claude account: %s" % (account_email() or "(none found: using an API key?)"))
    print("Server:         %s" % url)
    print("Project names:  %s" % ("shared" if share_projects() else "hidden"))
    lim = plan_limits()
    if lim:
        print("Plan limits:    session %.0f%%, week %.0f%% (as of %s UTC)" % (
            lim.get("five_hour", {}).get("percent", 0), lim.get("seven_day", {}).get("percent", 0),
            lim["fetched_at"].replace("T", " ")[:16]))
    else:
        print("Plan limits:    not available yet (run /usage in Claude Code once)")
    print("Replies sent:   %d" % sent)
    print("Waiting to send: %d" % pending)
    err_file = os.path.join(data_dir(), "last_error.txt")
    if os.path.exists(err_file):
        print("Last error:     " + open(err_file).read().strip())
    if url:
        try:
            with urllib.request.urlopen(url.rstrip("/") + "/api/health", timeout=TIMEOUT) as r:
                print("Connection:     OK (%s)" % r.status)
        except Exception as e:
            print("Connection:     FAILED (%s)" % e)


def main():
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        if arg == "--sync":
            sync_mode()
        elif arg == "--status":
            status_mode()
        else:
            hook_mode()
    except Exception as e:  # never break the user's Claude session
        if arg:
            print("usage-tracker error: %s" % e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
