# Chat-Style Context File

Summary: Change the dev-team context file body from named `<!-- section:X -->` blocks into a chat-style discussion between team members (User, Researcher, Hacker, Developer, ...), parsed by block-quote structure.

**Source:** the /implement request ("New context file format for dev-team"), plus the code in `plugins/dev-team/skills/workflow-orchestrate/scripts/` and `plugins/dev-team/skills/use-context-file/`.

## Background

Today the context file is YAML frontmatter plus named sentinel sections (`<!-- section:Researcher Brief -->`, `Spec Research`, `Fix 2`, ...). Each step writes into its own fixed slot via `write-scratch-deliverable`, and `dev_team.py` (`merge_pending_deliverables`, `_replace_or_append_section`) merges the scratch file into that slot. `PipelineContext.save()/load()` in `pipeline_context.py` maps each section to a dataclass field. The request wants the body to read as a team discussion: each step reports progress to teammates, and reads the file as the project's history, with the User's words taking priority. Frontmatter stays as structured, script-readable data.

## Approach

1. **Entry format.** Each response is one entry:
   ```
   ## <TeamMemberName> (<DateTime>) - <UniqueID>
   > first line of the response
   > ...
   ```
   Every line of the response, including blank lines (as a bare `>`), is block-quoted. An entry starts at a `## Name (DateTime) - ID` header and ends at the first line that is not block-quoted (or EOF). Parsing is by that header regex plus the block-quote run; anything between entries is ignored. `<TeamMemberName>` is the agent's name (User, Researcher, Hacker, Developer, Planner, Reviewer, ...). `<DateTime>` is the ingestion time, ISO-like and timezone-aware.
2. **Parser/writer module.** Add a small module beside `pipeline_context.py` (for example `context_chat.py`) with `parse_entries(body) -> list[Entry(name, timestamp, id, text)]`, `format_entry(name, timestamp, id, text)`, and helpers `latest(entries, name)` and `latest_matching(entries, name, predicate)`. Unit-test it, including multi-paragraph and code-fenced content (fences inside the quote must not end the entry, and the quote prefix must round-trip losslessly).
3. **Ingestion.** `merge_pending_deliverables` keeps the `.pending/` scratch-file mechanism (agents still write via `write-scratch-deliverable`), but appends a new chat entry instead of replacing a named section. Extend the scratch file naming to carry the member name (for example `<work-item-id>__<MemberName>[__<tag>].md`) and update `write-scratch-deliverable` and `workflow-worker` so `--write-section` becomes the team-member name. Timestamp is set at ingestion. Entries are appended, never replaced, so the history accumulates.
4. **Step machine reads the latest entry.** Replace the per-section fields (`spec_research`, `brief`, `work_summaries`, `review_notes`, `last_failure`, `validate_result`, ...) with lookups of the latest entry from the relevant member. Where one member writes several kinds of output (for example Researcher writing both Spec Research and Readiness Check Research), the lookup also uses a step marker to pick the right entry. Carry that marker in the entry (for example the ID prefix or first quoted line) and document the choice. The trailing JSON status line contract (`parse_json_output`) is unchanged and is parsed from the entry text.
5. **UniqueID.** Resolves the request's open question: the step machine does not need an ID passed to agents. Ingestion generates the ID (short counter or hash) so each entry is addressable and quotable. Matching responses to requests does not depend on it; "latest from this member (for this step)" is the rule.
6. **User entries.** The `Invocation` text becomes the first entry, `User`. User feedback rounds (`Spec Feedback`, `User Input`) become `User` entries. When the User's words conflict with an agent's, the User's entry wins; skills that read the file (`use-context-file`) say so.
7. **Project Configuration and logs.** `Project Configuration` (JSON) is not discussion. It stays at the top of the context file, right after the frontmatter and before the discussion, as a sentinel section the chat parser ignores. Links to script logs (build, test, validation) are reported as chat entries from a `Script Runner` member, written as the script runner reporting the result of its script (including the log path). Frontmatter is unchanged.
8. **Back-compat.** `PipelineContext.load()` still reads legacy `<!-- section:X -->` files (in-flight runs). `save()` writes the new format. Provide a one-way conversion of legacy sections into entries (attributed to the member that owned them).
9. **Skills.** Update `use-context-file` (its reading/writing text and `assets/context_template.md`), `write-scratch-deliverable`, `workflow-worker`, and the skills that name a `--write-section`, so output is phrased as a progress report to teammates. Adjust `init-context-file.py` so the invocation is written as a `User` entry.
10. **Docs.** Update the relevant `_doc_*.md` (see `_doc_Projects.md` for where plugin docs live) to describe the context file format.

## Out of scope

- Changing frontmatter fields or the state machine's transitions.
- Changing how agents are spawned, or the `.pending/` scratch mechanism itself (only its target format).
- Concurrent-writer locking changes beyond what append-only ingestion already gives.

## Open questions

- UniqueID: chosen as ingestion-generated, not passed to agents (Approach 5). The request asked whether "latest response from a given agent" is enough. It is for the step machine, except where one member produces several output kinds, which needs a step marker (Approach 4).
- `Project Configuration` stays at the top of the file as non-discussion data, and script logs become `Script Runner` entries (confirmed in feedback round 1).
- Agent text containing `## ` headings or unquoted lines: the writer quotes every line, so it is safe; hand-written, partially quoted entries are not supported.

## Exit criteria

- [ ] A chat-entry parser/formatter exists with unit tests: round-trips entries with multi-paragraph text, blank lines, code fences, and headings inside the quote; finds entry boundaries by block-quoting; ignores non-entry text.
- [ ] `merge_pending_deliverables` appends entries in the `## Name (DateTime) - ID` format with ingestion-time timestamps and generated IDs, and never overwrites prior entries; tests cover multiple entries from the same member.
- [ ] `dev_team.py` steps read the latest relevant entry per member (and step marker where needed) instead of named sections; existing `test_dev_team.py` and `test_pipeline_context.py` scenarios pass, updated to the new format.
- [ ] `PipelineContext.load()` accepts legacy sentinel-section files and `save()` writes the new format; a test covers legacy-to-new conversion.
- [ ] The `Invocation` and user feedback appear as `User` entries, and skills state that User entries take priority.
- [ ] `Project Configuration` is written at the top of the context file (after frontmatter, before the discussion), and script log links (build/test/validation) are appended as `Script Runner` entries.
- [ ] `use-context-file`, `write-scratch-deliverable`, `workflow-worker`, `context_template.md`, and `init-context-file.py` reflect the new format; the relevant `_doc_*.md` is updated; `scripts/validate-build.sh` and `scripts/validate-tests.sh` pass.
