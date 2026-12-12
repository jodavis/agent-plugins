---
name: prepare-workspace
user-invocable: false
description: Only use when instructed.
---

Create the working branch for an `/implement` run and commit what the Researcher staged. This is
the pipeline's `preparing_workspace` state (`PrepareWorkspaceStep` in `dev_team.py`). It runs right
after `researching`, so `spec_path` and, when one is known, `parent_work_item` are already in the
context file. Don't search for a spec or query a tracker here; use what research recorded.

## Arguments

- `<work-item-id>`

This skill runs under `workflow-worker`, so `<context-file>`, `<writer>` and `<topic>` (`workspace-setup`) are already in scope for the final step.

## Steps

### 1 — Create the working branch

Invoke the `ensure-working-branch` skill with `<work-item-id>`. If it reports anything other than
`successful`, stop and report its failure in detail.

### 2 — Commit what the Researcher staged

`<staged-dir>` is `<state-dir>/<work-item-id>.staged/`, where `<state-dir>` is the context file's
parent directory. If it has no `manifest.json`, skip this step. Otherwise go through its
`commits` in order (format in `research-spec`'s `references/staged-changes.md`). For each commit:

1. If `git log --format=%s` already has a line equal to its `message`, skip it. It was committed
   on an earlier attempt.
2. If it has a `patch`, run `git apply --3way <staged-dir>/<patch>`. If that fails, stop and
   report git's error. Don't commit a partial change.
3. Copy each of its `files` from `<staged-dir>/files/<path>` to `<path>` in the repo, creating
   directories as needed.
4. `git add` the paths it touched, then `git commit -m "<message>"`.

### 3 — Anchor the branch

An isolated worktree whose `HEAD` hasn't moved can be auto-cleaned while the pipeline is paused
(#335). If step 2 committed nothing and the branch has no commits of its own yet
(`git rev-list --count origin/<base_branch>..HEAD` prints `0`, with `base_branch` from the
context file), make an empty commit:

```bash
git commit --allow-empty -m "<work-item-id>: anchor working branch so an idle isolated worktree isn't auto-cleaned before real work begins (#335)"
```

### 4 — Check the spec is in place

`spec_path` must now exist: a repo-relative path in the working tree, or an absolute path (a local
copy of an online document). If it doesn't, stop and report that, naming the path.

### 5 — Report

Use the `use-context-file` write script (`context_write.py --context-file <context-file> --writer <writer> --topic <topic>`, content on stdin; `<writer>` and `<topic>` come from `workflow-worker`) to write a short deliverable. Give the working branch, its base, and the commits you made (or "none"), then return
`successful`.
