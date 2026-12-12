"""Chat-style context file entries.

The body of a dev-team context file is a discussion between team members. Each response is
one entry:

    ## <MemberName> (<ISO DateTime>) - <UniqueID>
    > first line of the response
    >
    > more of the response

Every line of the response is block-quoted (blank lines become a bare `>`). An entry begins at
a header line and ends at the first line that is not block-quoted. A line `<!-- consumed -->`
directly after the quote marks the entry as already acted on by the step machine. Anything
else between entries is ignored.

Step marker: one member can write several kinds of output (the Researcher writes spec research
and readiness-check research), so the UniqueID is `<tag>-<hash>`. The tag (see TAG_MEMBERS)
says which kind of output the entry is; step-machine lookups use the tag, not the member.
"""

import datetime
import re
import uuid
from dataclasses import dataclass

HEADER_RE = re.compile(r"^## (?P<name>[^()]+?) \((?P<ts>[^)]+)\) - (?P<id>\S+)$")
CONSUMED_MARKER = "<!-- consumed -->"

# tag -> member that normally writes it
TAG_MEMBERS = {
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
}

# legacy `<!-- section:X -->` names -> tag ("Fix N" handled in legacy_tag)
LEGACY_SECTION_TAGS = {
    "Invocation": "invocation",
    "Spec Feedback": "spec-feedback",
    "User Input": "user-input",
    "Spec Research": "spec-research",
    "Readiness Check Research": "readiness-research",
    "Workspace Setup": "workspace-setup",
    "Researcher Brief": "brief",
    "Implementation Summary": "work",
    "Refactor Summary": "refactor-summary",
    "Review Notes": "review-notes",
    "Readiness Check Review": "readiness-review",
    "Last Failure": "last-failure",
    "Validate Result": "validate-result",
    "Readiness Check Build Result": "readiness-build",
    "PR URL": "pr-url",
    "Logs": "logs",
}


def legacy_tag(section_name: str) -> str | None:
    if section_name in LEGACY_SECTION_TAGS:
        return LEGACY_SECTION_TAGS[section_name]
    if re.fullmatch(r"Fix \d+", section_name):
        return "work"
    return None


@dataclass
class Entry:
    name: str
    timestamp: str
    id: str
    text: str
    consumed: bool = False

    @property
    def tag(self) -> str:
        return self.id.rsplit("-", 1)[0] if "-" in self.id else ""


def now_timestamp() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def new_id(tag: str = "") -> str:
    short = uuid.uuid4().hex[:6]
    return f"{tag}-{short}" if tag else short


def format_entry(name: str, timestamp: str, entry_id: str, text: str, consumed: bool = False) -> str:
    lines = [f"## {name} ({timestamp}) - {entry_id}"]
    for line in text.strip("\n").split("\n"):
        lines.append(f"> {line}" if line != "" else ">")
    if consumed:
        lines.append(CONSUMED_MARKER)
    return "\n".join(lines) + "\n"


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
        consumed = False
        if i < len(lines) and lines[i].strip() == CONSUMED_MARKER:
            consumed = True
            i += 1
        entries.append(Entry(m["name"], m["ts"], m["id"], "\n".join(text_lines), consumed))
    return entries


def latest(entries: list[Entry], name: str) -> Entry | None:
    return latest_matching(entries, name, lambda e: True)


def latest_matching(entries: list[Entry], name: str, predicate) -> Entry | None:
    for entry in reversed(entries):
        if entry.name == name and predicate(entry):
            return entry
    return None
