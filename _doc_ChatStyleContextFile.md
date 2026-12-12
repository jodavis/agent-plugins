# Chat-Style Context File

Summary: The dev-team context file is frontmatter, a Project Configuration section, and then a chat-style discussion of block-quoted entries from team members, which the step machine reads by member and step marker tag.

## Layout

1. YAML frontmatter: structured, script-readable pipeline state (unchanged).
2. `<!-- section:Project Configuration -->`: the merged project configuration JSON. It is not discussion; the chat parser ignores it.
3. The discussion: one entry per response, in the order they were ingested.

```
## <TeamMemberName> (<DateTime>) - <tag>-<id> [<writer identity>]
> Every line of the response is block-quoted,
>
> blank lines included (a bare `>`).
<!-- read: reader-one, reader-two -->
```

- `<TeamMemberName>`: `User`, `Researcher`, `Planner`, `Hacker`, `Developer`, `Reviewer`, `Script Runner` (and `Orchestrator` for failure notes the step machine itself records).
- `<DateTime>`: ISO 8601 with a timezone, set when the response was ingested.
- `<id>`: generated at write time as `<tag>-<6 hex>`. Agents are never passed an ID.
- `[<writer identity>]`: optional; the unique identity of the writer, `<AgentType>-<6 hex>` (e.g. `Developer-3f9a1c`). Two Developer instances have different identities. The identity is how the write script decides to append (below). Entries without it (legacy, step machine) have none.
- An entry starts at its header and ends at the first line that is not block-quoted. Text outside entries is ignored.
- The optional `<!-- read: a, b -->` line directly after an entry lists the readers that have read it, one marker per reader identity. The step machine is the reader `step-machine`; its "latest unconsumed entry" lookups mean "latest entry `step-machine` has not read". A legacy `<!-- consumed -->` line loads as `read: step-machine`. Appending to an entry clears its markers.
- The `User` entries take priority over every other entry.

## Step marker tags

One member can write several kinds of output, so the ID prefix is a tag that says which kind. The step machine reads "the latest unconsumed entry with this tag".

| Tag | Member | Meaning |
|---|---|---|
| `invocation` | User | What the user typed to start the workflow |
| `spec-feedback`, `user-input` | User | Feedback rounds, answers to questions |
| `spec-research`, `readiness-research` | Researcher | Spec research, readiness-check validation |
| `workspace-setup`, `brief` | Planner | Workspace report, task brief |
| `work` | Hacker, then Developer | Implementation summary, then each fix summary (all kept, in order) |
| `refactor-summary` | Developer | Refactor report |
| `review-notes`, `readiness-review` | Reviewer | Review, readiness-check review |
| `validate-result`, `readiness-build`, `logs` | Script Runner | Script results and log links |
| `last-failure` | Orchestrator | Why the previous attempt failed |
| `pr-url` | Developer | The created PR |
| `question` | Orchestrator, or whoever asks | A question for the user, text starting `Question for the user:` |

## Writing and reading

- Everything reads and writes the discussion through four scripts in `skills/use-context-file/scripts/` (rules in that skill's `SKILL.md`), built on the one parser/formatter, `context_chat.py`. The `.pending/` scratch files, `merge_pending_deliverables()` and `write-scratch-deliverable` are gone.
- `context_write.py --writer <identity> --topic <tag>`: if the last entry has the same writer identity and the same topic, the message is appended to it (clearing its read markers); otherwise it starts a new entry. Takes an exclusive `flock` on `<file>.lock` (bounded wait) and replaces the file atomically (temp file + `os.replace`), because `readiness_check` runs agents in parallel. `PipelineContext.save()` takes the same lock and merges in entries and read markers other writers added since its `load()`.
- `context_read.py --reader <identity>`: the discussion without frontmatter or Project Configuration (`--include-frontmatter`, `--include-config` to ask). Default mode: the full history with a `--- new entries below ---` line before the first entry this reader has not read; marks nothing. `--since-last-read`: only unread entries, marked read under the lock, for readers that persist between calls (the top-level agent `top-level`, the orchestrator `orchestrator`). `--tag` filters.
- `context_ask.py` writes a `question` entry; `context_get_question.py` prints the open one (open = no `User` entry after it; found by tag, never by phrase), exit 1 if none. The top-level agent reads the question that way, records the user's verbatim answer with `context_write.py --writer User --topic user-input`, and resumes the orchestrator with `continue`. A subagent never records the user's answer: the permission check blocks that as undermining oversight, while the top-level agent quoting the user is legitimate.
- Writer read marker: after a write (a new entry or an append), the writer's own identity is added to the written entry's read markers, but only if the writer had read every earlier entry (an empty discussion counts). Otherwise nothing is marked, so a worker that missed entries still sees them on its next `--since-last-read`. The check uses the state before the write; an append still clears every marker first. Other readers' markers are untouched. `context_ask.py` goes through the same code.
- Worker reuse: git history shows no earlier mechanism, so this is new. A registry of live workers, `workers:` in the frontmatter (one flat string each: `<identity>|<agent-id>|<reuse-key>|<step>|<resumes>`), lets resumed workers keep their conversation and read with `--since-last-read` under their own identity. `dev_team.py` decides per step and puts `worker: {mode: resume|spawn, identity, agent_id and fallback_identity (resume only), reuse_key, step}` in each `spawn_agent` / `run_script` descriptor. It generates every identity, including `fallback_identity` for a resume that fails, and counts each resume it emits (applied to the on-disk registry in `save()`, not counted again when a pending step is re-emitted), so the cap does not depend on the orchestrator. It clears the registry when the pipeline ends. The orchestrator, the only one that learns agent IDs, registers workers with `context_workers.py` (`register`, `lookup`, `replace`, `remove`, `bump`: locked, atomic). `register` and `replace` keep one entry per reuse key, and every update drops malformed lines. `PipelineContext.save()` keeps the on-disk `workers:` list unless the run itself changed it.
  - Rules per role: Developer reuses across `creating_pr`, `fixing`, `fixing_pr` (the Developer creates the PR, so PRs are attributed to the Developer, not the Hacker) (the `refactoring` Developer is the first one registered); Researcher across `researching` rounds; Reviewer across `reviewing` rounds. Hacker, Planner, Script Runner, readiness-check members, hook-runner and troubleshooter always spawn fresh (independent starts or parallel items).
  - Cap: `pipeline.worker-resume-cap` (default 5, `0` = never resume). After that many resumes of a worker, the next step spawns a fresh one.
  - Mechanism: `SendMessage` is added to the orchestrator agent's tools and it resumes the worker itself. Verified live on 2026-12-12 from a top-level session: a subagent loaded the deferred `SendMessage` tool with `ToolSearch`, spawned a child with `Agent` ("Remember the word PINEAPPLE"), then sent it a follow-up question with `SendMessage`. The call returned `success` ("queued for delivery ... at its next tool round"), and the resumed child answered "PINEAPPLE", so it kept its conversation. The resumed worker's reply arrives asynchronously, as a hand-back, the same way a background spawn's report does. The orchestrator's tools list therefore names both `SendMessage` and `ToolSearch`. The alternative, a `resume: open` response shape that has the top-level skill resume the worker, was not built.
  - Fallback: if a resume fails for any reason (no tool, agent ID unknown, session restarted), the orchestrator spawns a fresh worker with a new identity and runs `context_workers.py replace`; it does not call the troubleshooter for a failed resume. Worst case is the previous behavior of a fresh spawn each time. A fresh spawn reads the full history (default mode).
  - A `--resume` from a terminal `failed` state starts with an empty registry (it is cleared at terminal state), so workers spawn fresh.
- `PipelineContext` (`pipeline_context.py`) exposes the same per-step fields as before (`brief`, `review_notes`, ...) as a view over the entries. Setting a field adds an entry; clearing it marks the active entry consumed. The parser/formatter is `context_chat.py`.
- A script's log paths (`build_log`, `test_log`) are also reported as a `Script Runner` entry when they change.
- A context file with legacy `<!-- section:X -->` blocks still loads; the next `save()` rewrites it as entries.
