"""PipelineContext dataclass and its save()/load() persistence to/from a
markdown file with YAML-ish frontmatter plus named '<!-- section:Name -->'
body sections.
"""

import datetime
import dataclasses
from dataclasses import dataclass, field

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
    # /implement run started from a Plan Mode plan, a prompt, or a documentation edit).
    tracked_work_item: bool = field(default=True, metadata=FRONTMATTER_FIELD)
    # What /implement was given: "work-item", "plan", or "request" (a prompt or a docs edit —
    # the Researcher tells those two apart itself).
    input_kind: str = field(default="work-item", metadata=FRONTMATTER_FIELD)
    plan_file: str = field(default="", metadata=FRONTMATTER_FIELD)
    source_checkout: str = field(default="", metadata=FRONTMATTER_FIELD)
    # How the Researcher obtained spec_path, e.g. "local", "confluence", "generated-prompt".
    spec_source: str = field(default="", metadata=FRONTMATTER_FIELD)
    # "" (no approval asked yet), "pending" (waiting on the user), or "approved".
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
            f"input_kind: {self.input_kind}",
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

        if self.invocation_prompt:
            lines += ["<!-- section:Invocation -->", "", self.invocation_prompt.strip(), ""]

        if self.project_configuration:
            lines += ["<!-- section:Project Configuration -->", "", self.project_configuration.strip(), ""]

        if self.spec_research:
            lines += ["<!-- section:Spec Research -->", "", self.spec_research.strip(), ""]

        if self.spec_feedback:
            lines += ["<!-- section:Spec Feedback -->", "", self.spec_feedback.strip(), ""]

        if self.user_input:
            lines += ["<!-- section:User Input -->", "", self.user_input.strip(), ""]

        if self.workspace_setup:
            lines += ["<!-- section:Workspace Setup -->", "", self.workspace_setup.strip(), ""]

        if self.brief:
            lines += ["<!-- section:Researcher Brief -->", "", self.brief.strip(), ""]

        if self.work_summaries:
            lines += ["<!-- section:Implementation Summary -->", "", self.work_summaries[0].strip(), ""]
            for i, summary in enumerate(self.work_summaries[1:], start=1):
                lines += [f"<!-- section:Fix {i} -->", "", summary.strip(), ""]

        if self.review_notes:
            lines += ["<!-- section:Review Notes -->", "", self.review_notes.strip(), ""]

        if self.last_failure:
            lines += ["<!-- section:Last Failure -->", "", self.last_failure.strip(), ""]

        if self.readiness_check_review:
            lines += ["<!-- section:Readiness Check Review -->", "", self.readiness_check_review.strip(), ""]

        if self.readiness_check_research:
            lines += ["<!-- section:Readiness Check Research -->", "", self.readiness_check_research.strip(), ""]

        if self.readiness_check_build_result:
            lines += ["<!-- section:Readiness Check Build Result -->", "", self.readiness_check_build_result.strip(), ""]

        if self.validate_result:
            lines += ["<!-- section:Validate Result -->", "", self.validate_result.strip(), ""]

        if self.refactor_summary:
            lines += ["<!-- section:Refactor Summary -->", "", self.refactor_summary.strip(), ""]

        log_links = []
        if self.build_log:
            log_links.append(f"- Build: {self.build_log}")
        if self.test_log:
            log_links.append(f"- Tests: {self.test_log}")
        if log_links:
            lines += ["<!-- section:Logs -->", ""] + log_links + [""]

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
            input_kind=meta.get("input_kind", "") or "work-item",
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
        ctx.invocation_prompt = sections.get("Invocation", "")
        ctx.project_configuration = sections.get("Project Configuration", "")
        ctx.workspace_setup = sections.get("Workspace Setup", "")
        ctx.brief = sections.get("Researcher Brief", "")
        ctx.review_notes = sections.get("Review Notes", "")
        ctx.last_failure = sections.get("Last Failure", "")
        ctx.readiness_check_review = sections.get("Readiness Check Review", "")
        ctx.readiness_check_research = sections.get("Readiness Check Research", "")
        ctx.readiness_check_build_result = sections.get("Readiness Check Build Result", "")
        ctx.validate_result = sections.get("Validate Result", "")
        ctx.refactor_summary = sections.get("Refactor Summary", "")
        ctx.spec_research = sections.get("Spec Research", "")
        ctx.spec_feedback = sections.get("Spec Feedback", "")
        ctx.user_input = sections.get("User Input", "")
        if "Implementation Summary" in sections:
            ctx.work_summaries = [sections["Implementation Summary"]]
            i = 1
            while f"Fix {i}" in sections:
                ctx.work_summaries.append(sections[f"Fix {i}"])
                i += 1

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
        elif current_heading is not None:
            current_lines.append(line)

    if current_heading is not None:
        sections[current_heading] = "\n".join(current_lines).strip()

    return sections
