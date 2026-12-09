# Specs the work item or request points to

Use this when the spec lives somewhere other than the repo's spec folder.

## Finding the pointer

In order:

1. A `**Document Location:** <kind> <path-or-url>` line in the work item's description, where
   `<kind>` is `filesystem` or `confluence`. This marker comes from
   `docs/_design_location-flexibility.md`.
2. Documents linked from the description, the remote links (Jira's
   `getJiraIssueRemoteIssueLinks`), the comments, or the request itself. Use a link when it's the
   only document link there, or the only one whose title or link text marks it as the spec,
   design, or plan. If several are equally plausible, report `status: needs_input` and ask which
   one to use.

## Reading it

- **A file path:** if it exists, report `status: located`, `spec_source: filesystem`, with
  `spec_path` = its absolute path. It's read in place, not copied.
- **An online document** (Confluence, or any other source with a connected tool): read it with
  whatever connected tool reads that source. For Confluence, find the tools the way
  `work-with-Jira-tasks`' "Finding the right tool" finds Jira's, and use its one-time
  reauth-and-retry on an auth failure. Get the `cloudId` from `getAccessibleAtlassianResources`
  (matching the page URL's site), and the page ID from the URL (`/pages/<id>/`). Then call
  `getConfluencePage` with `contentFormat: "markdown"`.

  Write a local copy to `<state-dir>/<work-item-id>.spec.md`, overwriting any earlier one. Start it
  with this line:

  `<!-- Copied from <url> (<source> <id>, version <n or "unknown">) on <ISO timestamp>. Edit the original, not this file. -->`

  Record the version whenever the response includes one. A later write-back guard (AIP-25)
  depends on it. Report `status: located`, `spec_source: <source>` (e.g. `confluence`), with
  `spec_path` = the copy's absolute path. The copy lives outside the repo and is never committed.

If no connected tool can read the source, report `status: needs_input`. Name the source and the
tool that's missing, so the user can connect it or paste the content.

## Is it really a spec for this work?

A linked document can be broader than this work item, e.g. the Proposal or Detailed Design for a
whole epic. If it doesn't describe this work item's own changes and exit criteria, don't report
it as the spec. Use it as source material instead: write the spec from it (see
[`generate-spec.md`](generate-spec.md)), with a `spec_source` that names the document, e.g.
`confluence-proposal`. That way the user approves the spec before planning starts.
