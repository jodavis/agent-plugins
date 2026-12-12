"""PipelineContext dataclass and its save()/load() persistence to/from a
markdown file: YAML-ish frontmatter, the Project Configuration section, then a chat-style
discussion of entries (see context_chat.py). Legacy '<!-- section:Name -->' files still load.
"""

import datetime
import dataclasses
from dataclasses import dataclass, field

from context_chat import (
    Entry, HEADER_RE, STEP_MACHINE, TAG_MEMBERS, atomic_write, bump_resume, file_lock,
    format_entry_obj, legacy_tag, new_id, now_timestamp, open_question, parse_entries,
    read_workers, split_head,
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

_EMPTY_SNAPSHOT = {"singular": {}, "work_summaries": [], "spec_feedback": "", "build_log": "", "test_log": ""}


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
    # Registry of live, resumable workers, one `<identity>|<agent-id>|<reuse-key>|<step>|<resumes>`
    # string each (see context_chat.format_worker). The orchestrator maintains it through
    # context_workers.py; save() keeps the on-disk list unless this run changed it.
    workers: list = field(default_factory=list, metadata=FRONTMATTER_FIELD)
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
    _workers_loaded: list = field(default_factory=list, repr=False)
    _resume_counts: list = field(default_factory=list, repr=False)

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
        the active entry consumed. A context that was never loaded diffs against an empty
        baseline, so everything set on it is new.

        Mutation contract: only the net change between load() and save() is recorded, compared
        on stripped text. Setting a field back to its loaded value (for example clearing then
        re-setting the same text) records nothing, and work_summaries is append-only: edits to
        existing items are ignored."""
        snap = self._snapshot or _EMPTY_SNAPSHOT
        for fname, tag in SINGULAR_SLOTS.items():
            cur = getattr(self, fname).strip()
            if cur == snap["singular"].get(fname, ""):
                continue
            self._consume_all(tag)
            if cur:
                self._append(tag, cur)
        old_work = snap["work_summaries"]
        for i, text in enumerate(self.work_summaries[len(old_work):], start=len(old_work)):
            if text.strip():
                self._append("work", text, "Hacker" if i == 0 else "Developer")
        self._sync_spec_feedback(snap["spec_feedback"])
        links = [
            f"{label}: {value}"
            for label, value, old in (
                ("Build log", self.build_log, snap["build_log"]),
                ("Test log", self.test_log, snap["test_log"]),
            )
            if value and value != old
        ]
        if links:
            self._append("logs", "\n".join(links))
        self._derive()

    def _consume_all(self, tag):
        for e in self.entries:
            if e.tag == tag:
                e.consumed = True

    def _sync_spec_feedback(self, old_fb):
        """Feedback accumulates: text appended to the old value becomes a new entry; any other
        change replaces the pending feedback."""
        new_fb = self.spec_feedback.strip()
        if new_fb == old_fb:
            return
        if old_fb and new_fb.startswith(old_fb):
            self._append("spec-feedback", new_fb[len(old_fb):])
            return
        self._consume_all("spec-feedback")
        if new_fb:
            self._append("spec-feedback", new_fb)

    def save(self, path):
        self.last_updated = datetime.datetime.now()
        self._sync_entries()
        path.parent.mkdir(parents=True, exist_ok=True)
        with file_lock(path):
            self.entries = self._merge_disk_entries(path)
            self._merge_disk_workers(path)
            lines = self._frontmatter_and_head_lines()
            for entry in self.entries:
                lines.append(format_entry_obj(entry))
            atomic_write(path, "\n".join(lines) + "\n")
        self._workers_loaded = list(self.workers)
        # The merge may have brought in entries a script wrote since load(); re-derive so the
        # per-step fields match what is now on disk.
        self._derive()

    def note_resume(self, identity):
        """Count one resume of `identity`; applied to the registry on the next save()."""
        self._resume_counts.append(identity)

    def discard_resume_counts(self):
        self._resume_counts = []

    def _merge_disk_workers(self, path):
        """The registry is maintained by scripts (context_workers.py) between load() and save(),
        so the disk list wins unless this run changed it. Resumes counted with note_resume() are
        then applied to the disk list."""
        if self.workers == self._workers_loaded:
            try:
                self.workers = read_workers(split_head(path.read_text(encoding="utf-8"))[0])
            except FileNotFoundError:
                pass
        for identity in self._resume_counts:
            self.workers = bump_resume(self.workers, identity)
        self._resume_counts = []

    def _frontmatter_and_head_lines(self):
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
            "workers:",
            *[f"- {w}" for w in self.workers],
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
        return lines

    def _merge_disk_entries(self, path):
        """Entries other writers (the write script) added or changed since load() must survive
        this rewrite. The disk entry wins (text, writer, other readers' markers); our entries
        not yet on disk are appended; our step-machine read marker carries over only when the
        entry's text is unchanged on disk."""
        try:
            disk = parse_entries(split_head(path.read_text(encoding="utf-8"))[1])
        except FileNotFoundError:
            return self.entries
        ours = {e.id: e for e in self.entries}
        merged = []
        for d in disk:
            mine = ours.pop(d.id, None)
            if mine is not None and mine.consumed and mine.text.strip() == d.text.strip():
                d.read_by.add(STEP_MACHINE)
            merged.append(d)
        merged.extend(e for e in self.entries if e.id in ours)
        return merged

    def open_question(self):
        return open_question(self.entries)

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
            workers=list(meta["workers"]) if isinstance(meta.get("workers"), list) else [],
        )
        ctx._workers_loaded = list(ctx.workers)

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
