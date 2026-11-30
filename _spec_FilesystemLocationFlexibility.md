# Filesystem-Path Location Flexibility for Planning Documents

> **Status:** Draft
> **Design:** `docs/_design_location-flexibility.md` (Deliverable 1)
> **Architecture doc:** — none yet; authored by `dev-spec-task-breakdown`'s unconditional final
> "Author design documentation" task once implementation completes

## Contents

- [Overview](#overview)
- [Responsibilities & Boundaries](#responsibilities--boundaries)
- [Key Design Decisions](#key-design-decisions)
- [Component Breakdown](#component-breakdown)
- [Planned Implementation](#planned-implementation)
- [Related Features](#related-features)
- [Open Questions](#open-questions)
- [Related Docs](#related-docs)
- [Tasks](#tasks)

## Overview

Today, a planning document (Proposal, Detailed Design, or Dev Spec) is assumed to be a repo-local
file, discovered purely by content-grepping for an embedded work-item-id. This spec implements
Deliverable 1 of AIP-10's Detailed Design: letting such a document live at *any* filesystem
path — inside the repo (unchanged), outside it, or shared across repos — with no dependency on
Confluence support (Deliverable 2+). It covers both halves of that: an author can save a document
outside the repo in the first place, and a later cold start (knowing only a work-item-id) can find
it again, via a durable marker recorded in the work item's own description rather than grep.

## Responsibilities & Boundaries

- **Owns:** resolving a planning document's location to either today's repo-local case (grep,
  unchanged) or a non-repo-local filesystem path; writing a `**Document Location:**` marker into a
  tracked work item's description when a document is non-repo-local; discovering that marker on a
  cold start from just a work-item-id, including the one new agent dispatch that requires.
- **Does not own:** Confluence or any other external-service location kind (AIP-25+), native
  Confluence-comment review (AIP-26), write-back conflict reconciliation (AIP-27), and the
  `documentation.architecture` category (out of scope per the Detailed Design).
- **Integrates with:** `/implement`'s `spec-finding` pipeline state (`FindSpecStep` in
  `dev_team.py`), the `write-proposal`/`write-detailed-design`/`write-dev-spec` commands,
  `source-work-item-sync` and `dev-spec-task-work-items` (marker writing), `work-with-Jira-tasks`/
  `work-with-GitHub-issues` (marker reading, via the new dispatched agent), and the pipeline
  context file's `spec_path` field.

## Key Design Decisions

### Cold-start marker discovery needs a new, narrowly-scoped agent dispatch

_Context:_ The Detailed Design states Deliverable 1 needs "no new agent dispatch" because a
non-repo-local filesystem path is "still a plain local read/copy." That's true once the location
is *known*. But discovering it cold (FR-13: resolving a non-repo-local document's location from
just a work-item-id, by reading the work item's description marker) requires reading that
description from Jira/GitHub — and this pipeline has no direct REST client anywhere; every
Jira/GitHub read today goes through an MCP tool held by a spawned agent (confirmed: no non-agent
path exists in `workflow-orchestrate/scripts/`). `FindSpecStep.get_actions()` itself returns `[]`
today — pure inline Python, zero dispatch.
_Decision:_ Add exactly one new dispatch branch to `FindSpecStep`, reusing the same `spawn_agent`
action shape `PlanStep` already uses. It fires only when `ctx.spec_path` is still unresolved *and*
the repo-local grep search comes up empty — i.e., only on a genuine cold start for a non-repo-local
document. The dispatched agent (see Component Breakdown) holds only work-tracking MCP tools,
reads the work item's description, parses the marker, and reports back `kind` + `location` (or
"no marker found"). AIP-25 (Confluence) extends this same dispatch to also fetch/mirror when
`kind` comes back `confluence`; this deliverable only ever produces `kind: filesystem`.
_Consequences:_ One new minimal agent/skill pair to maintain, scoped tightly enough that FR-9
(no pipeline agent other than this one ever holds a location-adapter tool) still holds — this
agent holds work-tracking tools, not Confluence ones, until AIP-25 extends it. The repo-local path
is completely unaffected: it still resolves inline, with no dispatch, exactly as today (FR-2).

### `documentation.specs`/`documentation.dev-specs` gain an explicit `kind` field

_Context:_ FR-1 requires declaring a location kind (filesystem or, later, Confluence) "without
changing any other field's shape." `merge_config.py` enforces no schema today — `location`/
`name-format`/`search` are free-form strings nothing validates.
_Decision:_ Add an optional `kind` key to each category's config block, defaulting to `filesystem`
when absent (every existing project's config keeps working with zero changes — FR-2). AIP-25 adds
`confluence` as the only other accepted value. `kind` is read, not yet acted on beyond defaulting,
by anything built in this deliverable — `find_spec_file()` only ever sees `filesystem` for now.
_Consequences:_ The schema is forward-compatible with AIP-25 without this deliverable needing to
know anything about Confluence.

### `find_spec_file()` honors `documentation.dev-specs.location`, via the configured `search` command

_Context:_ `find_spec_file()` (`dev_team.py`) currently ignores `documentation.dev-specs.search`
and `.location` entirely — it hardcodes `REPO_ROOT.rglob("_spec_*.md")`, filters by content match,
and forces the result repo-relative (`.relative_to(REPO_ROOT)`, which raises for anything outside
the repo). Meanwhile, `run_validation.py` already shells out to project-configured command strings
(the `validation` list), and `find-repo-documentation` already runs `documentation.architecture
.search` as a literal shell command — so executing a project-configured search command from this
code path is consistent with existing practice, not a new category of risk.
_Decision:_ Generalize `find_spec_file()` to substitute `<work-item-id>` into
`documentation.dev-specs.search` and run it via `subprocess` (matching `run_validation.py`'s
pattern), resolving `documentation.dev-specs.location` per `get-project-configuration`'s own
stated path convention (`~`-relative, else repo-root-relative) as the command's working directory.
The shipped default `search` (`grep -rl "<work-item-id>" . --include="_spec_*.md"`) run from the
default `location` reproduces today's matching behavior exactly, satisfying FR-2. Drop the forced
`.relative_to(REPO_ROOT)` — store whatever path the search returns, resolved to absolute, and let
the caller decide how to display/store it.
_Consequences:_ A project can point `documentation.dev-specs.location` at any path (inside or
outside the repo) and `.search` at any command, and `find_spec_file()` honors it without
special-casing "outside the repo" as a distinct code path. `write-dev-spec`'s own "check for an
existing dev spec" step (`write-dev-spec.md` step 2) already substitutes into the configured
`search` string and runs it via the agent session's own Bash tool — a real shell, which expands
`~` and resolves absolute paths natively — so it already honors any `location`/`search` a project
configures, including one outside the repo. No change needed there; only `find_spec_file()`'s
hardcoded Python logic was the gap.

### Marker format and write path

_Context:_ FR-12 requires recording a non-repo-local document's location in its work item's
description with no separate manual step. `source-work-item-sync` and `dev-spec-task-work-items`
already have a replace-vs-update dispatch for writing descriptions; neither has a structured-line
mechanism today.
_Decision:_ A single line, `**Document Location:** filesystem <path>` (the `<kind>` token is
literal `filesystem` here; AIP-25 adds `confluence <url>`), appended to the description content
each skill already assembles — included only when the document being synced resolved to a
non-repo-local location; omitted entirely for the repo-local case (no behavior change, FR-2).
`<path>` is stored absolute, or `~`-relative, matching `get-project-configuration`'s own
convention, so it round-trips through `find_spec_file()`'s same path resolution.
_Consequences:_ No new config or gating needed — the marker rides along on each skill's existing
replace/update decision for the rest of the description.

## Component Breakdown

| Component | Type | Responsibility | Depends on |
|---|---|---|---|
| `find_spec_file()` (`dev_team.py`) | Testable | Resolve a work-item-id to a spec file path by running the configured `search` command from the configured `location`; no longer forces a repo-relative result | `get-project-configuration` |
| `FindSpecStep` (`dev_team.py`) | Orchestrator | Decide inline-resolve vs. dispatch based on whether `find_spec_file()` found anything | `find_spec_file()`, `spec-locator` agent dispatch |
| `dev-team:spec-locator` (new agent) + `find-document-location` (new skill) | Orchestrator | Read one work item's description via the matching work-tracking adapter, parse the `**Document Location:**` marker, report `kind`/`location` or "none found" | `work-with-Jira-tasks`, `work-with-GitHub-issues` |
| `PipelineContext.spec_path` (`pipeline_context.py`) | Wrapper | Already round-trips any string value correctly (verified: `load()`'s `line.partition(":")` splits only on the first colon, so a path or URL containing further colons is unaffected) — no change needed | — |
| `write-proposal` / `write-detailed-design` (commands) | Wrapper | Already accept an arbitrary path/location as free text with no repo-relativity check (verified) — no change needed beyond passing the resolved path through unchanged for the marker-write step below | — |
| `source-work-item-sync` | Testable | Add the `**Document Location:**` marker line to its assembled description content when the synced document is non-repo-local | `get-project-configuration` |
| `dev-spec-task-work-items` | Testable | Same marker addition for dev specs | `get-project-configuration` |
| `documentation.specs`/`.dev-specs` config schema | Wrapper | Accept the new optional `kind` key (default `filesystem`) | `merge_config.py` |

## Planned Implementation

### Interfaces

`find_spec_file(work_item_id: str, config: dict) -> Path | None` — resolves via the configured
search command; returns `None` (not a `sys.exit`) when nothing matches, so `FindSpecStep` can
fall through to the dispatch branch instead of hard-failing.

`find-document-location` skill contract (new): given `work_item_id`, resolve the provider via
`get-project-configuration`'s `work-tracking`, fetch the item's description via the matching
`work-with-<provider>` adapter, and return one of:
- `{"kind": "filesystem", "location": "<path>"}`
- `{"kind": "none"}` (no marker found — `FindSpecStep` reports today's existing "no document
  found for this work item" failure)

### Key Classes

```mermaid
flowchart TD
    A["FindSpecStep.get_actions()"] --> B{"ctx.spec_path already set?"}
    B -- yes --> C["return [] (no dispatch, early return — FR-11)"]
    B -- no --> D["find_spec_file(work_item_id, config)"]
    D -- found --> E["set ctx.spec_path inline, return [] (unchanged today's path)"]
    D -- not found --> F["spawn_agent: dev-team:spec-locator / find-document-location"]
    F -- "kind: filesystem" --> G["set ctx.spec_path from reported location"]
    F -- "kind: none" --> H["fail: no document found for this work item"]
```

### Data Flow

Write side: `write-proposal`/`write-detailed-design` resolve a save location from the user (already
free-form) → the document is written there → `source-work-item-sync` assembles the work item's
description update, adding the marker line when the location is non-repo-local → the provider
adapter writes it.

Read side (cold start): `/implement`'s `spec-finding` state runs `FindSpecStep` per the flowchart
above. Every step downstream of `spec-finding` (`planning`, `implement`, `review`, ...) reads
`ctx.spec_path` and needs no work-tracking or location-adapter tool grant at all — unchanged from
today.

## Related Features

| Feature | Scope |
|------|-------|
| [AIP-25: Confluence location adapter](https://jodasoft.atlassian.net/browse/AIP-25) | Extends `dev-team:spec-locator`'s dispatch to fetch/mirror a `kind: confluence` result; adds Confluence as a save location for `write-*` commands |
| [AIP-26: Confluence-native review round](https://jodasoft.atlassian.net/browse/AIP-26) | `document-discussion` dispatch per location kind |
| [AIP-27: Confluence conflict reconciliation](https://jodasoft.atlassian.net/browse/AIP-27) | Automatic reconciliation on a Confluence write-back version conflict |

## Open Questions

_(None — the one real gap found during drafting, the cold-start dispatch question, was resolved
with the user; see Key Design Decisions.)_

## Related Docs

- `docs/_design_location-flexibility.md` — the finalized Detailed Design this spec implements
  (Deliverable 1 section)
- `_doc_Projects.md` — repository layout
- `_doc_WorkflowEventHooks.md` — the `instructions:`/`run-event-hooks` mechanism (not used by this
  feature, but the closest existing precedent for a config-driven pipeline extension point)

## Tasks

### Task 1: Add `kind` field to the documentation config schema 🤖

**Depends on:** — none —

Add an optional `kind` key (`filesystem` | `confluence`) to `documentation.specs`/
`.dev-specs` config blocks, defaulting to `filesystem` when absent.

- [ ] `merge_config.py` passes an unrecognized `kind` value through unchanged (still schema-less;
      validation is deferred to whichever code path first needs to act on it)
- [ ] A project with no `kind` key set sees `kind: filesystem` after merging — zero config changes
      required for any existing project (FR-2)
- [ ] `get-project-configuration/SKILL.md`'s `documentation` section documents the new field

### Task 2: Generalize `find_spec_file()` and `FindSpecStep`'s repo-local path 🤖

**Depends on:** — none —

Replace `find_spec_file()`'s hardcoded `REPO_ROOT.rglob("_spec_*.md")` + forced
`.relative_to(REPO_ROOT)` with: substitute `<work-item-id>` into `documentation.dev-specs.search`,
run it via `subprocess` from `documentation.dev-specs.location` (resolved per
`get-project-configuration`'s `~`-or-repo-root convention), and return `None` instead of exiting
when nothing matches.

- [ ] A project using the shipped default `location`/`search` sees identical results to today's
      hardcoded rglob, for the same work-item-id (FR-2 — verified by running the existing
      `test_dev_team.py` suite unchanged plus new cases for this function)
- [ ] A project with `documentation.dev-specs.location` pointed outside the repo resolves a match
      there without raising
- [ ] `find_spec_file()` returns `None` (not `sys.exit`) when nothing matches, and `FindSpecStep`
      falls through to Task 3's dispatch branch instead of hard-failing
- [ ] `FindSpecStep.handle_results()`'s early-return-if-already-resolved guarantee
      (`if ctx.spec_path: return "spec_found"`) is unchanged

### Task 3: Add `find-document-location` skill, `dev-team:spec-locator` agent, and `FindSpecStep`'s dispatch branch 🤖

**Depends on:** Task 2

New narrowly-scoped agent + skill pair: given a `work_item_id`, resolve the provider via
`work-tracking`, fetch the work item's description through the matching `work-with-<provider>`
adapter, parse a `**Document Location:**` marker line, and report `{"kind": "filesystem",
"location": "<path>"}` or `{"kind": "none"}`. `FindSpecStep.get_actions()` dispatches this agent
(via the same `spawn_agent` action shape `PlanStep` already uses) only when `find_spec_file()`
returns `None`.

- [ ] `dev-team:spec-locator` is granted only work-tracking MCP tools — no Confluence or other
      location-adapter tool (FR-9)
- [ ] Given a work item whose description contains `**Document Location:** filesystem <path>`,
      `find-document-location` reports that `kind`/`location` pair
- [ ] Given a work item description with no such marker, it reports `{"kind": "none"}` and
      `FindSpecStep` surfaces today's existing "no document found for this work item" failure
      (unchanged failure mode, per the Detailed Design's Detailed Behavior section)
- [ ] The dispatch fires at most once per task run — once `ctx.spec_path` is set, re-entry into
      `spec-finding` returns immediately without re-dispatching (FR-11)

### Task 4: Write the `**Document Location:**` marker from `source-work-item-sync` and `dev-spec-task-work-items` 🤖

**Depends on:** Task 1, Task 3

Both skills append `**Document Location:** filesystem <path>` to the description content they
already assemble, only when the document they're syncing resolved to a non-repo-local location;
omitted entirely for the repo-local case. `<path>` is stored absolute or `~`-relative, matching
`find_spec_file()`'s own resolution convention. Verify end-to-end against `write-proposal`/
`write-detailed-design`, which already accept an arbitrary save location as free text with no
code change needed on their side.

- [ ] Saving a Proposal/Detailed Design to a path outside the repo results in a
      `**Document Location:** filesystem <path>` line in the tracked work item's description
- [ ] Saving to a repo-local path results in no marker line — description content is
      byte-for-byte what it is today (FR-2)
- [ ] Revising a document already at a non-repo-local location updates the existing marker line
      rather than duplicating it (via each skill's existing replace-vs-update dispatch)
- [ ] `dev-spec-task-work-items` applies the same marker rule for dev specs

### Task 5: Fixture-based integration test for the full cold-start flow 🤖

**Depends on:** Task 3, Task 4

Follow the `run-hook-instructions` fixture pattern (`plugins/dev-team/fixtures/run-hook-
instructions/`) — no fixture exists for `spec-finding`/`FindSpecStep` today. Covers the Detailed
Design's Success Metrics 1 and 3.

- [ ] **Given** a work item whose description carries a `**Document Location:** filesystem <path>`
      marker pointing outside the repo, **when** `/implement` runs `spec-finding` cold (no
      `ctx.spec_path` set, repo-local search finds nothing), **then** the pipeline dispatches
      `dev-team:spec-locator` exactly once, resolves `ctx.spec_path` to that location, and every
      downstream step (`planning`, `implement`, `review`) reads it with no work-tracking or
      location-adapter tool grant of its own
- [ ] **Given** the same task re-entering `spec-finding` on a later pipeline run with
      `ctx.spec_path` already set, **when** `spec-finding` runs again, **then** no dispatch occurs
      (the fixture's mocked `spec-locator` call is asserted to fire at most once across the run)
- [ ] **Given** a project that never configures a non-default `location`/`kind`, **when** the same
      fixture runs, **then** behavior is identical to today's repo-local-only flow (regression
      guard for FR-2 / Scenario 5)

### Task 6: Author design documentation 🤖

**Depends on:** Task 1, Task 2, Task 3, Task 4, Task 5

Unconditional final task: once implementation completes, write `_doc_FilesystemLocationFlexibility.md`
per `write-repo-documentation`, and this spec persists afterward for harvesting.

- [ ] `_doc_FilesystemLocationFlexibility.md` written describing the shipped mechanism
- [ ] Cross-references `docs/_design_location-flexibility.md` (the Detailed Design this
      implements) and this spec
