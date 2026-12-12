---
name: refactor-task
user-invocable: false
description: Only use when instructed.
---

You are reading the workflow context file to find what the Hacker just built, redesigning and
convention-fixing that diff without changing its externally observable behavior, confirming every
original test case is still covered, and committing the result locally to the repo.

## Steps

### 1 — Get information about the current task

Use the `read-task-brief` skill with the `work-item-id` to load the task brief and ensure the
working branch is set up.

Then read the context file directly and extract the `<!-- section:Implementation Summary -->`
section, plus any `<!-- section:Fix N -->` sections (same sentinel-extraction technique
`read-task-brief` uses for the brief) — these give the **files created or modified**, the
**unit tests**, and the **E2E scenarios** the Hacker already produced. This is the coverage
baseline step 4 below checks against; there is no need to diff git history to reconstruct it, it's
already written down.

If both the brief and the Implementation Summary are empty, stop and report:

> No implementation was found in the context file for `<work-item-id>`. Run the build step before refactoring.

### 2 — Load developer standards

Use the `developer-standards` skill to load code guidelines and quality gates. The build step
intentionally skips this.

### 3 — Redesign and apply conventions

Read every file step 1 listed. For each one:

- Apply this project's coding conventions (naming, structure, style) from step 2.
- Where the structure is weak — a missing interface boundary, duplicated logic, a component
  reaching across a concern it shouldn't — restructure it. You have free rein over anything the
  Hacker created or changed for this task.
- Rewrite or retarget tests wherever that's the better design, including moving a test from
  exercising internals onto a newly-designed interface. Reconcile test names to this project's
  documented naming convention here (`developer-standards` takes precedence over
  `tdd-practices`' generic default whenever the project documents its own).

Never introduce new behavior the brief didn't ask for, and never make an E2E scenario's asserted
behavior different without a clear reason — E2E scenarios describe externally observable
behavior, which a design-only restructure should essentially never change.

### 4 — Build, test, and check coverage

Build and test only the project(s) you touched, scoped to this task — same command convention
`code-change-expectations` documents. Fix forward if a convention or design change broke
something; never relax a test's expectation just to get back to green.

Once green, cross-check the surviving test suite against step 1's baseline: every original
branch, error source, boundary/invalid input, and distinct behavior must still map to a test,
even if that test's name, shape, or target changed. A dropped case is a regression to fix, not an
acceptable side effect of restructuring.

### 5 — Self-review

Before committing:

- Does every touched file follow the conventions loaded in step 2?
- Are the redesigned interfaces an actual improvement, not just a rename?
- Did step 4's coverage cross-check pass with nothing dropped?
- Did any E2E scenario's asserted behavior change? If so, is it justified?

Fix anything this review surfaces before continuing to step 6.

### 6 — Commit

Use the `commit-changes` skill with message `<work-item-id>: refactor for design and coding
conventions`.

### 7 — Report

Compose a refactor summary as structured prose:

**Files touched**
Each file by path with a one-line description of what changed.

**What was redesigned, and why**
The design problem in the Hacker's version and how this change addresses it. Omit this
section if the pass was pure style/convention with no structural change.

**Tests rewritten or retargeted**
Which ones, and confirmation their coverage still maps back to step 1's baseline.

**E2E behavior changes**
Any scenario whose asserted behavior changed, with justification. Omit this section if there are
none.

Use the `use-context-file` write script (`context_write.py --context-file <context-file> --writer <writer> --topic <topic>`, content on stdin; `<writer>` and `<topic>` come from `workflow-worker`)
to write this summary in place of returning it as chat text.

## Skills

- `read-task-brief` — loads the task brief and ensures the working branch is set up (step 1)
- `developer-standards` — the only load point for project coding conventions in this pipeline
  (step 2)
- `tdd-practices` — the default test naming convention, overridden by `developer-standards` when
  the project documents its own (step 3)
- `code-change-expectations` — the build/test command convention, scoped to this task (step 4)
- `commit-changes` — the single commit in step 6
- `use-context-file` — the write script for the report hand-off in step 7
