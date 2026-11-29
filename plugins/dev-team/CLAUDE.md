# dev-team plugin

## Generated SKILL.md files

Every `plugins/dev-team/skills/*/SKILL.md` is generated from the sibling `SKILL.jinja`
template — **never edit a `SKILL.md` directly.** Edit the `.jinja` file instead, then run:

```bash
python3 scripts/generate_skill_docs.py
```

A direct edit to `SKILL.md` will be silently overwritten the next time the docs are
regenerated, and CI (`skill-docs-check.yml`) fails the PR if the committed `SKILL.md` files
don't match what their templates produce.

## Shared wording

When the same phrase or paragraph needs to appear in more than one skill, put it in
`plugins/dev-team/skills/_common.jinja` as a macro and call it from each `SKILL.jinja`
that needs it, rather than copy-pasting the text into each template. This keeps wording
changes to one place instead of needing to find and update every duplicate.
