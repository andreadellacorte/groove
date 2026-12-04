---
name: prime
description: "Show groove's session context again: its rules, the repo's status lines (version, today's log, pending capture, tasks, graph) and the identity file. The SessionStart hook adds the same context automatically; use this to refresh it mid-session."
license: MIT
allowed-tools: Bash(python3 "${CLAUDE_PLUGIN_ROOT}/hooks/session-start.py" *)
metadata:
  author: andreadellacorte
---

# prime

Run groove's session-start script in text mode and show its output verbatim:

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/hooks/session-start.py" --text
```

Don't write any files. If it prints that there is no `.groove/index.md`, suggest `/groove:admin-install`.
