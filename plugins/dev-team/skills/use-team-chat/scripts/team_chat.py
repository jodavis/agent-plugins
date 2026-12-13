"""Shared library behind the team chat scripts (chat_write.py, chat_read.py, chat_ask.py,
chat_question.py, chat_property.py). Builds on context_chat.py (the one parser/formatter) and
takes the same lock and atomic replace as PipelineContext.save()."""

import re
from pathlib import Path

from context_chat import (
    Entry, MEMBERS, TAGS, atomic_write, check_identity, file_lock, format_entry_obj, new_id,
    now_timestamp, open_question, parse_entries, render_file, split_head, writer_member,
    format_worker, latest_worker, parse_worker, read_workers, try_parse_worker, write_workers,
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
        # The writer's own marker follows its write only if it had read everything before it.
        had_read_all = all(writer in e.read_by for e in entries)
        last = entries[-1] if entries else None
        if (not new_entry and last is not None and last.tag == topic
                and (last.writer or last.name) == writer):
            last.text = f"{last.text.rstrip()}\n\n{message}"
            last.read_by = set()
            result = last
        else:
            result = Entry(member, now_timestamp(), new_id(topic), message, writer=writer)
            entries.append(result)
        if had_read_all:
            result.read_by.add(writer)
        atomic_write(path, render_file(head, entries))
    return result


def _update_workers(path, change):
    """Apply `change(workers: list[dict]) -> result` to the frontmatter registry under the lock.
    Malformed registry lines are dropped on every update, so one bad line never blocks the
    scripts (reads already skip them)."""
    with file_lock(path):
        head, entries = _load(path)
        workers = [p for p in map(try_parse_worker, read_workers(head)) if p is not None]
        result = _worker_error(change, workers)
        lines = [format_worker(**w) for w in workers]
        atomic_write(path, render_file(write_workers(head, lines), entries))
    return result


def _worker_error(fn, *args):
    try:
        return fn(*args)
    except ValueError as e:
        raise ContextFileError(str(e)) from None


def register_worker(path, identity: str, agent_id: str, reuse_key: str, step: str) -> str:
    """Add a worker (resume count 0). It replaces any entry with the same identity and any
    earlier entry with the same reuse key: one live worker per reuse key."""
    line = _worker_error(format_worker, identity, agent_id, reuse_key, step)
    new = parse_worker(line)

    def change(workers):
        workers[:] = [w for w in workers
                      if w["identity"] != identity and w["reuse_key"] != reuse_key]
        workers.append(new)
        return line
    return _update_workers(path, change)


def lookup_worker(path, reuse_key: str) -> dict | None:
    """The most recently registered worker for `reuse_key`, or None."""
    head, _ = _load(path)
    return latest_worker(read_workers(head), reuse_key)


def remove_worker(path, identity: str) -> bool:
    _worker_error(check_identity, identity, "identity")

    def change(workers):
        kept = [w for w in workers if w["identity"] != identity]
        removed = len(kept) != len(workers)
        workers[:] = kept
        return removed
    return _update_workers(path, change)


def replace_worker(path, old_identity: str, identity: str, agent_id: str, reuse_key: str,
                   step: str) -> str:
    """Remove `old_identity`'s entry and register the new worker, in one locked update. Like
    register, it also drops other entries with the same reuse key."""
    _worker_error(check_identity, old_identity, "identity")
    line = _worker_error(format_worker, identity, agent_id, reuse_key, step)
    new = parse_worker(line)

    def change(workers):
        workers[:] = [w for w in workers
                      if w["identity"] not in (old_identity, identity)
                      and w["reuse_key"] != reuse_key]
        workers.append(new)
        return line
    return _update_workers(path, change)


def bump_worker(path, identity: str) -> int:
    """Count one resume of `identity` by hand; returns the new count. The step machine counts
    resumes itself, so the pipeline does not need this."""
    _worker_error(check_identity, identity, "identity")

    def change(workers):
        for w in workers:
            if w["identity"] == identity:
                w["resumes"] += 1
                return w["resumes"]
        raise ContextFileError(f"no registered worker {identity!r}")
    return _update_workers(path, change)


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


def read_new(path, reader: str, tag: str | None = None) -> str:
    """The entries `reader` has not read yet (only those with `tag`, if given), which are then
    marked read for `reader`."""
    _identity(reader, "reader")
    _check_tag(tag)
    with file_lock(path):
        head, entries = _load(path)
        shown = [e for e in entries if reader not in e.read_by and (tag is None or e.tag == tag)]
        for e in shown:
            e.read_by.add(reader)
        if shown:
            atomic_write(path, render_file(head, entries))
    if not shown:
        return NO_NEW_ENTRIES + "\n"
    return "\n".join(format_entry_obj(_unmarked(e)) for e in shown)


def read_all(path, reader: str, tag: str | None = None) -> str:
    """Everything, to orient a reader: the frontmatter, the Project Configuration and the whole
    discussion, with a divider before the first entry `reader` had not read. With `tag`, only
    the entries with that tag. Every entry shown is then marked read for `reader`."""
    _identity(reader, "reader")
    _check_tag(tag)
    with file_lock(path):
        head, entries = _load(path)
        shown = [e for e in entries if tag is None or e.tag == tag]
        body = []
        divided = False
        for e in shown:
            if not divided and reader not in e.read_by:
                body.append(NEW_ENTRIES_DIVIDER + "\n")
                divided = True
            body.append(format_entry_obj(_unmarked(e)))
        unread = [e for e in shown if reader not in e.read_by]
        for e in unread:
            e.read_by.add(reader)
        if unread:
            atomic_write(path, render_file(head, entries))
    if tag is not None:
        return "\n".join(body) if body else NO_NEW_ENTRIES + "\n"
    frontmatter, config = _frontmatter_and_config(head)
    parts = [p + "\n" for p in (frontmatter, config) if p]
    return "\n".join(parts + body)


def _check_tag(tag):
    if tag is not None and tag not in TAGS:
        raise ContextFileError(f"unknown topic {tag!r}; known: {sorted(TAGS)}")


PROJECT_CONFIGURATION = "project-configuration"
_PROPERTY_RE = re.compile(r"[a-z][a-z0-9_]*")


def _frontmatter_bounds(lines: list[str]) -> tuple[int, int]:
    if not lines or lines[0] != "---":
        raise ContextFileError("the context file has no frontmatter")
    for i in range(1, len(lines)):
        if lines[i] == "---":
            return 1, i
    raise ContextFileError("the context file's frontmatter is not closed")


def get_property(path, name: str) -> str | None:
    """A frontmatter property's value (list items one per line), the Project Configuration for
    `project-configuration`, or None if it is not set."""
    head, _ = _load(path)
    if name == PROJECT_CONFIGURATION:
        config = _frontmatter_and_config(head)[1]
        return config.split("\n", 1)[1].strip() if config else None
    if not _PROPERTY_RE.fullmatch(name):
        raise ContextFileError(f"invalid property name {name!r}")
    lines = head.split("\n")
    start, end = _frontmatter_bounds(lines)
    for i in range(start, end):
        key, sep, value = lines[i].partition(":")
        if sep and key == name:
            value = value.strip()
            if value:
                return value
            items = []
            for line in lines[i + 1:end]:
                if not line.startswith("- "):
                    break
                items.append(line[2:])
            return "\n".join(items)
    return None


def set_property(path, name: str, value: str) -> None:
    """Set a single-line frontmatter property, adding it if it is not there yet."""
    if not _PROPERTY_RE.fullmatch(name):
        raise ContextFileError(f"invalid property name {name!r}")
    if "\n" in value or "\r" in value:
        raise ContextFileError("a property value must be a single line")
    with file_lock(path):
        head, entries = _load(path)
        lines = head.split("\n")
        start, end = _frontmatter_bounds(lines)
        new_line = f"{name}: {value}".rstrip()
        for i in range(start, end):
            key, sep, _ = lines[i].partition(":")
            if sep and key == name:
                j = i + 1
                while j < end and lines[j].startswith("- "):
                    j += 1
                lines[i:j] = [new_line]
                break
        else:
            lines.insert(end, new_line)
        atomic_write(path, render_file("\n".join(lines), entries))
