# Chat-Style Context File

Summary: The dev-team context file is frontmatter, a Project Configuration section, and then a chat-style discussion of block-quoted entries from team members, which the step machine reads by member and step marker tag.

## Layout

1. YAML frontmatter: structured, script-readable pipeline state (unchanged).
2. `<!-- section:Project Configuration -->`: the merged project configuration JSON. It is not discussion; the chat parser ignores it.
3. The discussion: one entry per response, in the order they were ingested.

```
## <TeamMemberName> (<DateTime>) - <tag>-<id>
> Every line of the response is block-quoted,
>
> blank lines included (a bare `>`).
<!-- consumed -->
```

- `<TeamMemberName>`: `User`, `Researcher`, `Planner`, `Hacker`, `Developer`, `Reviewer`, `Script Runner` (and `Orchestrator` for failure notes the step machine itself records).
- `<DateTime>`: ISO 8601 with a timezone, set when the response was ingested.
- `<id>`: generated at ingestion as `<tag>-<6 hex>`. Agents are never passed an ID.
- An entry starts at its header and ends at the first line that is not block-quoted. Text outside entries is ignored.
- The optional `<!-- consumed -->` line directly after an entry means the step machine has acted on it. It stays as history.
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
| `pr-url` | Hacker | The created PR |

## Writing and reading

- Agents still write one scratch file, `.pending/<work-item-id>__<Member>[__<tag>].md` (spaces in the member name become `_`), through `write-scratch-deliverable`. `--write-section` is that `<Member>[__<tag>]` value.
- `merge_pending_deliverables()` in `dev_team.py` appends each scratch file as an entry. Nothing is ever overwritten.
- `PipelineContext` (`pipeline_context.py`) exposes the same per-step fields as before (`brief`, `review_notes`, ...) as a view over the entries. Setting a field adds an entry; clearing it marks the active entry consumed. The parser/formatter is `context_chat.py`.
- A script's log paths (`build_log`, `test_log`) are also reported as a `Script Runner` entry when they change.
- A context file with legacy `<!-- section:X -->` blocks still loads; the next `save()` rewrites it as entries.
