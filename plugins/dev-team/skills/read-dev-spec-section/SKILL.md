---
name: read-dev-spec-section
user-invocable: false
description: Only use when instructed.
---

## Steps

### 1 — Resolve the context file and confirm the working branch

Use the `use-context-file` skill with the `work-item-id` to locate and read the context file,
including its "Confirming the working branch" step — this skill is about to read/write repository
files in the next steps. Extract `spec_path` from the frontmatter.

### 2 — Locate the spec file

`spec_path` is set by the `/implement` pipeline's `researching` state (the Researcher's
`research-spec` skill), which runs before anything that reads a spec section. Don't search for
the spec yourself. It's either a repo-relative path, or an absolute path for a spec that lives
outside the repo (e.g. a local mirror of a Confluence page). Read it as given.

If `spec_path` is empty or the file doesn't exist, stop and report:

> No spec is recorded for `<work-item-id>` (`spec_path` is empty or missing). The `researching`
> step must resolve the spec before this step runs.

### 3 — Extract the spec section

Read the spec file. Locate the section that references the `work-item-id` — typically a heading or checkbox item that includes the key. Extract all content from that heading until the next heading at the same level or end of file.

If no section references the `work-item-id`, check whether the spec covers this work as a whole.
That's the case when it was written for this one run (the Researcher's specs have no work item
IDs) or describes a single piece of work, and none of its task headings carry another work item
key. If so, the whole spec is the task context: use all of it, including its top-level
`## Exit criteria`, or every task's criteria if it has a `## Tasks` section.

Otherwise, stop and report:

> Task key `<work-item-id>` was not found in `<spec-file>`. Verify the key and spec path are correct.

Return the extracted section as the **task context**.
