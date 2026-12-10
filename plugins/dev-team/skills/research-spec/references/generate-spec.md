# Writing a spec

Use this when no finished spec exists and you're writing one from what the user asked for.

## Where it goes

Pick its eventual repo path, the `spec_path` you'll report. Use `documentation.dev-specs.location`
and `name-format`, replacing `<slug>` with a slug of the feature in whichever style (PascalCase or
kebab-case) the existing files there use. If `dev-specs` isn't configured, use
`_spec_<PascalCaseSlug>.md` at the repo root. If that path is already taken by an unrelated spec
on the default branch, add a numeric suffix.

Don't write it into the repo. Write it to `<staged-dir>/files/<spec_path>`, add a commit entry
for it to `manifest.json` (see [`staged-changes.md`](staged-changes.md)), and report that staged
file's absolute path as `review_path`.

## Researching it

Read enough of the repo to write a spec the Planner can plan from without re-deriving intent:

- the architecture docs, via `find-repo-documentation`;
- the source the change touches, via `research-sources`.

Base the spec on the request, and don't invent requirements it doesn't imply. Where the request
leaves a real decision open, choose the conventional option, note it under Open questions, and
keep going.

For a plan, the user has already reviewed it. Keep its decisions, scope, and ordering exactly;
your job is to reshape it into the spec format, not to redesign it.

## Format

Use [`spec-template.md`](spec-template.md).

**Tasks.** A spec written here normally has none: the whole spec is one piece of work, with its
exit criteria at the top level. Add a `## Tasks` section only when the request is clearly too
big for one PR. Then split it the same way `dev-spec-task-breakdown` does (template in
`spec-template.md`). The tasks don't get work item IDs, because none exist. Report the number of
tasks as `task_count`. `ResearchStep` will then recommend that the user create work items with
`/write-dev-spec` before building.

## Revising

When the user replies to your spec with feedback instead of approval:

1. Read the staged spec at `<staged-dir>/files/<spec_path>`. If the user edited it in place, keep
   their edits.
2. Apply the latest feedback round only. Earlier rounds are already in the file.
3. Report it again with `status: generated` and the same `spec_path`, `spec_source`, and
   `review_path`, and an updated `summary` that says what changed.
