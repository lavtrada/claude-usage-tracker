# Claude usage tracker

See how much Claude Code each person on your team uses. Everyone installs a small
Claude Code plugin. After every Claude reply it sends **token counts only** to
your server, and you watch the totals on a dashboard.

```
teammate's Claude Code ──(plugin: token counts)──► your server ──► dashboard (you)
```

**What is sent:** your name, the email of the Claude account you're signed in to
(read automatically from Claude Code's settings file), your computer's name, model,
token counts (input, output, cache), time, session id, and the name of the project
folder (you can turn that off).
**What is never sent:** prompts, Claude's replies, code, file contents, file paths.

## 1. Put the server online (admin, once)

### Option A: Vercel (recommended)

1. Import this repo in Vercel (**Add New → Project**). No build settings are needed.
   The dashboard is `public/index.html`; the API is one Python app (`app.py` + `usage_tracker/`).
2. In the project, open **Storage → Create Database → Neon (Postgres)** and connect it.
   This sets `DATABASE_URL` for you. Vercel can't store a SQLite file, so a database is required.
3. Under **Settings → Environment Variables**, add `TEAM_KEY` and `ADMIN_KEY`, then redeploy.
   You can make each key with: `python3 -c "import secrets;print(secrets.token_urlsafe(24))"`
4. Open `https://<your-project>.vercel.app`. Sign in with the **Claude account email**
   your team shares and the `ADMIN_KEY` as the password. You'll see everyone using that
   account, one card each. Leave the email empty to see all accounts, or switch accounts
   from the menu at the top.

### Option B: your own computer, a VPS, or Docker

```bash
export TEAM_KEY=... ADMIN_KEY=...
python3 server/server.py            # SQLite file, nothing to install; http://localhost:8787
# or: docker build -f server/Dockerfile -t usage-tracker . && docker run -p 8787:8787 -v usage:/data -e TEAM_KEY -e ADMIN_KEY usage-tracker
```

Set `DATABASE_URL` to use Postgres instead of the SQLite file (`pip install -r requirements.txt`).

## 2. Install the plugin (each teammate)

Push this repo to GitHub, then each person runs this in Claude Code:

```
/plugin marketplace add <your-github-user>/claude-usage-tracker
/plugin install usage-tracker@claude-usage-tracker
```

Claude Code asks for the plugin's settings when it's installed. To change them later, open `/plugin` and choose usage-tracker:

| Setting | Value |
|---|---|
| Your name | how you appear on the dashboard (empty = git `user.name`) |
| Dashboard server URL | your server, e.g. `https://claude-usage.example.com` |
| Team key | the `TEAM_KEY` |
| Share project folder names | on/off |

Then:

- `/usage-status` checks the settings and the connection to the server.
- `/usage-sync` sends all past usage still stored on this computer (Claude Code keeps about 30 days of logs).

## How it works

- `Stop` and `SessionEnd` hooks run `plugin/hooks/report.py` (Python 3.8+, standard library only).
- It reads the new lines of the session log (`~/.claude/projects/.../<session>.jsonl`)
  and the logs of that session's subagents, and takes the `usage` block from each reply.
- Each reply has a unique message id. The server ignores ids it has already stored,
  so retries and re-syncs never double-count.
- If the server can't be reached, events wait in a local queue and go with the next reply.
  The hook never blocks or breaks Claude Code.

## Limits

- **Cost is an estimate** at API list prices (`PRICES` in `usage_tracker/core.py`), used to
  compare people. Subscription plans are not billed per token, and Claude Code does not
  report how much of a plan's 5-hour or weekly limit each person used.
- It counts Claude Code in the terminal, IDE and desktop app (they all write these logs),
  not chats on claude.ai.
- It's based on trust. People can uninstall the plugin or change their name. The team key only
  stops strangers from sending data. For enforced, per-seat reporting, use a Claude Team
  or Enterprise plan and its admin analytics.
- A Pro or Max login is for one person. To share Claude with a team, use a Team plan,
  which gives each person a seat.

## Try it locally with demo data

```bash
TEAM_KEY=t ADMIN_KEY=a python3 server/server.py &   # SQLite
python3 tests/seed_demo.py http://127.0.0.1:8787 t
USAGE_TRACKER_SERVER_URL=http://127.0.0.1:8787 USAGE_TRACKER_TEAM_KEY=t \
  python3 plugin/hooks/report.py --sync          # your own real usage
open http://127.0.0.1:8787                        # admin key: a
```
