---
description: Run the dev-team implementation pipeline for a work item, an "up to" dependency target, a list of tasks, or anything else describing what to build — a Plan Mode plan, a description of the change, edited documentation, a link.
argument-hint: <work item key | "up to <key>" | key list | what to build, in your own words>
---

## Request

$ARGUMENTS

## Steps

### 1 — Parse the argument

Check the arguments, in order:

1. **"up to" form** — the case-insensitive literal phrase `up to <key>` (e.g. `up to ADR-310`,
   `Up To adr-310`). Extract `<key>` (the `[A-Z]+-\d+` pattern immediately following "up to").
   Go to step 4, passing `--target-mode up-to --target <key>`.
2. **Explicit list form** — otherwise, extract every `[A-Z]+-\d+` occurrence anywhere in the
   arguments:
   - **Two or more matches**, however separated (commas, the word "and", or both — e.g.
     `ADR-310, ADR-311, and ADR-312`): go to step 4, passing
     `--target-mode list --target <key1,key2,...>` (comma-joined, in the order they appeared).
   - **Exactly one match**: a single work item — go to step 2. Whether its spec is in the repo,
     on Confluence, or nowhere yet is for the pipeline's Researcher to work out, not you.
   - **No match**: the run has no work item key. The arguments (or the conversation, if they're
     empty) describe what to build in the user's own words — go to step 3.

### 2 — Run the single-task workflow

Invoke the `workflow-orchestrate` skill with arguments:
`--work-item-id <work-item-id> --workflow implement-task-plan`

`workflow-orchestrate` runs inline, in this same conversation — it finds this command's own
verbatim invocation text itself (to record on the context file) and records it there; nothing
here needs to compute or pass it along.

Then stop.

### 3 — Run a workflow with no work item

The user's request is open-ended: a feature in their own words, documentation they edited that
the code should now match, a link, a spec file, a Plan Mode plan, or something else. Don't
classify it. The pipeline's Researcher works out what it means, finds or writes the spec, and
asks the user if it can't tell. Your job here is only to name the run, or find the run it
continues, and to pass along a plan if there is one.

#### 3a — Is there a plan?

If the arguments are empty and this conversation contains a plan the user approved by leaving
Plan Mode, use the plan file path shown when the plan was saved (normally under
`~/.claude/plans/`). If you only have the plan text, write it to a new file with
`mktemp --suffix=.md` and use that path. Likewise, if the arguments are a path to an existing
file under `~/.claude/plans/`, use that path. Call the path `<plan-file>`.

If there's no plan, the arguments are empty, and `git status --porcelain` lists nothing outside
`.claude/` (where earlier pipeline runs leave their worktrees), there's nothing to go on. Tell the
user the following, then stop:

> Tell `/implement` what to build: a work item key (e.g. ADR-123), "up to ADR-123", a list of
> keys, or a description of the change in your own words. You can also run it right after
> approving a plan in Plan Mode, or after editing the documentation.

#### 3b — Resume a run, or name a new one

A context file persists each run so an interrupted one can pick up where it stopped. So an
existing run for this same request isn't a name clash: it's the run to resume.

`<state-dir>` is the parent directory of a context file path computed the way the
`use-context-file` skill's "Resolving the context file path" step does (the file needn't exist).

1. **The arguments name a run.** If they're a single kebab-case word and
   `<state-dir>/<arguments>.md` exists, resume that run: its slug is the arguments.
2. **A run already exists for this request.** Look through `<state-dir>/*.md` for context files
   with `tracked_work_item: false` whose `Invocation` section records this same request (the same
   text, or the same plan file). If one exists, resume it with its slug. This applies whatever
   state it ended in: `workflow-orchestrate` continues an interrupted run and reports a finished
   one.
3. **Otherwise, a new run.** Choose a short, natural kebab-case slug (two to five words)
   describing the change, e.g. `add-csv-export` or `retry-flaky-uploads`, based on the plan's
   title or the request. Don't use generic words like `adhoc`, `task`, or `change`, and it must
   not match `[A-Z]+-\d+`. It names the context file, the working branch, and the PR. If
   `<state-dir>/<slug>.md` already exists, it's a different request (step 2 didn't match it), so
   choose a different slug.

#### 3c — Run it

Invoke the `workflow-orchestrate` skill with arguments:
`--work-item-id <slug> --workflow implement-task-plan --untracked`, plus
`--plan-file <plan-file>` if there's a plan. When resuming, pass the same arguments. They only
take effect when a context file is first created.

As in step 2, `workflow-orchestrate` records this command's verbatim invocation text itself.
That text is the request the Researcher reads.

Then stop.

### 4 — Run the concurrent workflow

Invoke the `concurrent-orchestrate` skill with arguments:
`--target-mode <up-to|list> --target <key, or comma-separated keys>`

This command's own invocation text is not threaded through this path — each target task gets its
own task-specific brief rather than one shared top-level prompt, and deciding how (or whether)
the two should combine is a separate design question from this one.
