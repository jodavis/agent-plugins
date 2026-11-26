---
name: developer-standards
user-invocable: false
description: >
  Use when refactoring code for design and style compliance, fixing build/review issues, or
  reviewing code. Loads project code guidelines and quality gates from CONTRIBUTING.md and
  CLAUDE.md.
---

**Extension point skill** — configure this via `get-project-configuration`'s
`developer-standards` section (preferred). Full-file override remains available as an escape
hatch: place a `SKILL.md` in `.claude/skills/developer-standards/` to replace this skill's
process entirely.

## Configured behavior

If a context file has already been resolved for the current work item earlier in this task (via
`use-context-file`), read `developer-standards` from that file's
`<!-- section:Project Configuration -->` section. Otherwise, invoke
`get-project-configuration` directly.

Either way, `developer-standards` is a filename → description map,
each filename relative to the repo root. 
Call `Read` directly on each filename — do not check existence first with `Glob`, `find`, or a
`Bash` loop. A missing file simply fails the `Read` call, which answers the existence question in
the same step. Reading N candidate files is
N `Read` calls, not one shell script.

Internalize all standards and apply to every file you plan, write, or review.

**If `developer-standards` is `null`** (a project has explicitly opted out of the shipped
default), no standards files are read.
