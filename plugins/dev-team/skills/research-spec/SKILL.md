---
name: research-spec
user-invocable: false
description: Only use when instructed.
---

Turn whatever `/implement` was given into one spec file the rest of the pipeline can read, and
report where it is. This is the `/implement` pipeline's `researching` state (`ResearchStep` in
`dev_team.py`); it is the only step that locates specs, so the Planner, Hacker, Developer, and
Reviewer never need tracker or Confluence access to find one.

You either **locate** an existing spec or **generate** one:

| Input | What you do | `spec_source` |
|---|---|---|
| (b) Work item with a spec in the repo | Locate it | `local` |
| (b) Work item whose description marker points at a file outside the repo | Locate it | `filesystem` |
| (c) Work item that references a Confluence page | Mirror the page locally | `confluence` |
| Work item with no spec anywhere | Generate from the work item | `generated-work-item` |
| (a) Plan Mode plan | Generate from the plan | `generated-plan` |
| (d) Plain prompt | Generate from the prompt | `generated-prompt` |
| (e) Documentation edit | Carry the edit onto the branch, then generate from it | `generated-docs` |

`ResearchStep` asks the user to approve specs from `generated-prompt`, `generated-docs`, and
`generated-work-item` before planning starts. You don't ask anything yourself. Write the spec,
report it, and the step machine takes care of approval.

## Arguments

- `<work-item-id>`: the run's ID. It's a tracker key for tracked work items, or a natural slug
  (e.g. `add-csv-export`) for untracked runs.

This skill runs under `workflow-worker`, so `<context-file>` and `<write-section>` (`Spec
Research`) are already in scope for the final step.

**Writes you're allowed to make.** The Researcher is otherwise read-only, but this skill may:
write or edit the spec file it generates, write a mirror file next to the context file, apply
and commit a user's documentation edit on the working branch, and commit the generated spec.
Don't modify anything else in the repo, and never push. Later pipeline hooks handle pushing.

## Steps

### 1 — Read the context file

Use the `use-context-file` skill with `<work-item-id>`, including its "Confirming the working
branch" step, since you may write repository files. Read:

- Frontmatter: `tracked_work_item`, `input_kind`, `plan_file`, `source_checkout`, `spec_path`,
  `working_branch`.
- The `Invocation` section: the verbatim `/implement` text. For a prompt (d) or docs edit (e),
  this is the request.
- The `Spec Feedback` section, if there is one.
- `documentation` from the `Project Configuration` section.

`<state-dir>` is the context file's parent directory.

### 2 — Revising after feedback

If `Spec Feedback` has content **and** `spec_path` is set, the user read the spec you generated
earlier and asked for changes instead of approving it. Don't start over:

1. Read the spec at `spec_path`. The user may have edited it in place. Treat their edits as
   intentional and keep them.
2. Apply the **latest** `### Feedback round N` entry. Earlier rounds are already reflected in
   the file, so don't re-apply them.
3. Commit the spec: `git add <spec_path>` then
   `git commit -m "<work-item-id>: revise generated spec (feedback round N)"`.
4. Go to step 6 with the same `spec_source` as before (it's in the spec's `**Source:**` line;
   see step 5c) and `status: generated`.

### 3 — Tracked work item (`tracked_work_item: true`)

Try each of these in order and stop at the first that produces a spec.

#### 3a — Already resolved

If `spec_path` is set and the file exists (a resumed run), report it as-is: `status: located`
and `spec_source: local`, or `filesystem` if the path is absolute and outside the repo. Go to
step 6.

#### 3b — Spec in the repo

Substitute `<work-item-id>` into `documentation.dev-specs.search` and run it from the repo
root. If that's not configured or finds nothing, search the same way the pipeline did before
this step existed: `Glob` for `**/_spec_*.md` (skip `.git` and `.claude/worktrees`), then `Grep`
those files for `<work-item-id>`.

- **Exactly one match:** `status: located`, `spec_source: local`, `spec_path` = its
  repo-relative path. Go to step 6.
- **Several matches:** look for a task heading that contains `<work-item-id>`. If exactly one
  file has one, use it. Otherwise report `status: failed` listing the candidates. Don't guess.
- **No match:** continue to 3c.

#### 3c — Location the work item points to

Find the provider with `identify-project-work-items`, then fetch the work item: Jira via
`work-with-Jira-tasks` (`getJiraIssue`), GitHub via `work-with-github-issues`. Look for:

1. A `**Document Location:** <kind> <path-or-url>` line in the description. This marker comes
   from `docs/_design_location-flexibility.md`. `<kind>` is `filesystem` or `confluence`.
2. Failing that, Confluence page links in the description. For Jira, also check remote links
   (`getJiraIssueRemoteIssueLinks`). Use a link only if there's exactly one Confluence page, or
   exactly one whose title or link text marks it as the spec, design, or dev spec.

Then:

- **`filesystem`:** if the path exists, `status: located`, `spec_source: filesystem`,
  `spec_path` = the absolute path. It's read in place, with no copy. If it doesn't exist,
  `status: failed` naming the path.
- **Confluence:** go to 3d.
- **Nothing found:** go to 3e.

#### 3d — Mirror a Confluence page

1. Find the Confluence tools the same way `work-with-Jira-tasks`' "Finding the right tool"
   finds Jira's: `ToolSearch` by operation name (`getAccessibleAtlassianResources`,
   `getConfluencePage`), confirm the match names Atlassian or Confluence, and fall back to
   `GetMcpTools`/`CallMcpTool`. Use the same one-time reauth-and-retry on an auth failure. If no
   Atlassian server is connected, or auth still fails after the retry, report `status: failed`
   saying so. Don't fall back to generating a spec, because the work item does have one.

   You can only reach the read-only operations the `researcher` agent definition lists by name
   for the common Atlassian server names. If `ToolSearch` finds nothing even though the user has
   Atlassian connected, the connector probably uses a server name that isn't listed. Say so in
   `reason`, so the user knows to add their server's tool names to `agents/researcher.md`.
2. Get the `cloudId` from `getAccessibleAtlassianResources`, matching the page URL's site. Take
   the page ID from the URL (`/pages/<id>/`), then call `getConfluencePage` with
   `contentFormat: "markdown"`.
3. Write the page body to `<state-dir>/<work-item-id>.spec.md`, overwriting any earlier mirror,
   with this first line:
   `<!-- Mirrored from <page-url> (Confluence page <id>, version <n>) on <ISO timestamp>. Edit the page, not this file. -->`
   Keep the version number. A later write-back guard (AIP-25) depends on it.
4. `status: located`, `spec_source: confluence`, `spec_path` = the mirror's absolute path. The
   mirror lives outside the repo and is never committed.

#### 3e — No spec anywhere: generate one from the work item

Use the work item's title, description, acceptance criteria, and comments as the request. Go to
step 5 with `spec_source: generated-work-item`.

### 4 — Untracked run (`tracked_work_item: false`)

`<work-item-id>` is a slug, not a tracker key. Never look it up in a tracker, and never create
a work item.

#### 4a — `input_kind: plan`

Read `plan_file`. If it's missing or empty, report `status: failed`. Otherwise go to step 5
with the plan as the request and `spec_source: generated-plan`.

#### 4b — `input_kind: request`: prompt or documentation edit?

Read the request text in `Invocation`: everything after `/implement`. It's a **documentation
edit** if any of these are true:

- It says the user edited or updated documentation and wants the code changed to match.
- It names documentation files, or a commit, branch, or PR that changes documentation, as the
  thing to implement.
- It's empty, and `git -C <source_checkout> status --porcelain` shows changed or untracked
  files under the documentation locations (`documentation.architecture`, `.specs` and
  `.dev-specs` `location`s, plus any `_doc_*.md`/`_spec_*.md`/`*.md` files).

Otherwise it's a **prompt**: go to step 5 with the request text and
`spec_source: generated-prompt`. If the request is empty and there are no documentation
changes, report `status: failed` with
`reason: "/implement was given nothing to implement (no prompt, plan, work item, or documentation changes)"`.

#### 4c — Carry the documentation edit onto the working branch

The user's edit lives in `<source_checkout>`, which is a different worktree from yours. Build a
patch from whichever form the request describes, limited to documentation files:

| Form | Patch |
|---|---|
| Uncommitted edits (default) | `git -C <source_checkout> diff HEAD -- <doc paths>`; new untracked files from `git -C <source_checkout> ls-files --others --exclude-standard -- <doc paths>` are copied instead |
| Committed on the user's branch | `git -C <source_checkout> diff $(git -C <source_checkout> merge-base HEAD origin/<default-branch>) HEAD -- <doc paths>` |
| A named commit | `git -C <source_checkout> show --format= <sha> -- <doc paths>` |
| A named PR | `gh pr diff <number>`, keeping only documentation files |
| Named files | Whichever of the above shows changes to those files, checked in that order |

Save the patch under `<state-dir>`, apply it in your worktree with `git apply --3way`, copy any
new untracked files to the same relative paths, then `git add` those paths and commit with
`git commit -m "<work-item-id>: documentation changes to implement"`. If the patch doesn't apply,
report `status: failed` with git's error. The docs ship in the same PR as the code, so a partial
apply isn't acceptable.

Never modify `<source_checkout>`: no stash, no reset, no `git add -N`. Note in your summary that
the user's local copy of these edits is now committed on the working branch.

Then go to step 5, using the request text plus the diff as the request, with
`spec_source: generated-docs`. The spec's job is to describe the code and test changes that make
the code match the edited documentation. The documentation itself is already done.

### 5 — Generate the spec

#### 5a — Where it goes

Use `documentation.dev-specs.location` and `name-format`, replacing `<slug>` with a PascalCase
or kebab-case slug of the feature, whichever the existing files there use. If `dev-specs` isn't
configured, write `_spec_<PascalCaseSlug>.md` at the repo root. If that name is already taken
by an unrelated spec, add a numeric suffix.

#### 5b — How to research it

Read enough of the repo to write a spec the Planner can plan from without re-deriving intent.
Use the architecture docs (`find-repo-documentation`) and the source the change touches
(`research-sources`). Base the spec on the request. Don't invent requirements it doesn't imply.
Where the request leaves a real decision open, choose the conventional option, note it under
Open questions, and keep going.

For `generated-plan`, the plan has already been reviewed. Keep its decisions, scope, and
ordering exactly; your job is to reshape it into the spec format, not redesign it.

#### 5c — Format

```markdown
# <Feature title>

Summary: <one line>

**Source:** <generated-plan: <plan_file> | generated-prompt: /implement request | generated-docs: documentation changes in <commit or paths> | generated-work-item: <work-item-id>>

## Background

<Why the change is wanted, from the request.>

## Approach

<Design decisions the implementation has to follow, each tied to the request or to the code you
read (cite file paths).>

## Out of scope

<What the request doesn't ask for and the implementation shouldn't touch.>

## Open questions

<Decisions you made because the request left them open. Write "None." if there were none.>

## Tasks

### <work-item-id>: <Task title> 🤖

**Depends on:** — none —

<One-sentence description.>

- [ ] <Exit criterion: specific and checkable against the code and tests>
- [ ] ...
```

Write exactly one task, headed with `<work-item-id>`. `/implement` runs one task per pipeline,
and the Planner (`read-dev-spec-section`) and the readiness check (`researcher-validate`) both
find this section by that ID. If the request is clearly bigger than one PR, still write one
task, and add an Open questions entry suggesting it be split with `/write-dev-spec`.

#### 5d — Commit it

`git add <spec>` then `git commit -m "<work-item-id>: add spec generated from <plan|prompt|documentation changes|work item>"`.
Report `status: generated` with `spec_path` = the spec's repo-relative path.

### 6 — Report

Use the `write-scratch-deliverable` skill to write your deliverable to the `Spec Research`
section. Write a short markdown summary of what you found or generated, and why (two to six
lines; the approval question shows it to the user), followed by this JSON object on its own as
the last line:

```json
{"status": "located | generated | failed", "spec_path": "<repo-relative, or absolute if outside the repo>", "spec_source": "<see the table at the top>", "summary": "<one or two sentences for the user>", "reason": "<only when failed>"}
```

`status: failed` means no spec could be produced from what `/implement` was given, and the
pipeline stops. Use it only for the cases named above. Don't use it for a tool error you could
retry, and don't use it to avoid generating a spec.
