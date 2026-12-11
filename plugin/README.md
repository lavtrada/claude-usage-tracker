# Claude usage tracker

See how much Claude Code each person on your team uses. Everyone installs a small
Claude Code plugin. After every Claude reply it sends **token counts only** to
your server, and you watch the totals on a dashboard.

```
teammate's Claude Code ──(plugin: token counts)──► your server ──► dashboard (you)
```

**What is sent:** your name, the email of the Claude account you're signed in to, its plan-limit percentages (as in `/usage`)
(read automatically from Claude Code's settings file), your computer's name, model,
token counts (input, output, cache), time, session id, and the name of the project
folder (you can turn that off).
**What is never sent:** prompts, Claude's replies, code, file contents, file paths.

## Quick start

**Dashboard:** https://claude-usage-tracker.vercel.app

### Install (each person, in a terminal)

```
claude plugin marketplace add lavtrada/claude-usage-tracker
claude plugin install usage-tracker@claude-usage-tracker --scope user
```

Optional, to show your name on the dashboard (otherwise your git `user.name` is used):

```
echo '{"user_name":"YOUR NAME"}' | claude plugin configure usage-tracker@claude-usage-tracker --values-stdin
```

Restart Claude Code, then in Claude Code:

```
/usage-sync      # send your past usage (about the last 30 days)
/usage-status    # check: "Connection: OK" and "Waiting to send: 0"
```

### Update to the latest version

```
claude plugin marketplace update claude-usage-tracker
claude plugin update usage-tracker@claude-usage-tracker --scope user
```

Then restart Claude Code.

### Open the dashboard (admin)

1. Go to https://claude-usage-tracker.vercel.app
2. Enter the **Claude account email** people are signed in with. You'll see one card per person using it.
3. Enter the **admin key** as the password. The browser remembers it after the first time.
   The admin finds it with: `grep ADMIN_KEY ~/claude-usage-tracker/.env | cut -d= -f2`

### Uninstall

```
claude plugin uninstall usage-tracker@claude-usage-tracker --scope user
```

### Troubleshooting

- **Not on the dashboard?** Run `/usage-status`. If it says no Claude account was found, sign in with `/login`.
  Usage from an API key can't be grouped by email.
- **"Waiting to send" stays above 0?** Restart Claude Code. If it continues, run `/usage-status` and check "Last error".
- **Installed it for one project only?** Run the install command again with `--scope user`, so it counts usage in every folder.

---

# Running your own copy

## 1. Put the server online (admin, once)

### Option A: Vercel (recommended)

1. Import this repo in Vercel (**Add New → Project**). No build settings are needed.
   The dashboard is `public/index.html`; the API is one Python app (`app.py` + `usage_tracker/`).
2. In the project, open **Storage → Create Database → Neon (Postgres)** and connect it.
   This sets `DATABASE_URL` for you. Vercel can't store a SQLite file, so a database is required.
3. Under **Settings → Environment Variables**, add `ADMIN_KEY` (the dashboard password), then redeploy.
   You can make one with: `python3 -c "import secrets;print(secrets.token_urlsafe(24))"`
4. Open `https://<your-project>.vercel.app`. Sign in with the **Claude account email**
   your team shares and the `ADMIN_KEY` as the password. You'll see everyone using that
   account, one card each. Leave the email empty to see all accounts, or switch accounts
   from the menu at the top.

### Option B: your own computer, a VPS, or Docker

```bash
export ADMIN_KEY=...                # dashboard password
python3 server/server.py            # SQLite file, nothing to install; http://localhost:8787
# or: docker build -f server/Dockerfile -t usage-tracker . && docker run -p 8787:8787 -v usage:/data -e ADMIN_KEY usage-tracker
```

Set `DATABASE_URL` to use Postgres instead of the SQLite file (`pip install -r requirements.txt`).

## 2. Install the plugin (each person)

Each person runs these in a terminal:

```
claude plugin marketplace add lavtrada/claude-usage-tracker
claude plugin install usage-tracker@claude-usage-tracker --scope user
```

Then they restart Claude Code. Nothing else is needed: usage is grouped by the Claude
account email they're signed in to, and the plugin already points at
`https://claude-usage-tracker.vercel.app`.

Optional: set a display name, otherwise their git `user.name` is used:

```
echo '{"user_name":"Their Name"}' | claude plugin configure usage-tracker@claude-usage-tracker --values-stdin
```

If you run your own server, also set `server_url` the same way.

In Claude Code:

- `/usage-status` shows the name, Claude account email and connection to the server.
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
  compare people. Subscription plans are not billed per token.
- **Plan-limit percentages** (5-hour session and weekly) are the numbers `/usage` shows. The
  plugin copies them from Claude Code's local cache (`~/.claude.json`), which Claude Code
  refreshes now and then, so the dashboard shows when they were last updated. That cache is
  internal to Claude Code and could change in a future version. Each person's share is an
  estimate: the account's percentage split by their part of the usage since the window started.
- It counts Claude Code in the terminal, IDE and desktop app (they all write these logs),
  not chats on claude.ai.
- It's based on trust. People can uninstall the plugin or change their name, and the server
  accepts reports from anyone who knows its address (each report must carry a Claude account
  email). The dashboard itself is protected by the `ADMIN_KEY` password. For enforced, per-seat
  reporting, use a Claude Team or Enterprise plan and its admin analytics.
- A Pro or Max login is for one person. To share Claude with a team, use a Team plan,
  which gives each person a seat.

## Try it locally with demo data

```bash
ADMIN_KEY=a python3 server/server.py &            # SQLite
python3 tests/seed_demo.py http://127.0.0.1:8787
USAGE_TRACKER_SERVER_URL=http://127.0.0.1:8787 \
  python3 plugin/hooks/report.py --sync          # your own real usage
open http://127.0.0.1:8787                        # admin key: a
```
