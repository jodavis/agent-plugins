"""Shared library behind the context-file scripts (context_write.py, context_read.py,
context_ask.py, context_get_question.py). Builds on context_chat.py (the one parser/formatter)
and takes the same lock and atomic replace as PipelineContext.save()."""

import sys
from pathlib import Path

# Deliberate cross-skill dependency: context_chat.py is the one parser/formatter for the context
# file, shared with the step machine (pipeline_context.py, dev_team.py), and lives beside them in
# workflow-orchestrate/scripts. These scripts import it from there rather than keeping a second
# copy. If either skill folder moves, update this path (and init-context-file.py's).
CHAT_SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "workflow-orchestrate" / "scripts"
if str(CHAT_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(CHAT_SCRIPTS_DIR))

from context_chat import (  # noqa: E402
    Entry, MEMBERS, TAGS, atomic_write, check_identity, file_lock, format_entry_obj, new_id,
    now_timestamp, open_question, parse_entries, render_file, split_head, writer_member,
)

QUESTION_PREFIX = "Question for the user:"
NEW_ENTRIES_DIVIDER = "--- new entries below ---"
NO_NEW_ENTRIES = "--- no new entries ---"
CONFIG_SENTINEL = "<!-- section:Project Configuration -->"


class ContextFileError(Exception):
    pass


def _load(path):
    path = Path(path)
    if not path.exists():
        raise ContextFileError(f"context file {path} does not exist")
    head, body = split_head(path.read_text(encoding="utf-8"))
    return head, parse_entries(body)


def _identity(identity: str, role: str) -> str:
    try:
        return check_identity(identity, role)
    except ValueError as e:
        raise ContextFileError(str(e)) from None


def write_entry(path, writer: str, topic: str, message: str, new_entry: bool = False) -> Entry:
    """Append `message` to the last entry when it has the same writer identity and topic (and
    `new_entry` is false), else start a new entry. Appending clears the entry's read markers,
    including the step machine's, so every reader sees the added text as new. Under the file
    lock; replaces the file atomically."""
    member = writer_member(_identity(writer, "writer"))
    if member not in MEMBERS:
        raise ContextFileError(f"unknown writer type {member!r} (from {writer!r}); known: {sorted(MEMBERS)}")
    if topic not in TAGS:
        raise ContextFileError(f"unknown topic {topic!r}; known: {sorted(TAGS)}")
    message = message.strip("\n")
    if not message.strip():
        raise ContextFileError("empty message")
    with file_lock(path):
        head, entries = _load(path)
        last = entries[-1] if entries else None
        if (not new_entry and last is not None and last.tag == topic
                and (last.writer or last.name) == writer):
            last.text = f"{last.text.rstrip()}\n\n{message}"
            last.read_by = set()
            result = last
        else:
            result = Entry(member, now_timestamp(), new_id(topic), message, writer=writer)
            entries.append(result)
        atomic_write(path, render_file(head, entries))
    return result


def ask_question(path, writer: str, question: str) -> Entry:
    # Each question is its own entry, so two questions in a row never merge under one ID.
    return write_entry(path, writer, "question", f"{QUESTION_PREFIX} {question.strip()}",
                       new_entry=True)


def get_open_question(path) -> Entry | None:
    _, entries = _load(path)
    return open_question(entries)


def question_text(entry: Entry) -> str:
    text = entry.text.strip()
    return text[len(QUESTION_PREFIX):].strip() if text.startswith(QUESTION_PREFIX) else text


def _frontmatter_and_config(head: str) -> tuple[str, str]:
    lines = head.split("\n")
    fm_end = 0
    if lines and lines[0] == "---":
        for i in range(1, len(lines)):
            if lines[i] == "---":
                fm_end = i + 1
                break
    frontmatter = "\n".join(lines[:fm_end])
    config = ""
    for i, line in enumerate(lines):
        if line == CONFIG_SENTINEL:
            config = "\n".join(lines[i:]).strip("\n")
            break
    return frontmatter, config


def _unmarked(e: Entry) -> Entry:
    return Entry(e.name, e.timestamp, e.id, e.text, writer=e.writer)


def read_discussion(path, reader: str, since_last_read: bool = False, include_frontmatter: bool = False,
                    include_config: bool = False, tag: str | None = None) -> str:
    """Render the discussion for `reader`.

    Default mode: every entry, with a divider line before the first entry the reader has not
    read yet; marks nothing. `since_last_read`: only unread entries, which are then marked read
    for this reader (under the lock). `tag` limits the output to entries with that tag; entries
    outside the filter are neither shown nor marked."""
    _identity(reader, "reader")
    if tag is not None and tag not in TAGS:
        raise ContextFileError(f"unknown tag {tag!r}; known: {sorted(TAGS)}")
    if since_last_read:
        with file_lock(path):
            head, entries = _load(path)
            shown = [e for e in entries if reader not in e.read_by and (tag is None or e.tag == tag)]
            for e in shown:
                e.read_by.add(reader)
            if shown:
                atomic_write(path, render_file(head, entries))
        body = [format_entry_obj(_unmarked(e)) for e in shown]
    else:
        head, entries = _load(path)
        shown = [e for e in entries if tag is None or e.tag == tag]
        body = []
        divided = False
        for e in shown:
            if not divided and reader not in e.read_by:
                body.append(NEW_ENTRIES_DIVIDER + "\n")
                divided = True
            body.append(format_entry_obj(_unmarked(e)))
        if not divided:
            body.append(NO_NEW_ENTRIES + "\n")
    frontmatter, config = _frontmatter_and_config(head)
    parts = []
    if include_frontmatter and frontmatter:
        parts.append(frontmatter + "\n")
    if include_config and config:
        parts.append(config + "\n")
    return "\n".join(parts + body)
