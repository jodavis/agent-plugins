"""Team chat entries: the format of the discussion in a dev-team context file.

The body of a dev-team context file is a discussion between team members. Each response is
one entry, headed by the unique identity of its writer (`<AgentType>-<hex>`, e.g.
`Developer-3f9a1c`; `User`, or a bare type such as `Script_Runner` for entries the step machine
writes). The member type comes from the identity:

    ## <identity> (<ISO DateTime>) - <UniqueID>
    > first line of the response
    >
    > more of the response

Every line of the response is block-quoted (blank lines become a bare `>`). An entry begins at
a header line and ends at the first line that is not block-quoted. A line
`<!-- read: <reader>, <reader> -->` directly after the quote lists the readers that have read the
entry (the step machine is the reader `step-machine`). Anything else between entries is ignored.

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

HEADER_RE = re.compile(r"^## (?P<identity>[A-Za-z0-9][A-Za-z0-9_.-]*) \((?P<ts>[^)]+)\) - (?P<id>\S+)$")
READ_MARKER_RE = re.compile(r"^<!-- read: (?P<readers>.*) -->$")
STEP_MACHINE = "step-machine"
LOCK_TIMEOUT_SECONDS = 30.0

# The one tag registry: tag -> member that normally writes it.
TAGS = {
    "invocation": "User",
    "spec-feedback": "User",
    "user-input": "User",
    "spec-research": "Researcher",
    "readiness-research": "Researcher",
    "workspace-setup": "Planner",
    "brief": "Planner",
    "work": "Hacker",
    "refactor-summary": "Developer",
    "review-notes": "Reviewer",
    "readiness-review": "Reviewer",
    "last-failure": "Orchestrator",
    "validate-result": "Script Runner",
    "readiness-build": "Script Runner",
    "pr-url": "Hacker",
    "logs": "Script Runner",
    "question": "Orchestrator",
}
TAG_MEMBERS = dict(TAGS)
# Every team member that may write: the tag owners plus the Troubleshooter, which asks the user
# its questions in the chat like everyone else.
MEMBERS = frozenset(TAG_MEMBERS.values()) | {"Troubleshooter"}


class Entry:
    def __init__(self, name, timestamp, id, text, consumed=False, writer="", read_by=()):
        """`name` is the member type (e.g. `Script Runner`); `writer` the writer's identity,
        defaulting to the type itself (`Script_Runner`) for entries with no unique writer."""
        self.name = name
        self.timestamp = timestamp
        self.id = id
        self.text = text
        self.writer = writer or name.replace(" ", "_")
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
    for reader in readers:
        check_identity(reader, "reader")
    if consumed:
        readers.add(STEP_MACHINE)
    identity = writer or name.replace(" ", "_")
    check_identity(identity, "writer")
    lines = [f"## {identity} ({timestamp}) - {entry_id}"]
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
            if rm:
                read_by = {r.strip() for r in rm["readers"].split(",") if r.strip()}
                i += 1
        identity = m["identity"]
        entries.append(Entry(writer_member(identity), m["ts"], m["id"], "\n".join(text_lines),
                             writer=identity, read_by=read_by))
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
