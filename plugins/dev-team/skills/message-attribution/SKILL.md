---
name: message-attribution
description: >
  Use this skill whenever you are about to post, send, or finalize a message a human will read
  outside this conversation: a git commit message, a PR title/description, a PR or code review
  comment, a reply to a review thread, a Jira or GitHub work-item comment or description, a
  Slack message, an email, or any other human-facing text produced on someone's behalf. Formats
  a "Written by <model>" attribution line for that message. Triggers on: "post this comment", 
  "leave a review comment", "reply to this thread", "open a PR", "write the commit message", 
  "update the PR description", "add a comment to the issue/ticket", "send a Slack message", 
  "draft an email", or any step about to call a tool that publishes text somewhere a human will see it.
---

# Message Attribution for all content

You already have the draft text of the message in front of you — the one you're about to post.
Follow these steps on that draft, in place, before you actually post it:

1. Decide whether an attribution line applies at all (a project can turn it off).
2. Build the line: `Written by <model>`, extended with `as <agent>` and/or
   `and reviewed by <user> before posting` as applicable.
3. Outside an autonomous run, show the complete draft — not just the line — to the human you're
   working with and get their confirmation or edits before anything is posted.
4. Append the line to the draft. That edited draft is what you post — don't post anything
   earlier than this, and don't post the line a second time.

## Step 1 — Read configuration

Invoke `get-project-configuration` and read `attribution`. If that lookup fails outright (no
repo root, or no dev-team config present at all), proceed with the shipped defaults below rather
than failing — this skill must still work in a plain repo with no dev-team setup.

- **`attribution.enabled`** — defaults to `true`. If explicitly `false`, skip everything below:
  return the input text unchanged, byte-for-byte, with nothing appended.
- **`attribution.user`** — defaults to `null`. See Step 4.

## Step 2 — Determine `<model>`

This skill isn't Claude-specific — use whichever model is actually running this session,
whatever that is. Identify yourself by your own full display name, the same way you'd introduce
yourself to a user who asked "which model are you": e.g. `Claude Sonnet 5`, `Claude Opus 4.8`,
`GPT-5.1`, `Gemini 3 Pro`, `Copilot`, or whatever is accurate for this session. Never the raw
API/model id (`claude-sonnet-5`, `gpt-5.1`) and never just the vendor/family name alone when a
more specific version is known (e.g. not bare "Claude" or "Gemini" if you know which one you
are).

## Step 3 — Determine `<agent>`, and whether this run is autonomous

Check your own system prompt / persona — not what the caller claims about itself.

- If you self-identify as one of this plugin's five content-producing agents — **Developer**,
  **Hacker**, **Planner**, **Researcher**, or **Reviewer** (each opens with "You are the
  \<Role\> for the ... development team") — `<agent>` is that role, lowercased (`developer`,
  `hacker`, `planner`, `researcher`, `reviewer`). Any other agent persona (orchestrator,
  hook-runner, script-runner, troubleshooter, sub-reviewer) or a plain top-level session has no
  `<agent>`.
- Separately, decide whether this run is **autonomous**: is a human actually present and able to
  react before this gets posted, or is this a scripted/pipeline step with nobody watching in real
  time? Being one of the five agents above is a strong signal of autonomous — they're always
  dispatched by the pipeline — as is being spawned by, or running as, the orchestrator or any
  other pipeline-driven context. A plain top-level interactive session, with a human actively
  present in this conversation, is the clear non-autonomous case. Use judgment for anything in
  between — the question is a live human's presence, not just which name is running.

## Step 4 — If NOT autonomous: confirm with the human first

Show the human the **exact, complete text** you're about to post (the whole draft you were
given, not just the attribution line) and ask them to confirm it as-is or give edits. Proceed
only once they've responded. If they edit it, use their edited version as the base for the rest
of this skill.

If posting a batch of closely related items at once (e.g. several inline PR review comments plus
a summary), show the whole batch together and confirm once — don't interrupt once per item.

Once confirmed, resolve `<user>`:

1. If `attribution.user` is set (Step 1), use it verbatim — skip the rest of this step.
2. Otherwise, run `git config user.name` and look at the result. Recognize whether it names an AI
   coding agent/assistant rather than a human — your own name in any form, another assistant you
   recognize (Copilot, Cursor, Codex, Gemini, Grok, ChatGPT, etc.), or a string that otherwise
   reads as a bot/tool identity. Use your own judgment; don't restrict yourself to this exact
   list.
3. If the git user name reads as a real human, use it as `<user>`.
4. Otherwise (or if git has no user configured), ask the human directly what name to use. Once
   they answer, offer to save it to `attribution.user` (via `update-project-configuration`) so
   they aren't asked again in this project; proceed with their answer either way.

## Step 5 — If autonomous: skip Step 4 entirely

No confirmation, no `<user>`, no "reviewed by" clause.

## Step 6 — Compose and append the line

```text
Written by <model>[ as <agent>][ and reviewed by <user> before posting]
```

Only include the bracketed clauses that actually resolved to something in Steps 3–5.

Append it to the (possibly human-edited) draft as its own trailing line, separated from the rest
by one blank line. For a single-line message (e.g. a short Jira comment), still place it on its
own line rather than inline.

This line is additional to, not a replacement for, any attribution mechanism the channel already
adds on its own (e.g. a `Co-Authored-By:` trailer the surrounding tool harness adds to git
commits) — never remove or replace an existing trailer to make room for it.

## Step 7 — Post it

The draft now has the attribution line appended (unless Step 1 turned attribution off) — that's
the final text. Carry on with whatever you were doing and use it as the actual body/content of
the tool call that posts the message.
