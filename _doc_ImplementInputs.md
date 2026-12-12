# /implement inputs and the researching step

Summary: How `/implement` turns an open-ended request into one spec. The Researcher (`research-spec`) runs first and records `spec_path`, and every later step reads the spec from there.

## The idea

The user tells `/implement` what to build however they like, and the Researcher works out how to
carry that out. It isn't a fixed menu of input kinds. The Researcher:

1. **understands the request**: the `/implement` text, an approved Plan Mode plan, and for a work
   item, its description, comments, links, and parent;
2. **looks for an existing spec or plan**, in order: the context file (a resumed run), the
   repo's spec folder (including the parent epic's spec branch), then wherever the work item or
   request points (a description marker, linked documents, comments), copying an online document
   locally;
3. **otherwise follows the user's instructions to write one**;
4. **asks the user** when it has nothing to go on. The step never fails for lack of a spec. It
   only finishes once `spec_path` is set.

Some requests and what happens with each (examples, not an exhaustive list):

| Request | Spec |
|---|---|
| `/implement ADR-310`, spec in the repo or on the epic's spec branch | Found |
| `/implement ADR-310`, work item links a Confluence page | Copied next to the context file |
| `/implement ADR-311`, no spec anywhere | Written from the work item, then approved by the user |
| `/implement` right after approving a Plan Mode plan, or with a plan file path | Written from the plan, without approval (the plan was already approved) |
| `/implement add CSV export to the report page` | Written from the request, then approved |
| `/implement` after editing docs, or "implement the docs changes in abc123" | Edits carried over, spec written from them, then approved |
| `/implement implement the CharCount spec` | Found by name in the spec folder |

"Up to" targets and key lists still go to `concurrent-orchestrate`. Each task there runs the
same states.

## Order of the setup states

```
init → researching → preparing_workspace → planning → ...
```

`researching` runs **before the working branch exists**. It never modifies or commits anything in
the repo. A spec it writes, and documentation edits to carry over, are **staged** under
`<state-dir>/<id>.staged/` (`research-spec/references/staged-changes.md`). The Researcher records
`spec_path`, the spec's eventual location, and `parent_work_item`.

`preparing_workspace` (the Planner's `prepare-workspace`) then:
1. runs `ensure-working-branch`, which picks the base branch purely from the context file and
   reads the epic's task order from its spec branch with `git show`;
2. commits whatever was staged;
3. anchors the branch with an empty commit if nothing else moved `HEAD` (#335).

The orchestration loop's own first turn now only makes the anchor commit, on the worktree's
starting branch.

Only `researching` ever looks for a spec. `ensure-working-branch` and `read-dev-spec-section`
read `spec_path` from the context file and never search, and no agent after the Researcher
queries a tracker or online document to find one.

## Approvals and questions

`ResearchStep` (`dev_team.py`) decides when to ask the user, in code (`spec_needs_approval`):

- A spec the Researcher **found** never needs approval.
- A spec it **wrote** needs approval, unless it came from an approved Plan Mode plan
  (`spec_source: plan`).
- A written spec that splits the work into **several tasks** always needs approval. The
  question recommends `/write-dev-spec` plus `/implement up to …` instead, because `/implement`
  builds one task per run. Specs the Researcher writes normally have no tasks and never carry
  work item IDs. `read-dev-spec-section` then uses the whole spec as the task context.
- `status: needs_input` asks the Researcher's own question.

Questions use the `ask_user` descriptor. The answer comes back as
the user's answer, written by the top-level agent as a `User` chat entry (see `_doc_ChatStyleContextFile.md`).
An approval word approves; anything else, including any answer to a `needs_input` question, is
added as a `User` spec-feedback entry, and the
Researcher runs again.

## Runs with no work item

`tracked_work_item: false`, and `work_item_id` is a natural slug that names the context file, the
branch (`dev/<alias>/<slug>`, based on the default branch), and the PR. Running `/implement`
again with the same request, or with the slug itself, resumes the existing run instead of
starting a new one. Work-item operations are skipped (`use-context-file`, `run-hook-instructions`,
`create-pr`).

## Tools

The Researcher has no `tools:` list, so it inherits every tool and MCP connection in the session
and can read a spec wherever it lives. In Claude Code, an agent that does have a `tools:` list
only gets the MCP tools named in it, and globs across server names don't resolve. The Planner
needs no MCP tools, because the Researcher records everything the Planner's skills used to look up
(`spec_path`, `parent_work_item`).

## Relationship to location flexibility

`docs/_design_location-flexibility.md` designs the same resolve-and-copy idea for Proposals,
Detailed Designs, and specs. `researching` is that design's pipeline half: discovery through the
description marker, copying Confluence pages locally, and resolving once per task. Its `write-*`
authoring half (creating pages, guarded write-back, native comment review) is still to be done
under AIP-24/25/26.
