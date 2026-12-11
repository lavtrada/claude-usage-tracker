---
description: Show usage-tracker settings and whether reports reach the team server
allowed-tools: Bash(sh:*)
---
!`sh "${CLAUDE_PLUGIN_ROOT}/hooks/run.sh" --status`

Show the status above to the user as-is. If something is not set or the connection failed, tell them to run `/plugin`, pick usage-tracker, and check the settings. If no Claude account was found, they should sign in with /login.
