"""PipelineContext dataclass and its save()/load() persistence to/from a
markdown file: YAML-ish frontmatter, the Project Configuration section, then a chat-style
discussion of entries (see context_chat.py). Legacy '<!-- section:Name -->' files still load.
"""

import datetime
import dataclasses
from dataclasses import dataclass, field

from context_chat import (
    Entry, HEADER_RE, TAG_MEMBERS, format_entry, legacy_tag, new_id, now_timestamp, parse_entries,
)

# per-step ctx field -> entry tag. Each reads the latest unconsumed entry with that tag.
SINGULAR_SLOTS = {
    "invocation_prompt": "invocation",
    "workspace_setup": "workspace-setup",
    "brief": "brief",
    "review_notes": "review-notes",
    "last_failure": "last-failure",
    "readiness_check_review": "readiness-review",
    "readiness_check_research": "readiness-research",
    "readiness_check_build_result": "readiness-build",
    "validate_result": "validate-result",
    "refactor_summary": "refactor-summary",
    "spec_research": "spec-research",
    "user_input": "user-input",
}

# Fields tagged frontmatter=True below are populated explicitly from YAML
# frontmatter in load(); KNOWN_FRONTMATTER_KEYS (derived at the bottom of this
# module from that tag) is what load() uses to route any other frontmatter key
# into extra_frontmatter instead. Tagging inline keeps the set from drifting
# out of sync as fields are added — there's no separate list to remember to
# update.
FRONTMATTER_FIELD = {"frontmatter": True}


@dataclass
class PipelineContext:
    work_item_id: str = field(metadata=FRONTMATTER_FIELD)
    spec_path: str = field(default="", metadata=FRONTMATTER_FIELD)
    state: str = field(default="init", metadata=FRONTMATTER_FIELD)
    fix_iteration: int = field(default=0, metadata=FRONTMATTER_FIELD)
    review_fix_iteration: int = field(default=0, metadata=FRONTMATTER_FIELD)
    pr_url: str = field(default="", metadata=FRONTMATTER_FIELD)
    build_log: str = field(default="", metadata=FRONTMATTER_FIELD)
    test_log: str = field(default="", metadata=FRONTMATTER_FIELD)
    readiness_check_cycle_count: int = field(default=0, metadata=FRONTMATTER_FIELD)
    consecutive_failures: int = field(default=0, metadata=FRONTMATTER_FIELD)
    review_cycle_count: int = field(default=0, metadata=FRONTMATTER_FIELD)
    troubleshooter_input: str = field(default="", metadata=FRONTMATTER_FIELD)
    pending_agent: str = field(default="", metadata=FRONTMATTER_FIELD)
    hook_phase: str = field(default="", metadata=FRONTMATTER_FIELD)
    pending_trigger: str = field(default="", metadata=FRONTMATTER_FIELD)
    # False when work_item_id is a locally-generated slug rather than a tracker key (an
    # /implement run with no work item key, e.g. a Plan Mode plan or a request).
    tracked_work_item: bool = field(default=True, metadata=FRONTMATTER_FIELD)
    plan_file: str = field(default="", metadata=FRONTMATTER_FIELD)
    source_checkout: str = field(default="", metadata=FRONTMATTER_FIELD)
    # Where the Researcher found the spec, or what it wrote it from (e.g. "repo", "confluence",
    # "plan", "request"). Descriptive only, except "plan" (see spec_needs_approval).
    spec_source: str = field(default="", metadata=FRONTMATTER_FIELD)
    # "" (no question outstanding), "pending" (waiting on the user's reply to the Researcher's
    # question or approval request), or "approved".
    spec_approval: str = field(default="", metadata=FRONTMATTER_FIELD)
    invocation_prompt: str = ""
    project_configuration: str = ""
    started: datetime.datetime = field(default_factory=datetime.datetime.now, metadata=FRONTMATTER_FIELD)
    last_updated: datetime.datetime = field(default_factory=datetime.datetime.now, metadata=FRONTMATTER_FIELD)
    extra_frontmatter: dict = field(default_factory=dict)
    workspace_setup: str = ""
    brief: str = ""
    work_summaries: list = field(default_factory=list)
    review_notes: str = ""
    last_failure: str = ""
    readiness_check_review: str = ""
    readiness_check_research: str = ""
    readiness_check_build_result: str = ""
    validate_result: str = ""
    refactor_summary: str = ""
    spec_research: str = ""
    spec_feedback: str = ""
    user_input: str = ""
    entries: list = field(default_factory=list, repr=False)
    _snapshot: dict = field(default_factory=dict, repr=False)

    def _derive(self):
        """Populate the per-step fields (a view over the chat entries) from self.entries."""
        for fname, tag in SINGULAR_SLOTS.items():
            e = self._active(tag)
            setattr(self, fname, e.text.strip() if e else "")
        self.work_summaries = [e.text.strip() for e in self.entries if e.tag == "work"]
        self.spec_feedback = "\n\n".join(
            e.text.strip() for e in self.entries if e.tag == "spec-feedback" and not e.consumed
        )
        self._snapshot = {
            "singular": {f: getattr(self, f) for f in SINGULAR_SLOTS},
            "work_summaries": list(self.work_summaries),
            "spec_feedback": self.spec_feedback,
            "build_log": self.build_log,
            "test_log": self.test_log,
        }

    def _active(self, tag):
        for e in reversed(self.entries):
            if e.tag == tag and not e.consumed:
                return e
        return None

    def _append(self, tag, text, name=None):
        self.entries.append(Entry(name or TAG_MEMBERS[tag], now_timestamp(), new_id(tag), text.strip()))

    def _sync_entries(self):
        """Turn changes made to the per-step fields since load() into chat entries: a field set
        to a new value appends an entry (and consumes the previous one); a field cleared marks
        the active entry consumed."""
        snap = self._snapshot
        if snap:
            for fname, tag in SINGULAR_SLOTS.items():
                cur = getattr(self, fname)
                if cur == snap["singular"].get(fname, ""):
                    continue
                for e in self.entries:
                    if e.tag == tag:
                        e.consumed = True
                if cur.strip():
                    self._append(tag, cur)
            old_work = snap["work_summaries"]
            for i, text in enumerate(self.work_summaries[len(old_work):], start=len(old_work)):
                self._append("work", text, "Hacker" if i == 0 else "Developer")
            old_fb = snap["spec_feedback"]
            if self.spec_feedback != old_fb:
                if old_fb and self.spec_feedback.startswith(old_fb):
                    self._append("spec-feedback", self.spec_feedback[len(old_fb):])
                else:
                    for e in self.entries:
                        if e.tag == "spec-feedback":
                            e.consumed = True
                    if self.spec_feedback.strip():
                        self._append("spec-feedback", self.spec_feedback)
            links = []
            if self.build_log and self.build_log != snap["build_log"]:
                links.append(f"Build log: {self.build_log}")
            if self.test_log and self.test_log != snap["test_log"]:
                links.append(f"Test log: {self.test_log}")
            if links:
                self._append("logs", "\n".join(links))
        else:
            # Never loaded: everything set on the object is new.
            for fname, tag in SINGULAR_SLOTS.items():
                if getattr(self, fname).strip():
                    self._append(tag, getattr(self, fname))
            for i, text in enumerate(self.work_summaries):
                self._append("work", text, "Hacker" if i == 0 else "Developer")
            if self.spec_feedback.strip():
                self._append("spec-feedback", self.spec_feedback)
            links = []
            if self.build_log:
                links.append(f"Build log: {self.build_log}")
            if self.test_log:
                links.append(f"Test log: {self.test_log}")
            if links:
                self._append("logs", "\n".join(links))
        self._derive()

    def save(self, path):
        self.last_updated = datetime.datetime.now()

        lines = [
            "---",
            f"work_item_id: {self.work_item_id}",
            f"spec_path: {self.spec_path}",
            f"state: {self.state}",
            f"fix_iteration: {self.fix_iteration}",
            f"review_fix_iteration: {self.review_fix_iteration}",
            f"pr_url: {self.pr_url}",
            f"build_log: {self.build_log}",
            f"test_log: {self.test_log}",
            f"readiness_check_cycle_count: {self.readiness_check_cycle_count}",
            f"consecutive_failures: {self.consecutive_failures}",
            f"review_cycle_count: {self.review_cycle_count}",
            f"troubleshooter_input: {self.troubleshooter_input}",
            f"pending_agent: {self.pending_agent}",
            f"hook_phase: {self.hook_phase}",
            f"pending_trigger: {self.pending_trigger}",
            f"tracked_work_item: {'true' if self.tracked_work_item else 'false'}",
            f"plan_file: {self.plan_file}",
            f"source_checkout: {self.source_checkout}",
            f"spec_source: {self.spec_source}",
            f"spec_approval: {self.spec_approval}",
            f"started: {self.started.isoformat()}",
            f"last_updated: {self.last_updated.isoformat()}",
        ]
        for key, value in self.extra_frontmatter.items():
            if isinstance(value, list):
                lines.append(f"{key}:")
                for item in value:
                    lines.append(f"- {item}")
            else:
                lines.append(f"{key}: {value}")
        lines += [
            "---",
            "",
            f"# {self.work_item_id} Dev Team Context",
            "",
        ]

        if self.project_configuration:
            lines += ["<!-- section:Project Configuration -->", "", self.project_configuration.strip(), ""]

        self._sync_entries()
        for entry in self.entries:
            lines.append(format_entry(entry.name, entry.timestamp, entry.id, entry.text, entry.consumed))

        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    @classmethod
    def load(cls, path):
        text = path.read_text(encoding="utf-8")
        lines = text.split("\n")
        meta = {}
        in_frontmatter = False
        current_list_key = None
        body_start = len(lines)
        for idx, line in enumerate(lines):
            if line == "---":
                if in_frontmatter:
                    body_start = idx + 1
                    break
                in_frontmatter = True
                continue
            if not in_frontmatter:
                continue
            if line.startswith("- ") and current_list_key is not None:
                if not isinstance(meta[current_list_key], list):
                    meta[current_list_key] = []
                meta[current_list_key].append(line[2:])
                continue
            if ":" in line:
                key, _, value = line.partition(":")
                key = key.strip()
                value = value.strip()
                if value == "":
                    # May turn out to be a list (if '- ' lines follow) or a
                    # genuinely empty scalar value — resolved lazily above.
                    meta[key] = ""
                    current_list_key = key
                else:
                    meta[key] = value
                    current_list_key = None

        sections = _parse_sections("\n".join(lines[body_start:]))

        ctx = cls(
            work_item_id=meta.get("work_item_id", ""),
            spec_path=meta.get("spec_path", ""),
            state=meta.get("state", "init"),
            fix_iteration=int(meta.get("fix_iteration", 0)),
            review_fix_iteration=int(meta.get("review_fix_iteration", 0)),
            pr_url=meta.get("pr_url", ""),
            build_log=meta.get("build_log", ""),
            test_log=meta.get("test_log", ""),
            readiness_check_cycle_count=int(meta.get("readiness_check_cycle_count", 0)),
            consecutive_failures=int(meta.get("consecutive_failures", 0)),
            review_cycle_count=int(meta.get("review_cycle_count", 0)),
            troubleshooter_input=meta.get("troubleshooter_input", ""),
            pending_agent=meta.get("pending_agent", ""),
            hook_phase=meta.get("hook_phase", ""),
            pending_trigger=meta.get("pending_trigger", ""),
            tracked_work_item=meta.get("tracked_work_item", "true").strip().lower() != "false",
            plan_file=meta.get("plan_file", ""),
            source_checkout=meta.get("source_checkout", ""),
            spec_source=meta.get("spec_source", ""),
            spec_approval=meta.get("spec_approval", ""),
        )

        try:
            ctx.started = datetime.datetime.fromisoformat(meta["started"])
            ctx.last_updated = datetime.datetime.fromisoformat(meta["last_updated"])
        except (KeyError, ValueError):
            pass

        ctx.extra_frontmatter = {
            k: v for k, v in meta.items() if k not in KNOWN_FRONTMATTER_KEYS
        }
        body = "\n".join(lines[body_start:])
        ctx.project_configuration = sections.get("Project Configuration", "")
        ctx.entries = parse_entries(body)
        # Legacy (pre-chat) files: convert each named section into an entry.
        for name, content in sections.items():
            tag = legacy_tag(name)
            if tag is None or not content.strip():
                continue
            member = "Developer" if name.startswith("Fix ") else TAG_MEMBERS[tag]
            ctx.entries.append(Entry(member, now_timestamp(), new_id(tag), content.strip()))
        ctx._derive()

        return ctx


# Derived (not hand-maintained) from the fields tagged frontmatter=True above,
# so this can't drift out of sync as fields are added to PipelineContext.
KNOWN_FRONTMATTER_KEYS = {
    f.name for f in dataclasses.fields(PipelineContext)
    if f.metadata.get("frontmatter")
}


def _parse_sections(body: str) -> dict[str, str]:
    """Split a markdown body into {heading: content} by '<!-- section:Name -->' sentinels."""
    sections: dict[str, str] = {}
    current_heading: str | None = None
    current_lines: list[str] = []

    for line in body.split("\n"):
        if line.startswith("<!-- section:") and line.endswith(" -->"):
            if current_heading is not None:
                sections[current_heading] = "\n".join(current_lines).strip()
            current_heading = line[len("<!-- section:"):-len(" -->")].strip()
            current_lines = []
        elif HEADER_RE.match(line):
            # A chat entry ends whatever sentinel section came before it.
            if current_heading is not None:
                sections[current_heading] = "\n".join(current_lines).strip()
            current_heading = None
            current_lines = []
        elif current_heading is not None:
            current_lines.append(line)

    if current_heading is not None:
        sections[current_heading] = "\n".join(current_lines).strip()

    return sections
