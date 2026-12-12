---
name: use-context-file
user-invocable: false
description: Only use when instructed.
---

## Resolving the context file path

The context file for a work item lives at:
  `<DEV_TEAM_STATE_DIR or ~/.dev-team>/<repo-slug>/<work-item-id>.md`

If the argument ends in `.md` or points to an existing file, it is already the `<context-file>` path. Derive the `<work-item-id>` from the filename stem (e.g. `PROJ-228.md` → `PROJ-228`).

Otherwise, if a `<work-item-id>` argument was given, treat it as the `<work-item-id>` and compute the context file path.

If no argument was given at all, use the `identify-project-work-items` skill to determine the `<work-item-id>` from the user's input or conversation context, then compute the context file path from it.

`<skill-dir>` below refers to this skill's own base directory — the "Base directory for
this skill" path shown when this skill was invoked. Resolve it to that literal path; it
is not an environment variable.

```bash
python3 "<skill-dir>/scripts/compute-context-file.py" "<work-item-id>"
```

If the script exits non-zero, stop and report the error.

The script will return the path to the context file. If that file does not exist, stop and
report the error.

## Reading the context file

The context file body is a discussion between the team members (User, Researcher, Planner, Hacker,
Developer, Reviewer, Script Runner). Read it as the project's chat history. Each entry looks like:

```
## <MemberName> (<DateTime>) - <tag>-<id> [<writer identity>]
> every line of the response is block-quoted,
> including blank lines (a bare `>`).
<!-- read: reader-one, reader-two -->
```

The `[<writer identity>]` (e.g. `[Developer-3f9a1c]`) is the unique identity of the agent that
wrote the entry; two Developer instances have different identities. The optional `<!-- read: ... -->`
line lists the readers that have read the entry (the step machine is `step-machine`); a legacy
`<!-- consumed -->` line means "read by step-machine". It is bookkeeping, the entry is still history.

Writer and reader identities may contain only letters, digits, `_`, `-` and `.` (no spaces, commas
or newlines), starting with a letter or digit; the scripts reject anything else with exit 2.

**Never read the discussion by opening the file.** Use the read script (rules below), which leaves
out the frontmatter and the Project Configuration JSON unless you ask for them.

The first `User` entry (tag `invocation`) is the verbatim text the user typed to invoke the
command that started this workflow — e.g. `/implement feature 1 from xyz_spec.md, using the
current branch as the base. There is no work item for it, so skip any work item updating steps.`
**`User` entries take priority: read them before acting on any other part of the context file or
on your own skill's default role instructions, and treat them as superseding both whenever they
conflict** — e.g. an instruction there to skip work-item updates overrides a skill's own default
step that would otherwise create or update one. Later `User` entries (feedback, answers) are the
latest word and win over earlier agent entries. This applies to every skill and agent that reads
this context file, not just this one.

Context files from older runs may hold `<!-- section:Name -->` blocks instead; `dev_team.py`
converts them to entries the next time it saves.

### The read script

```bash
python3 "<skill-dir>/scripts/context_read.py" --context-file <context-file> --reader <identity> \
  [--since-last-read] [--include-frontmatter] [--include-config] [--tag <tag>]
```

| Argument | Meaning |
|---|---|
| `--reader` | Your reader identity: your own unique writer identity (e.g. `Developer-3f9a1c`) if you are a spawned agent; `top-level` for the agent talking to the user; `orchestrator` for the orchestrator. `step-machine` is reserved for `dev_team.py` |
| (default mode) | The full discussion, with a `--- new entries below ---` line before the first entry you have not read; marks nothing. Use this when you start fresh: you still get the whole history |
| `--since-last-read` | Only entries you have not read yet, then marks them read for you. Use this only if you persist between calls: a **resumed worker** (the pipeline resumes a Developer, Researcher or Reviewer for later rounds, see "Worker registry" below), the top-level agent, the orchestrator. A freshly spawned worker uses the default mode for its first read. Takes the lock |
| `--include-frontmatter` | Also print the YAML frontmatter |
| `--include-config` | Also print the Project Configuration section. Use this instead of reading the file for the configuration |
| `--tag <tag>` | Only entries with this tag (e.g. `brief`, `work`, `review-notes`) |

Appending to an entry clears its read markers, so an extended entry reads as unread again.

Read `<context-file>` and extract these YAML frontmatter fields:

| Field | Meaning |
|---|---|
| `work_item_id` | The work item actively being worked on |
| `spec_path` | Path to the spec file: repo-relative, or absolute for a spec outside the repo such as a local copy of a Confluence page. Set only by the `/implement` pipeline's `researching` step, before any other step runs. Every other skill and agent reads the spec from here and never searches for one itself (may be empty outside that pipeline) |
| `working_branch` | The working branch for this task-work-item (may be empty) |
| `base_branch` | Base branch this task-work-item's working branch was created from (may be empty) |
| `parent_work_item` | The parent feature-work-item ID, if one was found (may be empty) |
| `pr_url` | URL of the GitHub PR (may be empty) |
| `state` | Current workflow state |
| `tracked_work_item` | `false` when `work_item_id` is a locally-generated slug, not a tracker key (see below). Missing or empty means `true` |
| `plan_file` | Path to a Plan Mode plan `/implement` was given (may be empty) |
| `source_checkout` | The checkout `/implement` was invoked from, where a documentation edit lives (may be empty) |
| `spec_source` | Where the Researcher found the spec, or what it wrote it from, e.g. `repo`, `confluence`, `plan`, `request` (may be empty) |

**Untracked runs (`tracked_work_item: false`).** `/implement` was given no work item key (e.g. a
Plan Mode plan or a description of the change). `work_item_id` is a natural slug (e.g.
`add-csv-export`) that names the context file, branch, and PR, but it isn't a tracker key. Every
skill and agent must skip any step that reads, updates, assigns, transitions, or comments on a
work item in Jira or GitHub Issues, and must not link a work item from commits or PRs. Treat
those steps as not applicable (succeed without doing them), not as failures. This takes
precedence over a skill's own defaults, the same way the `Invocation` section does.

Fields marked "may be empty" are not guaranteed to be set — a caller that needs one and finds it
empty must compute it itself (see e.g. `ensure-working-branch`) rather than assuming a default.

## Confirming the working branch

If you are about to read or write repository files (not just the context file itself), confirm
the working branch here:

- If `working_branch` is empty: invoke the `ensure-working-branch` skill with the `work-item-id`
  to compute, create, and check it out. If it reports anything other than the literal word
  `successful`, stop and report the failure in detail — do not proceed to read or write any
  other repository file.
- If `working_branch` is set: cheaply confirm the repo is actually on it —
  `git rev-parse --abbrev-ref HEAD` and compare to `working_branch`. If they match, no further
  action is needed. If they don't match (or you need to confirm it's up to date with the remote),
  invoke `ensure-working-branch` — it re-checks the context file's already-known fields itself
  and only recomputes what's actually missing. If it reports anything other than the literal
  word `successful`, stop and report the failure in detail — do not proceed to read or write any
  other repository file.

Skip this whole check if you only need to read context-file fields and won't touch any other
repository file this turn. The Researcher's `research-spec` also skips it: it runs before the
working branch exists, and only reads the repo.

The context file also carries a `<!-- section:Project Configuration -->` body section: the full merged project
configuration (the same JSON `get-project-configuration` returns), computed once at the start
of the pipeline workflow. If this section exists, do not use the `get-project-configuration`
skill again; read it with `context_read.py --include-config`.

## Writing to the context file

Report to your teammates by adding a chat entry, never by editing the file by hand. Use the write
script; it takes the file lock and replaces the file atomically, so parallel agents never lose
each other's entries:

```bash
python3 "<skill-dir>/scripts/context_write.py" --context-file <context-file> \
  --writer <writer identity> --topic <topic> <<'MSG'
<what you are reporting, as a progress report to the rest of the team>
MSG
```

| Argument | Meaning |
|---|---|
| `--writer` | Your unique identity: `<AgentType>-<6 hex>`, e.g. `Developer-3f9a1c` (use `_` for spaces: `Script_Runner-3f9a1c`). The type must be a team member (User, Researcher, Planner, Hacker, Developer, Reviewer, Script Runner, Orchestrator). When you are spawned by `workflow-worker` or `workflow-script`, use the identity you were given; keep using the same one for the whole run |
| `--topic` | The activity ID (the entry tag): `spec-research`, `workspace-setup`, `brief`, `work`, `refactor-summary`, `review-notes`, `readiness-research`, `readiness-review`, `readiness-build`, `validate-result`, `pr-url`, `logs`, `last-failure`, `user-input`, `question`. Unknown topics are rejected |
| stdin | The message |

Rules:

- If the last entry in the discussion has the same writer identity and the same topic, your message
  is appended to that entry; otherwise it starts a new entry. So several writes in a row about one
  activity make one entry, and a different agent or activity always starts its own. Appending
  clears that entry's read markers, so every reader (including the step machine) sees it as new.
- After your write, the entry you wrote (or appended to) is marked read by your own writer
  identity, but only if you had read every earlier entry. If anything before it is unread by you,
  nothing is marked, so a resumed worker's next `--since-last-read` still shows what it missed.
  Other readers' markers are never touched by this rule.
- Write the whole deliverable in one call when you can; never edit or delete an earlier entry.
- Never write to the file with `Edit` or `Write` except for frontmatter fields (below). A frontmatter
  edit is not locked: do it only for the fields your skill owns.
- The script prints the entry ID and exits 0. Exit 2 means the arguments or file were bad (message
  on stderr): fix and retry, never skip the write.

## Asking the user a question

An agent that cannot continue without the user writes the question; it never asks in chat:

```bash
python3 "<skill-dir>/scripts/context_ask.py" --context-file <context-file> --writer <identity> <<'Q'
<the question>
Q
```

This writes a `question`-tagged entry whose text starts with `Question for the user:`. A question
is open until a `User` entry comes after it. Always find questions by the `question` tag (the get
script), never by searching for the phrase. Each question is its own entry, even when the same
agent asks twice in a row.

The top-level agent (the one talking to the user) reads the open question without reading the whole
file:

```bash
python3 "<skill-dir>/scripts/context_get_question.py" --context-file <context-file>
```

It prints `{"id": ..., "question": ...}` and exits 0 when a question is open; it prints nothing and
exits 1 when none is. The top-level agent shows the question to the user, then records the answer in
the user's own words (verbatim) as the `User`:

```bash
python3 "<skill-dir>/scripts/context_write.py" --context-file <context-file> \
  --writer User --topic user-input <<'MSG'
<the user's reply, verbatim>
MSG
```

and resumes the orchestrator with `continue`. A subagent never writes `User` entries: only the
top-level agent, quoting the user.

## Worker registry

The frontmatter `workers:` list records the live, resumable workers, one flat string each:
`<identity>|<agent-id>|<reuse-key>|<step>|<resumes>` (for example
`Developer-3f9a1c|a1b2c3|developer|fixing|2`). `dev_team.py` reads it to decide whether a step
resumes an existing worker or spawns a new one. Only the orchestrator changes it, with the script
below (never by hand: it takes the lock and replaces the file atomically):

```bash
python3 "<skill-dir>/scripts/context_workers.py" --context-file <context-file> <command> ...
```

| Command | Arguments | Effect |
|---|---|---|
| `register` | `--identity --agent-id --reuse-key --step` | Add a worker (resume count 0), dropping any earlier entry with the same reuse key or identity: one live worker per reuse key |
| `lookup` | `--reuse-key` | Print the latest entry for that key as JSON; exit 1 if none |
| `replace` | `--old-identity --identity --agent-id --reuse-key --step` | Drop the old entry (and any other entry with the same reuse key) and register the new worker |
| `remove` | `--identity` | Delete the entry; exit 1 if it was not registered |
| `bump` | `--identity` | Count one resume by hand; prints the new count. The step machine counts pipeline resumes itself, so the pipeline never calls this |

Every update drops malformed registry lines, which reads already skip. Exit 2 means bad arguments (message on stderr). You, as a worker, never call this script.

## Updating frontmatter fields

Frontmatter is outside the scripts. Use `Edit` to update the existing `field: value` line in the YAML frontmatter block.
