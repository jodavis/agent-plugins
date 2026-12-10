# Staged changes

The Researcher runs before the working branch exists, so it can't commit anything. Anything it
wants committed (a spec it wrote, the user's documentation edits, a spec that only exists
uncommitted in the user's checkout) is staged here instead. `prepare-workspace` commits it onto
the working branch right after creating it.

## Layout

```
<state-dir>/<work-item-id>.staged/
  manifest.json
  files/<repo-relative path>     # whole files to add or overwrite
  <name>.patch                   # patches to apply, if any
```

`manifest.json` lists the commits to make, in order:

```json
{"commits": [
  {"message": "<work-item-id>: documentation changes to implement", "patch": "docs.patch", "files": ["docs/new-page.md"]},
  {"message": "<work-item-id>: add spec written from <its spec_source>", "files": ["specs/CsvExport_Spec.md"]}
]}
```

- `patch` (optional) is relative to the staged directory. It's applied with `git apply --3way`.
- `files` (optional) are repo-relative paths. Each one's content is at `files/<path>`, and it's
  copied into the repo at that path.
- A commit's `message` must be unique among the commits. `prepare-workspace` skips a commit whose
  message is already in the branch's log, so applying the manifest twice is safe.

## Rules for the Researcher

- Put documentation edits before the spec, so the spec commit lands on top of them.
- When you revise a staged spec, edit `files/<path>` in place. Don't add another commit entry.
- The user may have edited a staged file in place since you wrote it. Keep their changes.
