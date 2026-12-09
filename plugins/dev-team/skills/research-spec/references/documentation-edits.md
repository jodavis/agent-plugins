# Carrying documentation edits over

Use this when the user wants the code changed to match documentation they've edited. The edits
are in `<source_checkout>`, a different checkout from your worktree, so they have to be staged
for the working branch, where they ship in the same PR as the code.

## Finding the edits

Work out which form the request describes, limited to documentation files: the
`documentation.architecture`, `.specs` and `.dev-specs` locations, plus `_doc_*.md`,
`_spec_*.md`, and other Markdown files the user names. If the request doesn't say which form,
use uncommitted edits.

| Form | Patch |
|---|---|
| Uncommitted edits | `git -C <source_checkout> diff HEAD -- <doc paths>`. Stage new untracked files from `git -C <source_checkout> ls-files --others --exclude-standard -- <doc paths>` as whole files instead. |
| Committed on the user's branch | `git -C <source_checkout> diff $(git -C <source_checkout> merge-base HEAD origin/<default-branch>) HEAD -- <doc paths>` |
| A named commit | `git -C <source_checkout> show --format= <sha> -- <doc paths>` |
| A named PR | `gh pr diff <number>`, keeping only documentation files |
| Named files | Whichever of the above shows changes to those files, checked in that order |

## Staging them

Write the patch to `<staged-dir>/docs.patch` and any new files under `<staged-dir>/files/`. Then
add a manifest entry with the message `<work-item-id>: documentation changes to implement`, ahead
of the spec's entry (see [`staged-changes.md`](staged-changes.md)).

Check that the patch applies to the default branch: `git apply --check --3way <patch>` in your
worktree, which doesn't change anything. If it doesn't apply, report `status: needs_input`. Quote
git's error and ask the user how to proceed, e.g. by rebasing their edits. A partial apply isn't
acceptable.

Never modify `<source_checkout>`: no stash, no reset, no `git add -N`. Say in your summary that
the edits will be committed on the working branch, so the user can discard their local copy once
the PR lands.

## The spec

Write the spec from the request plus the diff (see [`generate-spec.md`](generate-spec.md)), with
`spec_source: documentation`. The spec describes the code and test changes that make the code
match the edited documentation. The documentation itself is already done.
