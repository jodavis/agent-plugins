"""Chat-style context file entries.

The body of a dev-team context file is a discussion between team members. Each response is
one entry:

    ## <MemberName> (<ISO DateTime>) - <UniqueID>
    > first line of the response
    >
    > more of the response

Every line of the response is block-quoted (blank lines become a bare `>`). An entry begins at
a header line and ends at the first line that is not block-quoted. A line
`<!-- read: <reader>, <reader> -->` directly after the quote lists the readers that have read the
entry (the step machine is the reader `step-machine`). The legacy `<!-- consumed -->` line loads
as "read by step-machine". The header may end with ` [<writer identity>]`, the unique identity
(`Developer-3f9a1c`) of the agent that wrote it. Anything else between entries is ignored.

Step marker: one member can write several kinds of output (the Researcher writes spec research
and readiness-check research), so the UniqueID is `<tag>-<hash>`. The tag (see TAGS)
says which kind of output the entry is; step-machine lookups use the tag, not the member.
"""

import contextlib
import datetime
import fcntl
import os
import re
import stat
import tempfile
import time
import uuid

HEADER_RE = re.compile(
    r"^## (?P<name>[^()]+?) \((?P<ts>[^)]+)\) - (?P<id>\S+)(?: \[(?P<writer>[^\]]+)\])?$"
)
CONSUMED_MARKER = "<!-- consumed -->"
READ_MARKER_RE = re.compile(r"^<!-- read: (?P<readers>.*) -->$")
STEP_MACHINE = "step-machine"
LOCK_TIMEOUT_SECONDS = 30.0

# The one tag registry: tag -> (member that normally writes it, legacy `<!-- section:X -->`
# name it replaced). "Fix N" legacy sections are handled in legacy_tag.
TAGS = {
    "invocation": ("User", "Invocation"),
    "spec-feedback": ("User", "Spec Feedback"),
    "user-input": ("User", "User Input"),
    "spec-research": ("Researcher", "Spec Research"),
    "readiness-research": ("Researcher", "Readiness Check Research"),
    "workspace-setup": ("Planner", "Workspace Setup"),
    "brief": ("Planner", "Researcher Brief"),
    "work": ("Hacker", "Implementation Summary"),
    "refactor-summary": ("Developer", "Refactor Summary"),
    "review-notes": ("Reviewer", "Review Notes"),
    "readiness-review": ("Reviewer", "Readiness Check Review"),
    "last-failure": ("Orchestrator", "Last Failure"),
    "validate-result": ("Script Runner", "Validate Result"),
    "readiness-build": ("Script Runner", "Readiness Check Build Result"),
    "pr-url": ("Developer", "PR URL"),
    "logs": ("Script Runner", "Logs"),
    "question": ("Orchestrator", "Question"),
}
TAG_MEMBERS = {tag: member for tag, (member, _) in TAGS.items()}
MEMBERS = frozenset(TAG_MEMBERS.values())
LEGACY_SECTION_TAGS = {legacy: tag for tag, (_, legacy) in TAGS.items()}


def legacy_tag(section_name: str) -> str | None:
    if section_name in LEGACY_SECTION_TAGS:
        return LEGACY_SECTION_TAGS[section_name]
    if re.fullmatch(r"Fix \d+", section_name):
        return "work"
    return None


class Entry:
    def __init__(self, name, timestamp, id, text, consumed=False, writer="", read_by=()):
        self.name = name
        self.timestamp = timestamp
        self.id = id
        self.text = text
        self.writer = writer
        self.read_by = set(read_by)
        if consumed:
            self.read_by.add(STEP_MACHINE)

    def __repr__(self):
        return f"Entry({self.name!r}, {self.timestamp!r}, {self.id!r}, {self.text!r}, writer={self.writer!r}, read_by={sorted(self.read_by)!r})"

    def __eq__(self, other):
        return isinstance(other, Entry) and vars(self) == vars(other)

    @property
    def consumed(self) -> bool:
        return STEP_MACHINE in self.read_by

    @consumed.setter
    def consumed(self, value: bool) -> None:
        if value:
            self.read_by.add(STEP_MACHINE)
        else:
            self.read_by.discard(STEP_MACHINE)

    @property
    def tag(self) -> str:
        prefix = self.id.rsplit("-", 1)[0] if "-" in self.id else ""
        return prefix if prefix in TAGS else ""


def now_timestamp() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def new_id(tag: str = "") -> str:
    short = uuid.uuid4().hex[:6]
    return f"{tag}-{short}" if tag else short


def format_entry(name: str, timestamp: str, entry_id: str, text: str, consumed: bool = False,
                 writer: str = "", read_by=()) -> str:
    readers = set(read_by)
    if writer:
        check_identity(writer, "writer")
    for reader in readers:
        check_identity(reader, "reader")
    if consumed:
        readers.add(STEP_MACHINE)
    header = f"## {name} ({timestamp}) - {entry_id}"
    if writer and writer != name:
        header += f" [{writer}]"
    lines = [header]
    for line in text.strip("\n").split("\n"):
        lines.append(f"> {line}" if line != "" else ">")
    if readers:
        lines.append(f"<!-- read: {', '.join(sorted(readers))} -->")
    return "\n".join(lines) + "\n"


def format_entry_obj(entry: Entry) -> str:
    return format_entry(entry.name, entry.timestamp, entry.id, entry.text,
                        writer=entry.writer, read_by=entry.read_by)


def parse_entries(body: str) -> list[Entry]:
    entries: list[Entry] = []
    lines = body.split("\n")
    i = 0
    while i < len(lines):
        m = HEADER_RE.match(lines[i])
        if not m:
            i += 1
            continue
        i += 1
        text_lines = []
        while i < len(lines) and lines[i].startswith(">"):
            line = lines[i]
            text_lines.append(line[2:] if line.startswith("> ") else line[1:])
            i += 1
        read_by: set = set()
        if i < len(lines):
            marker = lines[i].strip()
            rm = READ_MARKER_RE.match(marker)
            if marker == CONSUMED_MARKER:
                read_by = {STEP_MACHINE}
                i += 1
            elif rm:
                read_by = {r.strip() for r in rm["readers"].split(",") if r.strip()}
                i += 1
        entries.append(Entry(m["name"], m["ts"], m["id"], "\n".join(text_lines),
                             writer=m["writer"] or "", read_by=read_by))
    return entries


def split_head(text: str) -> tuple[str, str]:
    """Split a context file into (head, body): the head is everything before the first entry
    header (frontmatter, title, Project Configuration); the body starts at that header."""
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if HEADER_RE.match(line):
            return "\n".join(lines[:i]) + ("\n" if i else ""), "\n".join(lines[i:])
    return text, ""


def render_file(head: str, entries: list[Entry]) -> str:
    head = head.rstrip("\n")
    parts = [head + "\n"] if head else []
    parts += [format_entry_obj(e) for e in entries]
    return "\n".join(parts)


@contextlib.contextmanager
def file_lock(path, timeout: float = LOCK_TIMEOUT_SECONDS):
    """Exclusive lock on a sibling `<file>.lock`; fails with TimeoutError after `timeout`."""
    lock_path = f"{path}.lock"
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"could not lock {path} within {timeout:.0f}s")
                time.sleep(0.02)
        yield
    finally:
        os.close(fd)


def atomic_write(path, text: str) -> None:
    """Write via a temp file in the same directory, then os.replace."""
    directory = os.path.dirname(os.fspath(path)) or "."
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".ctx-", suffix=".tmp")
    try:
        # mkstemp creates the temp file 0600; keep the replaced file's mode, or use the
        # umask default for a new file.
        try:
            mode = stat.S_IMODE(os.stat(path).st_mode)
        except FileNotFoundError:
            umask = os.umask(0)
            os.umask(umask)
            mode = 0o666 & ~umask
        os.chmod(tmp, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


# Writer and reader identities: letters, digits, `_`, `-`, `.`, starting with a letter or digit.
# No spaces, commas, brackets or newlines, which would corrupt an entry header or read marker.
IDENTITY_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
WRITER_RE = re.compile(r"(?P<type>.+?)(?:-[0-9a-f]{4,})?")


def check_identity(identity: str, role: str = "identity") -> str:
    """Raise ValueError unless `identity` is a valid writer/reader identity; return it."""
    if not isinstance(identity, str) or not IDENTITY_RE.fullmatch(identity):
        raise ValueError(f"invalid {role} {identity!r}: use letters, digits, '_', '-' or '.'")
    return identity


def writer_member(writer: str) -> str:
    """Member name for a writer identity: `Script_Runner-3f9a1c` -> `Script Runner`."""
    check_identity(writer, "writer")
    return WRITER_RE.fullmatch(writer)["type"].replace("_", " ")


def open_question(entries: list[Entry]) -> Entry | None:
    """The latest `question`-tagged entry, if no `User` entry comes after it."""
    for entry in reversed(entries):
        if entry.name == "User":
            return None
        if entry.tag == "question":
            return entry
    return None


def latest(entries: list[Entry], name: str) -> Entry | None:
    return latest_matching(entries, name, lambda e: True)


def latest_matching(entries: list[Entry], name: str, predicate) -> Entry | None:
    for entry in reversed(entries):
        if entry.name == name and predicate(entry):
            return entry
    return None


# --- Worker registry (frontmatter `workers:` list) -----------------------------------------
# One flat string per live worker: `<identity>|<agent-id>|<reuse-key>|<step>|<resumes>`.
# `|` cannot appear in an identity, so it is a safe delimiter.

WORKERS_KEY = "workers"
_WORKER_FIELD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")


def format_worker(identity: str, agent_id: str, reuse_key: str, step: str, resumes: int = 0) -> str:
    check_identity(identity, "identity")
    for label, value in (("agent id", agent_id), ("reuse key", reuse_key), ("step", step)):
        if not isinstance(value, str) or not _WORKER_FIELD_RE.fullmatch(value):
            raise ValueError(f"invalid {label} {value!r}: use letters, digits, '_', '-', '.' or ':'")
    if not isinstance(resumes, int) or resumes < 0:
        raise ValueError(f"invalid resume count {resumes!r}")
    return f"{identity}|{agent_id}|{reuse_key}|{step}|{resumes}"


def parse_worker(text: str) -> dict:
    parts = text.split("|")
    if len(parts) == 4:
        parts.append("0")
    if len(parts) != 5:
        raise ValueError(f"malformed worker entry {text!r}")
    identity, agent_id, reuse_key, step, resumes = parts
    try:
        count = int(resumes)
    except ValueError:
        raise ValueError(f"malformed worker entry {text!r}") from None
    return {"identity": identity, "agent_id": agent_id, "reuse_key": reuse_key,
            "step": step, "resumes": count}


def try_parse_worker(text: str) -> dict | None:
    """parse_worker, or None for a malformed entry."""
    try:
        return parse_worker(text)
    except ValueError:
        return None


def bump_resume(workers: list[str], identity: str) -> list[str]:
    """`workers` with `identity`'s resume count raised by one (unchanged if it is not there)."""
    out = []
    for text in workers:
        p = try_parse_worker(text)
        if p is not None and p["identity"] == identity:
            p["resumes"] += 1
            text = format_worker(**p)
        out.append(text)
    return out


def latest_worker(workers: list[str], reuse_key: str) -> dict | None:
    """The most recently registered worker with `reuse_key`, skipping malformed entries."""
    found = None
    for text in workers:
        try:
            parsed = parse_worker(text)
        except ValueError:
            continue
        if parsed["reuse_key"] == reuse_key:
            found = parsed
    return found


def _frontmatter_end(lines: list[str]) -> int | None:
    if not lines or lines[0] != "---":
        return None
    for i in range(1, len(lines)):
        if lines[i] == "---":
            return i
    return None


def _is_workers_key(line: str) -> bool:
    return line == f"{WORKERS_KEY}:" or line.startswith(f"{WORKERS_KEY}: ")


def read_workers(head: str) -> list[str]:
    """The `workers:` list items from a context file head's frontmatter (empty if absent)."""
    lines = head.split("\n")
    end = _frontmatter_end(lines)
    if end is None:
        return []
    items: list[str] = []
    in_list = False
    for line in lines[1:end]:
        if _is_workers_key(line):
            in_list = True
        elif in_list and line.startswith("- "):
            items.append(line[2:])
        else:
            in_list = False
    return items


def write_workers(head: str, workers: list[str]) -> str:
    """Return `head` with its frontmatter `workers:` list replaced by `workers`."""
    lines = head.split("\n")
    end = _frontmatter_end(lines)
    if end is None:
        raise ValueError("context file has no frontmatter")
    kept = []
    skipping = False
    for line in lines[1:end]:
        if _is_workers_key(line):
            skipping = True
            continue
        if skipping and line.startswith("- "):
            continue
        skipping = False
        kept.append(line)
    block = [f"{WORKERS_KEY}:"] + [f"- {w}" for w in workers]
    return "\n".join(["---"] + kept + block + lines[end:])
