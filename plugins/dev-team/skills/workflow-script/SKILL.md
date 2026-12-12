---
name: workflow-script
user-invocable: false
description: Only use when instructed.
---

## Arguments

- `--context-file` — absolute path to the workflow context file (e.g. `~/.dev-team/org/repo/PROJ-123.md`)
- `--writer` — your unique writer identity for the context file, e.g. `Script_Runner-3f9a1c` (see `use-context-file`)
- `--topic` — the activity ID (entry tag) to report under, e.g. `validate-result`. The script's result and log path are reported as the script runner reporting what its script did
- `--command` — the shell command to run (e.g. `python3 -u /path/to/validate.py PROJ-123`)
- `--log-file` — a full path to a location where the script's output should be logged

## Steps

### 1 — Run the command

Run the command via Bash, capturing combined stdout and stderr to the log file:

```bash
<command> > "<log_file>" 2>&1
```

### 2 — Determine the result

1. Read the last non-empty line of the log file.
2. If that line is a valid JSON object (starts with `{` and ends with `}`), use it verbatim as
   `<result>` — regardless of exit code. This lets scripts communicate structured status.
3. Otherwise: use `Succeeded` if the exit code is 0, or a short failure description (including
   the exit code) if non-zero.

### 3 — Write the result to the context file

Use the `use-context-file` write script (`context_write.py --context-file <context-file> --writer
<writer> --topic <topic>`, message on stdin) to persist the result — do not edit `<context-file>`
yourself, with `Edit` or otherwise; concurrent agents share it, and the script takes the lock and
replaces the file atomically. Feed it the exact bytes of `<result>` from step 2 (use a quoted
heredoc, `<<'MSG'`, so nothing is expanded or reworded).

Compose the deliverable content exactly as:
```
<result>

log: <log_file>
```

### 4 — Return status

If the write script failed (non-zero exit), return that failure description now instead of
proceeding below — the result from step 2 was never
actually persisted, so reporting success for it would be exactly the silently-lost-status-line
failure this skill exists to prevent.

Otherwise:
- If the exit code is zero: return `successful`
- If the exit code is non-zero:
  - If the script failed because of build or test failures, that is expected and will be fixed
    by the Developer: return `successful`
  - If the script failed for any other reason: return a detailed failure description including
    the exit code and the log file path so the orchestrator can find the output

**Never return script output directly.** All output is captured to the log file only.
