```mermaid
stateDiagram-v2
    [*] --> init
    init --> researching : setup_done
    researching --> planning : spec_ready
    researching --> failed : research_failed
    planning --> building : ready
    building --> refactoring : build_done
    refactoring --> validating : refactor_done
    validating --> fixing : build_failed
    validating --> fixing : tests_failed
    validating --> creating_pr : clean
    creating_pr --> reviewing : pr_created
    reviewing --> readiness_check : approved
    reviewing --> fixing_pr : changes_requested
    fixing_pr --> readiness_check : fix_done
    readiness_check --> done : approved
    readiness_check --> fixing_pr : changes_requested
    fixing --> validating : fix_done
    fixing --> failed : max_retries
    fixing_pr --> failed : max_retries
    done --> [*]
    failed --> [*]
```

The `researching` state is where the pipeline gets its spec. The Researcher (`research-spec`)
takes whatever `/implement` was given and either finds an existing spec (a repo-local file, or a
Confluence page it mirrors locally) or writes one: from a Plan Mode plan, a plain prompt, a
documentation edit, or a work item that has no spec anywhere. It records the result in the
`Spec Research` section and `ResearchStep` copies its path to `spec_path`, which every later step
reads. Specs written from a prompt, a documentation edit, or a spec-less work item pause for the
user's approval (an `ask_user` action) before `spec_ready`; feedback instead of approval sends the
Researcher round again to revise the spec. `research_failed` (nothing usable to build a spec
from) ends the pipeline. See `_doc_ImplementInputs.md` at the repo root.

The `readiness_check` state runs three tasks in parallel before making its decision:

1. **`review-readiness-check`** — checks that all PR review threads have been resolved and scans
   modified files for new code quality issues (Priority 1–4). Resolves satisfied threads;
   leaves unresolved threads where the developer disagreed and the reviewer is pushing back.
2. **`researcher-validate`** — checks each exit criterion from the spec against the
   actual code and tests. Any `fail` or `partial` result counts as a failure.
3. **Script validation** — runs `validate-build` then (if clean) `validate-tests`.

All three must pass for `readiness_check` to emit `approved`. Any failure from any task emits
`changes_requested` and routes back to `fixing_pr`, with accumulated failure details.

`reviewing`'s own `approved` trigger routes to `readiness_check`, never directly to `done` —
every approval, including a clean first pass with no `fixing_pr` cycle, runs the full readiness
checks before the pipeline finishes.

`readiness_check` carries the `signoff` pipeline event directly (its `EVENT_NAME` keeps this
older name even though the state itself was renamed, so an existing project's own
`before-signoff`/`after-signoff-*` config keeps firing unchanged) — `dev_team.py` resolves this
project's `before-signoff`/`after-signoff-approved` instructions (converting the PR to ready,
assigning the work item, requesting a review, etc.) around `ReadinessCheckStep`'s own resolution
and dispatches them as their own pipeline steps, so a project can configure or disable each piece
independently without needing a separate hand-off state or agent turn.

A task's branch is never automatically registered into its epic's `gh stack` — `readiness_check`
routes straight to `done` once approved. Registering a signed-off task's branch into the stack
(`gh stack link`, via `work-with-stacked-prs`'s `link` operation) is a manual step now, not a
pipeline one; the stack-based review/monitoring tooling (`work-with-stacked-prs`,
`checkout-stack-pr-for-review`, `watch-stack`) is likewise meant for a human to drive by hand.
