---
description: Send all past Claude Code usage on this computer to the team dashboard
allowed-tools: Bash(sh:*)
---
!`sh "${CLAUDE_PLUGIN_ROOT}/hooks/run.sh" --sync`

Tell the user the result above in one or two sentences.
