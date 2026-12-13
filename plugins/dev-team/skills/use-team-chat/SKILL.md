---
name: use-team-chat
user-invocable: false
description: Only use when instructed.
---

The team chat is where the team working on a work item talks: the User, Researcher, Planner,
Hacker, Developer, Reviewer, Script Runner, Orchestrator and Troubleshooter. It holds the
discussion so far, the work item's properties (such as `state`, `working_branch` and `pr_url`),
and the project configuration. Use this skill whenever you need to read from or write to it.
Never open, edit or write the chat's file yourself: use the operations below.

`<skill-dir>` below refers to this skill's own base directory — the "Base directory for this
skill" path shown when this skill was invoked. Resolve it to that literal path; it is not an
environment variable. `<context-file>` is the team chat's location: the `--context-file` argument
you were given, or the one you find with "Finding the team chat" below.

## Your identity

Everything you read or write in the chat is done as one identity, `<AgentType>-<6 hex>` (for
example `Developer-3f9a1c`; use `_` for a space: `Script_Runner-3f9a1c`). The type is your team
member type. If you were given an identity (for example by `workflow-worker` or
`workflow-script`), use it, and keep using it for your whole run. The agent talking to the user
reads as `top-level` and writes only as `User`; the orchestrator reads as `orchestrator`.

## Finding the team chat

If the argument ends in `.md` or points to an existing file, it is already the `<context-file>`.
Derive the `<work-item-id>` from the filename stem (e.g. `PROJ-228.md` → `PROJ-228`).

Otherwise, if a `<work-item-id>` argument was given, use it. If no argument was given at all, use
the `identify-project-work-items` skill to determine the `<work-item-id>` from the user's input or
conversation context. Then find the chat:

```bash
python3 "<skill-dir>/scripts/compute-context-file.py" "<work-item-id>"
```

If it exits non-zero, stop and report the error. If the path it prints does not exist, stop and
report the error too, unless you are about to start the chat (below).

## Starting a team chat

Only `create-context-file` starts a team chat. It creates the chat with its properties and the
project configuration, and records the user's invocation as the first `User` message:

```bash
python3 "<skill-dir>/scripts/init-context-file.py" "<work-item-id>" "<context-file>" \
  [--invocation-prompt "<text>"] [--untracked] [--plan-file <path>] [--source-checkout <path>]
```

Pass only the options you were given. Starting a chat that already exists changes nothing. If it
exits non-zero, stop and report the error.

## Getting oriented

When you start work, read everything once: the work item's properties, the project
configuration, and the whole discussion so far.

```bash
python3 "<skill-dir>/scripts/chat_read.py" --context-file <context-file> --identity <identity> --all
```

Read it as the project's chat history. A `--- new entries below ---` line marks where the
messages you had not seen yet begin. Each message is headed by its writer's identity and its
topic (`## Developer-3f9a1c (<DateTime>) - work-<id>`).

**`User` messages take priority: read them before acting on any other part of the chat or on your
own skill's default role instructions, and treat them as superseding both whenever they
conflict.** The first `User` message (topic `invocation`) is the verbatim text the user typed to
start this workflow, e.g. `/implement feature 1 from xyz_spec.md, using the current branch as the
base. There is no work item for it, so skip any work item updating steps.` Later `User` messages
(feedback, answers) are the latest word and win over earlier messages from other members.

The properties you will see:

| Property | Meaning |
|---|---|
| `work_item_id` | The work item actively being worked on |
| `spec_path` | Path to the spec file: repo-relative, or absolute for a spec outside the repo such as a local copy of a Confluence page. Set only by the `/implement` pipeline's `researching` step. Every other skill and agent reads the spec from here and never searches for one itself (may be empty outside that pipeline) |
| `working_branch` | The working branch for this task-work-item (may be empty) |
| `base_branch` | Base branch this task-work-item's working branch was created from (may be empty) |
| `parent_work_item` | The parent feature-work-item ID, if one was found (may be empty) |
| `pr_url` | URL of the GitHub PR (may be empty) |
| `state` | Current workflow state |
| `tracked_work_item` | `false` when `work_item_id` is a locally-generated slug, not a tracker key (see below). Missing or empty means `true` |
| `plan_file` | Path to a Plan Mode plan `/implement` was given (may be empty) |
| `source_checkout` | The checkout `/implement` was invoked from, where a documentation edit lives (may be empty) |
| `spec_source` | Where the Researcher found the spec, or what it wrote it from, e.g. `repo`, `confluence`, `plan`, `request` (may be empty) |

Properties marked "may be empty" are not guaranteed to be set: if you need one and find it empty,
compute it yourself (see e.g. `ensure-working-branch`) rather than assuming a default.

**Untracked runs (`tracked_work_item: false`).** `/implement` was given no work item key (e.g. a
Plan Mode plan or a description of the change). `work_item_id` is a natural slug (e.g.
`add-csv-export`) that names the chat, branch, and PR, but it isn't a tracker key. Skip any step
that reads, updates, assigns, transitions, or comments on a work item in Jira or GitHub Issues,
and don't link a work item from commits or PRs. Treat those steps as not applicable (succeed
without doing them), not as failures. This takes precedence over a skill's own defaults, the
same way `User` messages do.

The project configuration is the full merged configuration (the same JSON
`get-project-configuration` returns). When the chat has it, use it and don't run
`get-project-configuration` again.

## Reading new messages

After you are oriented, read only what is new since you last read. A worker the pipeline
resumes for a later round starts here instead of getting oriented again:

```bash
python3 "<skill-dir>/scripts/chat_read.py" --context-file <context-file> --identity <identity>
```

It prints `--- no new entries ---` when there is nothing new. Add `--topic <topic>` to read only
new messages on one topic.

To read every message on one topic, including ones you have read before (for example the task
brief), add `--all --topic <topic>`.

## Reading or setting one property

```bash
python3 "<skill-dir>/scripts/chat_property.py" --context-file <context-file> get <name>
python3 "<skill-dir>/scripts/chat_property.py" --context-file <context-file> set <name> <value>
```

`get` prints the value, or exits 1 if it is not set. `get project-configuration` prints the
project configuration. Set only the properties your own skill says it sets.

## Posting a message

Report to your teammates as a progress report to the rest of the team:

```bash
python3 "<skill-dir>/scripts/chat_write.py" --context-file <context-file> \
  --identity <identity> --topic <topic> <<'MSG'
<what you are reporting>
MSG
```

`<topic>` is the activity you are reporting on: `spec-research`, `workspace-setup`, `brief`,
`work`, `refactor-summary`, `review-notes`, `readiness-research`, `readiness-review`,
`readiness-build`, `validate-result`, `pr-url`, `logs`, `last-failure`, `user-input`. Your skill
says which one to use.

- Several posts in a row on one topic read as one message, so you can report in parts.
- Post the whole deliverable in one go when you can. Never change or remove an earlier message.
- If posting fails (exit 2, with the reason on stderr), fix the problem and post again; never skip
  it.

## Asking the user a question

If you cannot continue without the user, ask in the chat, never in your own reply:

```bash
python3 "<skill-dir>/scripts/chat_ask.py" --context-file <context-file> --identity <identity> <<'Q'
<the question>
Q
```

The user's answer arrives later as a `User` message on the `user-input` topic.

## Answering a question for the user (top-level agent only)

Only the agent talking to the user does this. Get the waiting question:

```bash
python3 "<skill-dir>/scripts/chat_question.py" --context-file <context-file>
```

It prints `{"id": ..., "asked_by": ..., "question": ...}`, or exits 1 when no question is waiting.
Show the question to the user as it is. Then post the user's reply in their own words, verbatim, as
the `User` on the `user-input` topic (see "Posting a message"). No other agent ever posts as `User`.

## Keeping the worker registry (orchestrator only)

The team chat keeps a registry of the live workers the pipeline can resume: each worker's
identity, its agent ID, its reuse key (the role that is reused, e.g. `developer`) and the step it
serves. Only the orchestrator changes it; workers never do.

```bash
python3 "<skill-dir>/scripts/chat_workers.py" --context-file <context-file> <command> ...
```

| Command | Arguments | Use it to |
|---|---|---|
| `register` | `--identity --agent-id --reuse-key --step` | Record a newly spawned worker. It takes the place of any earlier worker with the same reuse key |
| `replace` | `--old-identity --identity --agent-id --reuse-key --step` | Put a fresh worker in place of one whose resume failed |
| `lookup` | `--reuse-key` | Print the live worker for that role as JSON; exit 1 if none |
| `remove` | `--identity` | Drop a worker; exit 1 if it was not registered |

Exit 2 means bad arguments (message on stderr): stop and report it.

## Confirming the working branch

If you are about to read or write repository files (not just the chat), confirm the working
branch:

- If `working_branch` is empty: invoke the `ensure-working-branch` skill with the `work-item-id`
  to compute, create, and check it out. If it reports anything other than the literal word
  `successful`, stop and report the failure in detail — do not read or write any other
  repository file.
- If `working_branch` is set: confirm the repo is on it with `git rev-parse --abbrev-ref HEAD`.
  If it matches, nothing more is needed. If it doesn't (or you need to confirm it's up to date
  with the remote), invoke `ensure-working-branch`. If it reports anything other than the
  literal word `successful`, stop and report the failure in detail — do not read or write any
  other repository file.

Skip this check if you only read the chat this turn and touch no other repository file. The
Researcher's `research-spec` also skips it: it runs before the working branch exists, and only
reads the repo.
