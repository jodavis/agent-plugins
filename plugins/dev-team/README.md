# dev-team plugin

The dev-team plugin provides a pipeline of agents — planner, researcher, hacker, developer, and
reviewer — for implementing work items. It is designed to work across projects with different
conventions, tools, and workflows.

## What `/implement` accepts

`/implement` takes a work item key (spec in the repo, on Confluence, or nowhere yet), `up to
<key>` or a list of keys, a Plan Mode plan, a plain description of the change, or documentation
edits to make the code match. The pipeline's first state, `researching`, has the Researcher find
or write the spec. It pauses for your approval when it wrote the spec from a prompt, a
documentation edit, or a spec-less work item. See `_doc_ImplementInputs.md` at the repo root.

## Project-specific skills

Some pipeline steps require project-specific knowledge: where architecture docs live, where E2E
tests go, how to resolve work item IDs, what branch naming convention to use. Rather than
hardcoding these into the pipeline, these skills read it from project configuration — resolved by
the `get-project-configuration` skill from `.dev-team/config.yaml` and its user-/machine-level
tiers. Run `/configure` to set up or update a project's configuration.

When a section isn't configured, each skill falls back to a reasonable default — typically
examining the existing repo structure or asking the user.

### Configurable skills

| Skill | Called by | What it does | Default behavior (unconfigured) |
|---|---|---|---|
| `developer-standards` | review, review-readiness-check, refactor-task, fix-pr, fix-draft, and others | Loads code guidelines and quality gates | Reads CONTRIBUTING.md, CLAUDE.md, and all `.editorconfig` rules |
| `find-repo-documentation` | plan-task, review, dev-spec-first-draft, proposal-first-draft, detailed-design-first-draft, and the researcher review skills | Discovers and reads architecture docs relevant to the task | Searches `docs/`, `doc/`, and root-level Markdown files |
| `write-repo-documentation` | dev-spec-first-draft, detailed-design-first-draft | Establishes doc naming, file location, and required sections | Follows existing doc conventions in the repo |
| `identify-project-work-items` | plan-task, gather-brief-sources, dev-spec-task-work-items, use-context-file, and others | Resolves work-item-id and work-item-type from user input | Asks the user what work item to work on |
| `ensure-working-branch` | planner, write-dev-spec, use-context-file, concurrent-orchestrate, and others | Ensures the correct working branch is checked out | Warns if on main/master; asks which branch to use |
| `dev-spec-task-work-items` | write-dev-spec | Updates tracked work items after a dev spec is finalized | Skips with a message (no tracker configured) |
| `dev-spec-create-work-items` | write-dev-spec, dev-spec-task-breakdown | Creates tracked work items for a dev spec's tasks and links their dependencies | Skips work-item creation (no tracker configured) |
| `design-create-work-items` | — (not currently wired into a command) | Creates or updates tracked work items for a design's deliverables | Skips work-item creation (no tracker configured) |
| `source-work-item-sync` | write-proposal, write-detailed-design | Updates the originating source work item after a Proposal or Detailed Design is finalized | Skips with a message (no tracker configured, or no source item) |
| `message-attribution` | commit-changes, create-pr, work-with-pr, work-with-Jira-tasks, work-with-GitHub-issues, and others | Formats a "Written by \<model\>" attribution line onto a draft message, confirming with the human first outside an autonomous run | Attribution still added (on by default); no human confirmation outside an interactive session |
