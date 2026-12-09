# /implement inputs and the researching step

Summary: The kinds of input `/implement` accepts, and how the pipeline's `researching` state (the Researcher's `research-spec` skill) turns each into the single `spec_path` every later step reads.

## Inputs

| | Input | Example | Spec comes from | Approval gate |
|---|---|---|---|---|
| (a) | Plan Mode plan | `/implement` right after approving a plan, or `/implement ~/.claude/plans/x.md` | Generated from the plan | No (the user already approved the plan) |
| (b) | Work item, spec in the repo | `/implement ADR-310` | Located by `documentation.dev-specs.search`, then `_spec_*.md` grep | No |
| (c) | Work item, spec online | `/implement ADR-310` (description has `**Document Location:** confluence <url>` or a Confluence link) | Confluence page mirrored to `<state-dir>/<id>.spec.md` | No |
| (d) | Plain prompt | `/implement add CSV export to the report page` | Generated from the prompt | Yes |
| (e) | Documentation edit | `/implement` after editing docs, or `/implement the docs changes in abc123` | Doc diff committed on the branch, then generated from it | Yes |
| — | Work item with no spec anywhere | `/implement ADR-311` | Generated from the work item | Yes |

"Up to" targets and key lists still go to `concurrent-orchestrate`. Each task there runs the
same `researching` state.

## Who decides what

- **`/implement`** keeps the deterministic key parsing. With no key, it decides between `plan`
  and `request` and names the run with a natural slug (e.g. `add-csv-export`). It passes
  `--untracked --input-kind ... [--plan-file ...]` to `workflow-orchestrate`, which records them,
  plus `source_checkout`, on the context file.
- **The Researcher** (`research-spec`) decides everything else: repo spec vs. Confluence vs.
  generate for a work item, and prompt vs. documentation edit (and which form of edit) for a
  request. It's the only pipeline agent with tracker/Confluence tools, so no downstream agent
  needs them.
- **`ResearchStep`** (`dev_team.py`) applies the approval policy in code
  (`SPEC_SOURCES_NEEDING_APPROVAL`), not the Researcher, and writes `spec_path` only on
  `spec_ready`.

Spec location used to be spread across three places: `ensure-working-branch` wrote `spec_path`
from a search, the Planner's `read-dev-spec-section` grepped as a fallback, and
`FindSpecStep` existed but was never wired into the workflow. Now only `researching` writes
`spec_path`. `ensure-working-branch` still searches, but only to pick a base branch, and
`read-dev-spec-section` just reads the recorded path.

## Untracked runs

When there's no work item, `tracked_work_item: false` and `work_item_id` is the slug. The slug
names the context file, the branch (`dev/<alias>/<slug>`, based on the default branch), and the
PR. A cross-cutting rule in `use-context-file` tells every skill to skip work-item operations
(assign, transition, comment, `Closes #n`) as not applicable. `run-hook-instructions` and
`create-pr` restate it where it matters most.

## The approval gate

When a generated spec needs approval, `ResearchStep` emits an `ask_user` descriptor. The
orchestration loop ends its turn with the question, and `workflow-orchestrate` shows it to the
user. The answer goes back through the pending-deliverable mechanism
(`.pending/<id>__User_Input.md` → the `User Input` section), so multi-line feedback is safe.
Recognized approval words (`is_approval_reply`) set `spec_approval: approved`. Any other reply is
appended to `Spec Feedback` as a new round and clears `Spec Research`, so the Researcher runs
again and revises the same spec file in place, keeping any edits the user made to it directly.

## Documentation edits

The orchestrator runs in an isolated worktree, so the user's uncommitted edits aren't visible
there. The Researcher builds a patch from `source_checkout` (uncommitted diff, branch diff, a
named commit, or a PR), applies it with `git apply --3way` on the working branch, and commits
it. Docs and code then ship in one PR. It never modifies the user's checkout.

## Relationship to location flexibility

`docs/_design_location-flexibility.md` designs the same resolve-and-mirror idea for Proposals,
Detailed Designs, and specs. The `researching` state is that design's pipeline half: marker
discovery, Confluence mirroring, and running at most once per task. The Researcher agent holds
the location tools, which amends that design's FR-9. Its `write-*` authoring half (creating
pages, guarded write-back, native comment review) is still to be done under AIP-24/25/26.
