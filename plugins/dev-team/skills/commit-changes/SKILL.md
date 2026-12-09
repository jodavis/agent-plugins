---
name: commit-changes
user-invocable: false
description: Only use when instructed.
---

## Steps

### 1 — Stage changes

```bash
git add -A
```

### 2 — Commit

Build the commit subject (`<work-item-id>: <short description of what was implemented>`) and
optional body (key decisions, if non-obvious). Then use the `message-attribution` skill on that
draft message — it may append a trailing attribution line — before committing it.

```bash
git commit -m "<subject>" -m "<body, with message-attribution's line appended as the final paragraph>"
```

The attribution line (if added) is additional to, not a replacement for, any `Co-Authored-By:`
trailer the surrounding tool harness itself adds to commits.

**Do not prefix git commands with `cd <path> &&`.** The working directory is already the repository root. Prepending `cd` triggers an unnecessary permission prompt.

### 3 — Do not push

Do not run `git push`. Pushing is handled by a later pipeline step after validation passes.
