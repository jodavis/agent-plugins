---
name: workflow-script
user-invocable: false
description: Only use when instructed.
---

## Arguments

- `--context-file` — absolute path to the workflow context file (e.g. `~/.dev-team/org/repo/PROJ-123.md`)
- `--write-section` — the team member (plus step marker) to report as, e.g. `Script_Runner__validate-result`. The script's result and log path are reported as that member's chat entry, as the script runner reporting what its script did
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

Use the `write-scratch-deliverable` skill to persist the result — do not edit `<context-file>`
yourself, with `Edit` or otherwise; concurrent agents share it, and a direct edit here has no way
to guarantee the exact byte-for-byte `<result>` from step 2 actually lands (a freehand edit can
silently reword, summarize, or drop it — the same failure mode `workflow-worker` moved off of
for this same reason).

`<work-item-id>` (needed by `write-scratch-deliverable`'s own step 1) is `<context-file>`'s own
filename without the `.md` extension — context files are always named `<work-item-id>.md`.
`<context-file>` and `<write-section>` (this skill's own arguments, above) are exactly what
`write-scratch-deliverable` needs to compute that scratch file's path — they stay in scope for
this step since it runs directly in this same session, so there is nothing further to pass along
explicitly.

Compose the deliverable content exactly as:
```
<result>

log: <log_file>
```

### 4 — Return status

If `write-scratch-deliverable` itself failed (per its own step 3 contract — it returns a failure
description instead of writing the scratch file when its work didn't genuinely complete), return
that failure description now instead of proceeding below — the result from step 2 was never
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
