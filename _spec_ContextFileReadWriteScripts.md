# Context-File Read/Write Scripts

Summary: Replace the `.pending/` scratch-file merge and hand-edited context-file access with four scripts (write, read, ask-user-question, get-user-question) built on `context_chat.py`, with locking, per-reader read markers, and an agent-reuse investigation.

**Source:** the /implement request (including the user's approval of this spec when it agrees with that discussion), the chat-style context file work in PR #346 (branch `dev/claude/chat-style-context-file`, `_spec_ChatStyleContextFile.md`, `_doc_ChatStyleContextFile.md`), and the code in `plugins/dev-team/skills/workflow-orchestrate/` and `plugins/dev-team/skills/use-context-file/`.

**Base branch:** `dev/claude/chat-style-context-file`, not `main`. This work extends that branch's `context_chat.py`, `pipeline_context.py`, and `dev_team.py`; none exist on `main`.

## Background

On the base branch, agents write one scratch file under `.pending/` through `write-scratch-deliverable`, and `merge_pending_deliverables()` in `dev_team.py` appends it as a chat entry on the next orchestration pass. Each entry has at most one `<!-- consumed -->` marker, meaning "the step machine acted on it". Problems this leaves:

- Every skill hand-describes how to read and write the file, so access is inconsistent.
- Writes are not locked, and `readiness_check` runs agents in parallel.
- A single consumed marker cannot express "this reader has seen it" for other readers (a resumed agent, the top-level agent).
- User answers to questions are written by a subagent (the orchestrator), which the permission check blocks as "undermining oversight". The top-level agent recording the user's own words is legitimate.
- The orchestrator relays questions through its response text instead of the top-level agent reading them from the file.

## Approach

All scripts live in one skill folder the others share (suggested: `plugins/dev-team/skills/use-context-file/scripts/`, beside `compute-context-file.py`). They use `context_chat.py` (import it by path or move it; do not write a second parser). All rules for using the scripts go in `use-context-file/SKILL.md`; other skills point there.

1. **Entry format changes (`context_chat.py`).**
   - Header stays `## <Name> (<DateTime>) - <ID>`. The ID stays `<tag>-<hex>` where `<tag>` is the topic (activity ID, e.g. `spec-research`, `work`), so existing tag lookups keep working. The writer identity is a unique agent ID that includes the agent type (e.g. `Developer-3f9a1c`); two Developer instances differ. Carry it in the header in a form that round-trips and that legacy headers without it still parse (exact placement is the implementer's choice).
   - Replace the single `<!-- consumed -->` line with a per-reader marker line directly after the entry, e.g. `<!-- read: <reader-id>, <reader-id> -->`. The step machine's reader identity is `step-machine`. A legacy `<!-- consumed -->` loads as "read by `step-machine`" and is rewritten in the new form on next save. `Entry.consumed` stays as a property meaning "read by step-machine", so `pipeline_context.py`'s "latest unconsumed entry with this tag" lookups keep working.
2. **Write script** (`context_write.py`): `--context-file`, `--writer <identity>`, `--topic <activity-id>`, message from stdin. Takes the lock, re-reads the file, and if the last entry in the discussion has the same writer identity AND the same topic, appends to that entry; otherwise starts a new entry with an ingestion-time timestamp. Writes a temp file in the same directory, then `os.replace`. Lock: `fcntl.flock` on a sibling lock file, with a bounded wait that fails clearly. Appending to an entry clears its read markers (the new content is unread).
3. **Read script** (`context_read.py`): `--context-file`, `--reader <identity>`, optional `--since-last-read`, `--include-frontmatter`, `--include-config`, `--tag`. Default: full discussion, with a divider line before the first entry this reader has not read; marks nothing. `--since-last-read`: under the lock, return only unread entries, mark them read for this reader, write atomically. Frontmatter and Project Configuration are omitted unless asked.
4. **Ask-user-question script** (`context_ask.py`): writes a `question`-tagged entry through the same locked write path, text starting `Question for the user:` then the question. A question is open until a `User` entry comes after it. Find questions by tag, never by searching for the phrase.
5. **Get-user-question script** (`context_get_question.py`): prints the open question (text and entry ID), or nothing with a distinct exit code if none. The top-level agent answers by calling the write script with writer `User`, using the user's own words, then resumes the orchestrator with `continue`.
6. **Step machine as a reader.** `dev_team.py` / `pipeline_context.py` read as `step-machine`. Remove `merge_pending_deliverables()` and the `.pending/` directory handling. The `ask_user` flow (ResearchStep spec approval and the like) writes its question through the ask script and treats the next `User` entry as the answer.
7. **Orchestration.** Update `workflow-orchestrate/SKILL.md` step 3 ("Question"): the top-level agent runs the get-question script, shows the question, writes the answer as `User` with the write script, then `SendMessage`s `continue`. Update `references/orchestration-loop.md`: remove the "Answering an `ask_user` question" scratch-file heredoc; the orchestrator reports that a question is open and no longer relays or records answers. The troubleshooter `needs_user_input` path likewise has the top-level agent record the answer.
8. **Skill updates.** Delete `write-scratch-deliverable` and replace it with direct calls to the write script. Update every skill, agent file, and fixture that touches the context file: `workflow-worker` (its `--write-section` becomes writer/topic arguments, matched in the loop's spawn prompts and `dev_team.py` descriptors), `workflow-script`, `research-spec`, `prepare-workspace`, `read-task-brief`, `refactor-task`, `plan-task`, `implement-task`, `fix-pr`, `fix-draft`, `create-pr-from-context`, `resolve-rebase-conflict`, `review-readiness-check`, `reviewing-a-pr`, `monitor-prs`, `workflow-troubleshoot`, `use-context-file`, the `researcher`/`planner`/`script-runner` agents, and `fixtures/playbook-harvesting/RUN.md`. Find them with `git grep -l "write-scratch-deliverable\|write-section\|consumed\|\.pending\|section:"`. Reads (including Invocation and Project Configuration, via `--include-config`) go through the read script.
9. **Agent reuse (investigate, then restore or document).** Git history of `workflow-orchestrate` (`9438d2a` through `5290ded`) shows no earlier agent list or worker re-invocation; the user's recollection could not be confirmed in this repo. Today the orchestrator (`dev-team:orchestrator`: Read/Bash/Agent) spawns a fresh worker per batch item, and only the top-level agent resumes the orchestrator via `SendMessage` (`5290ded`). Determine whether the orchestrator can resume workers (it needs `SendMessage`, and the descriptor needs a stable key such as `Developer`). If feasible, keep a key to agent-ID map and resume the same Developer for successive fix rounds using `--since-last-read`. If not, document why in `_doc_ChatStyleContextFile.md` and `orchestration-loop.md` and rely on the default full-history read.
10. **Docs and version.** Update `_doc_ChatStyleContextFile.md` (scripts, read-marker format, locking, `question` tag, agent-reuse outcome). Bump the `dev-team` version in `plugins/dev-team/.claude-plugin/plugin.json` (the repo has a check-versions step).

## Out of scope

- Frontmatter fields (beyond an optional agent-ID map) and state machine transitions.
- Restructuring workers beyond what step 9 needs.
- Hand-written, partially quoted entries.

## Open questions

- Header placement of the writer identity: left to the implementation, constrained by round-trip and legacy parsing.
- Locking uses `fcntl.flock` (POSIX only); Windows support is not assumed.
- Script location and whether `context_chat.py` moves: chosen to keep a single parser.
- Agent reuse is an investigation; restore vs document is decided during implementation.

## Exit criteria

- [ ] Write script appends when writer identity and topic both match the last entry, otherwise starts a new entry; tests cover both plus same-writer-different-topic and different-writer-same-topic.
- [ ] Concurrency test: several parallel writers lose no entries and never leave a partial file (lock plus atomic replace).
- [ ] Per-reader read markers round-trip, are independent per reader, and are cleared by appending to an entry; tested with two readers.
- [ ] Read script default returns the full discussion with a new-entries divider and marks nothing; `--since-last-read` returns only unread entries and marks them under the lock; frontmatter/config excluded unless requested.
- [ ] Legacy `<!-- consumed -->` files load as read by `step-machine`; existing `test_pipeline_context.py` and `test_dev_team.py` scenarios pass (updated where the format changed).
- [ ] Ask/get-question scripts: `question`-tagged entries starting `Question for the user:`; open until a later `User` entry; tests cover none open, open, answered, and two sequential questions.
- [ ] `merge_pending_deliverables`, `.pending/`, and `write-scratch-deliverable` are removed with no remaining references; descriptors and spawn prompts use writer/topic arguments.
- [ ] `workflow-orchestrate/SKILL.md` and `orchestration-loop.md` have the top-level agent read the question with the get-question script and record the answer as `User`; the orchestrator no longer writes user answers.
- [ ] Every skill and agent in Approach 8 uses the scripts, with the rules in `use-context-file/SKILL.md`.
- [ ] Agent reuse is implemented or documented as infeasible with the reason.
- [ ] `_doc_ChatStyleContextFile.md` updated, plugin version bumped, and `scripts/validate-build.sh` and `scripts/validate-tests.sh` pass.
