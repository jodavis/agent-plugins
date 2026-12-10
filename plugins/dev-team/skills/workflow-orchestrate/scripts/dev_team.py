#!/usr/bin/env python3
"""dev-team pipeline step machine.

Entry point: main() — accepts a Jira work item ID and context file path, runs the
dev-team pipeline until an agent is needed, then exits with a JSON descriptor on
stdout (exit code 0). The orchestration loop in dev-team.md re-invokes this script
after each agent run.

To start fresh, delete the context file:
  ~/.dev-team/<repo-slug>/<work-item-id>.md
"""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

from pipeline_context import PipelineContext

# Reconfigure stdout/stderr to UTF-8 early so that Unicode characters in agent
# output (e.g. arrows, bullets) don't crash on Windows cp1252 terminals.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

MAX_FIX_ITERATIONS = 5
MAX_REVIEW_FIX_ITERATIONS = 3
CONSECUTIVE_FAILURES_THRESHOLD = 3
REVIEW_LOOP_THRESHOLD = MAX_REVIEW_FIX_ITERATIONS


# ---------------------------------------------------------------------------
# Step-machine exit protocol
# ---------------------------------------------------------------------------

def exit_with_actions(descriptors: list[dict]) -> NoReturn:
    """Emit a JSON array of action descriptors on stdout and exit 0.

    Called when the pipeline needs one or more agents/scripts to run. The
    orchestration loop in dev-team.md parses this array, dispatches each item
    in parallel, then re-invokes the script.
    """
    print(json.dumps(descriptors), flush=True)
    sys.exit(0)


def compute_context_path(work_item_id: str, repo_slug: str) -> Path:
    """Compute the context file path for a work item.

    Base: DEV_TEAM_STATE_DIR env var, or ~/.dev-team if unset.
    Full path: <base>/<repo_slug>/<work_item_id>.md

    This helper is used by dev-team.md before invoking the script. The script
    itself receives --context-file as a required argument with no fallback.
    """
    base_env = os.environ.get("DEV_TEAM_STATE_DIR")
    base = Path(base_env) if base_env else Path.home() / ".dev-team"
    return base / repo_slug / f"{work_item_id}.md"


# ---------------------------------------------------------------------------
# Pending scratch-file deliverables (see issue #191)
# ---------------------------------------------------------------------------
#
# Nested skills invoked via `workflow-worker` used to be asked to both produce a large
# deliverable as their final chat message *and* remember to write it to the shared context file
# afterward, in the same turn. That reliably failed: producing the deliverable is the model's
# natural stopping point, and no "keep going after this" instruction survived reaching it. Skills
# now compose their deliverable directly as the content of a `Write` call to a private scratch
# file instead — never printed as chat text, so there is no separate "also remember to..." step to
# skip — then return a single word (`successful`) as their entire final message. This
# preprocessing step is the deterministic (non-LLM) counterpart that actually lands that content
# in the shared context file, run once at the start of every orchestration-loop iteration, before
# the context file is loaded.

_PENDING_DIR_NAME = ".pending"
_SECTION_SENTINEL_PREFIX = "<!-- section:"
_SECTION_SENTINEL_SUFFIX = " -->"


def _replace_or_append_section(context_text: str, section_name: str, content: str) -> str:
    """Deterministic counterpart to the Edit-based sentinel-replace-or-append convention
    `workflow-worker`/`use-context-file` describe for agent-driven writes: replace everything
    between `<!-- section:<section_name> -->` and the next `<!-- section:` marker (or end of
    file), or append a new sentinel + content if it doesn't already exist."""
    sentinel = f"{_SECTION_SENTINEL_PREFIX}{section_name}{_SECTION_SENTINEL_SUFFIX}"
    lines = context_text.splitlines()
    new_block = [sentinel, "", content.strip(), ""]

    start = next((i for i, line in enumerate(lines) if line.strip() == sentinel), None)
    if start is None:
        if lines and lines[-1].strip() != "":
            lines.append("")
        lines.extend(new_block)
        return "\n".join(lines) + "\n"

    end = len(lines)
    for j in range(start + 1, len(lines)):
        stripped = lines[j].strip()
        if stripped.startswith(_SECTION_SENTINEL_PREFIX) and stripped.endswith(_SECTION_SENTINEL_SUFFIX):
            end = j
            break
    lines[start:end] = new_block
    return "\n".join(lines) + "\n"


def merge_pending_deliverables(context_path: Path, work_item_id: str) -> None:
    """Merge every pending `<work-item-id>__<section-name>.md` scratch file in the context
    file's sibling `.pending/` directory into the context file itself, then delete each one.

    `<section-name>` is the scratch filename's stem after the `<work-item-id>__` prefix, with
    underscores standing in for the spaces in the real section name (no shipped section name
    contains a literal underscore, so this mapping is unambiguous to reverse). A no-op — cheap
    and safe to call unconditionally — when the `.pending/` directory doesn't exist or holds
    nothing for this work item."""
    pending_dir = context_path.parent / _PENDING_DIR_NAME
    if not pending_dir.is_dir():
        return

    prefix = f"{work_item_id}__"
    scratch_paths = sorted(p for p in pending_dir.glob(f"{prefix}*.md") if p.is_file())
    if not scratch_paths:
        return

    context_text = context_path.read_text(encoding="utf-8") if context_path.exists() else ""
    for scratch_path in scratch_paths:
        section_name = scratch_path.stem[len(prefix):].replace("_", " ")
        content = scratch_path.read_text(encoding="utf-8")
        context_text = _replace_or_append_section(context_text, section_name, content)
    context_path.write_text(context_text, encoding="utf-8")

    for scratch_path in scratch_paths:
        scratch_path.unlink()


# ---------------------------------------------------------------------------
# Counter helpers
# ---------------------------------------------------------------------------

def _apply_counter_updates(ctx: "PipelineContext", step_name: str, trigger: str) -> None:
    """Update pipeline counters after a step returns a trigger.

    Called by DevTeamPipeline.run() after a step returns normally (not via
    exit_with_actions). The step_name is the state that just completed.
    """
    if step_name == "reviewing":
        ctx.review_cycle_count += 1
    elif step_name == "readiness_check":
        if trigger == "changes_requested":
            ctx.readiness_check_cycle_count += 1
        elif trigger == "approved":
            ctx.readiness_check_cycle_count = 0
            ctx.review_cycle_count = 0


class ResumeError(RuntimeError):
    """Raised by resume_from_terminal_state() for any --resume usage error."""


def default_resume_state(ctx: "PipelineContext") -> str:
    """The natural re-entry point for a bare `--resume` (no explicit target) — depends on which
    of the two distinct edges into terminal 'failed' actually fired (`implement-task-plan.md`):
    `fixing -> failed` (the pre-PR build/test loop, `MAX_FIX_ITERATIONS`) has no PR yet, so
    resuming at 'readiness_check' would run ReadinessCheckStep against an empty `pr_url`;
    `fixing_pr -> failed` (the post-review fix loop, `MAX_REVIEW_FIX_ITERATIONS`) already has one.
    `pr_url` being set or not is exactly the distinguishing signal between the two, so it's what
    this picks on. A run that never got past setup restarts there instead: with no `spec_path`,
    research never finished; with no `Workspace Setup` section, the working branch was never
    prepared."""
    if not ctx.spec_path:
        return "researching"
    if not ctx.workspace_setup:
        return "preparing_workspace"
    return "readiness_check" if ctx.pr_url else "validating"


def resume_from_terminal_state(ctx: "PipelineContext", workflow: "WorkflowDefinition", resume_state: str) -> None:
    """Reset every fix/readiness-check retry counter to 0 and re-enter at `resume_state` (#202) — the
    formal recovery path for a task that reached the terminal 'failed' state after a human fixed
    the underlying issue by hand outside the pipeline. Mutates `ctx` in place; does not save it
    (the caller does, alongside its own other bookkeeping).

    `resume_state` is the caller's already-resolved target — pass `default_resume_state(ctx)` for
    the "no explicit target given" case rather than hardcoding one here, since the right default
    depends on `ctx.pr_url`, not just the workflow shape.

    Raises ResumeError if `ctx.state` isn't actually a terminal state to resume from, if it's
    specifically 'done' (a successful completion is never something to "resume" from), or if
    `resume_state` isn't a real state this workflow's transition table knows about.
    """
    if ctx.state not in workflow.terminal_states:
        raise ResumeError(
            f"--resume has nothing to do: current state '{ctx.state}' is not terminal"
        )
    if ctx.state == "done":
        raise ResumeError("--resume is not valid from the terminal 'done' state")
    if resume_state not in workflow.transitions:
        raise ResumeError(
            f"--resume target state '{resume_state}' is not a known state in this workflow"
        )

    ctx.fix_iteration = 0
    ctx.review_fix_iteration = 0
    ctx.readiness_check_cycle_count = 0
    ctx.review_cycle_count = 0
    ctx.consecutive_failures = 0
    ctx.state = resume_state


def _handle_agent_failure(ctx: "PipelineContext") -> None:
    """Increment consecutive_failures after an agent return was empty or unparseable."""
    ctx.consecutive_failures += 1


def _handle_agent_success(ctx: "PipelineContext") -> None:
    """Reset consecutive_failures after any successful agent return."""
    ctx.consecutive_failures = 0


# ---------------------------------------------------------------------------
# Workflow definition (parsed from a Mermaid stateDiagram-v2 file)
# ---------------------------------------------------------------------------

@dataclass
class WorkflowDefinition:
    transitions: dict[str, dict[str, str]]
    terminal_states: set[str]
    initial_state: str


def parse_workflow(path: Path) -> WorkflowDefinition:
    """Parse a Mermaid stateDiagram-v2 block from a markdown file.

    Recognises three line forms inside the diagram:
      [*] --> StateA          → initial state
      StateA --> [*]          → terminal state
      StateA --> StateB : t   → transition with trigger t
    """
    text = path.read_text(encoding="utf-8")

    match = re.search(r"```mermaid\s*\n(.*?)```", text, re.DOTALL)
    if not match:
        raise ValueError(f"No mermaid fenced block found in {path}")

    transitions: dict[str, dict[str, str]] = {}
    terminal_states: set[str] = set()
    initial_state: str | None = None

    for raw_line in match.group(1).splitlines():
        line = raw_line.strip()
        if "-->" not in line:
            continue

        m = re.match(r"^([\w-]+)\s+-->\s+\[\*\]$", line)
        if m:
            terminal_states.add(m.group(1))
            continue

        m = re.match(r"^\[\*\]\s+-->\s+([\w-]+)$", line)
        if m:
            initial_state = m.group(1)
            continue

        m = re.match(r"^([\w-]+)\s+-->\s+([\w-]+)\s*:\s*([\w-]+)$", line)
        if m:
            src, dst, trigger = m.group(1), m.group(2), m.group(3)
            transitions.setdefault(src, {})[trigger] = dst
            continue

    if initial_state is None:
        raise ValueError(f"No initial state ([*] --> ...) found in {path}")

    return WorkflowDefinition(
        transitions=transitions,
        terminal_states=terminal_states,
        initial_state=initial_state,
    )


# ---------------------------------------------------------------------------
# State machine
# ---------------------------------------------------------------------------

class StateMachine:
    """Simple state machine backed by a dict-of-dicts transition table."""

    def __init__(self, transitions: dict[str, dict[str, str]], initial: str) -> None:
        self._transitions = transitions
        self.state = initial

    def transition(self, trigger: str) -> str:
        """Advance to the next state via trigger. Returns new state."""
        available = self._transitions.get(self.state, {})
        if trigger not in available:
            raise ValueError(
                f"Invalid trigger '{trigger}' from state '{self.state}'. "
                f"Available: {list(available)}"
            )
        self.state = available[trigger]
        return self.state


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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_failing_pr_checks(pr_url: str) -> str:
    """Run `gh pr checks <pr_url>` and return output for failing checks.

    Returns a string with failing check lines, or empty string if all pass or
    if gh is unavailable / the command fails.
    """
    try:
        result = subprocess.run(
            ["gh", "pr", "checks", pr_url],
            capture_output=True,
            text=True,
            timeout=60,
        )
        output = result.stdout + result.stderr
        # Return lines that indicate a failing check (non-passing status)
        failing_lines = [
            line for line in output.splitlines()
            if any(word in line.lower() for word in ("fail", "error", "x "))
        ]
        return "\n".join(failing_lines) if failing_lines else ""
    except (FileNotFoundError, subprocess.TimeoutExpired, subprocess.CalledProcessError):
        return ""


def _commit_and_push(work_item_id: str) -> None:
    """Push the current branch. The developer is expected to have already committed."""
    try:
        subprocess.run(["git", "add", "-A"], check=True, cwd=REPO_ROOT, capture_output=True)
        diff = subprocess.run(
            ["git", "diff", "--cached", "--quiet"], cwd=REPO_ROOT, capture_output=True,
        )
        if diff.returncode != 0:
            subprocess.run(
                ["git", "commit", "-m", f"{work_item_id}: uncommitted changes at validation"],
                check=True, cwd=REPO_ROOT, capture_output=True,
            )
        subprocess.run(
            ["git", "push", "origin", "HEAD"],
            check=True, cwd=REPO_ROOT, capture_output=True,
        )
    except subprocess.CalledProcessError as e:
        print(f"Warning: git commit/push failed (continuing): {e.stderr}", flush=True)


def _project_configuration(ctx: "PipelineContext") -> dict:
    """Return the project configuration cached on `ctx.project_configuration` at
    context-file creation time, or {} if it was never populated."""
    if not ctx.project_configuration:
        return {}
    return json.loads(ctx.project_configuration)


def _resolve_validation_script(config: dict, repo_root: Path) -> str | None:
    """Return the command line that runs this project's validation commands, or None if
    unconfigured.

    `validation` is a list of shell command strings, run in order from the repo root by
    run_validation.py. A project without any validation commands (e.g. a repo the user
    doesn't own) opts out by leaving `validation` null, absent, or an empty list in its
    .dev-team/config.yaml — see get-project-configuration's null-value convention.
    """
    validation = config.get("validation")
    if not validation:
        return None
    run_validation_script = Path(__file__).parent / "run_validation.py"
    return f'{sys.executable} "{run_validation_script}" --repo-root "{repo_root}"'


def _resolve_hook_map(config: dict, key: str) -> dict:
    """Return the ordered label:instruction map configured under one `instructions:` key.

    Filters out any entry disabled via a null/"" value (the existing per-label disable
    convention — a more specific config tier can silence one inherited label without
    touching its siblings). An absent or entirely null/empty key resolves to {}.

    The label is only meaningful here and in the merge step that follows (deduplicating an
    entry a trigger-specific and an unconditional key both define) — once merged, only the
    surviving instruction *text* is ever handed to a "hooks" action descriptor, as a bare list.
    """
    instructions = config.get("instructions") or {}
    entries = instructions.get(key) or {}
    return {label: instruction for label, instruction in entries.items() if instruction}


def parse_json_output(text: str) -> dict:
    """Extract the last parseable JSON object from agent output text."""
    for line in reversed(text.strip().splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue

    for block in reversed(re.findall(r"```(?:json)?\s*\n([\s\S]*?)\n```", text)):
        try:
            result = json.loads(block.strip())
            if isinstance(result, dict):
                return result
        except json.JSONDecodeError:
            continue

    return {}


def _researcher_validated(content: str) -> bool:
    """Return True if researcher-validate reported success.

    Expects a JSON object with a "status" field ("validated" | "failed"),
    matching the standardized skill output format.
    """
    result = parse_json_output(content)
    status = result.get("status", "")
    if status == "validated":
        return True
    if status == "failed":
        return False
    # Unrecognised format — treat as not validated so the readiness check retries.
    return False


def _parse_approval_status(content: str) -> str:
    """Extract approval status from agent output.

    Returns "approved" or "changes_requested". Falls back to scanning the
    content for the word "approved" if JSON parsing fails, to guard against
    minor output format deviations.
    """
    result = parse_json_output(content)
    status = result.get("status", "")
    if status in ("approved", "changes_requested"):
        return status
    # Secondary heuristic: look for the keyword in the text
    lower = content.lower()
    if "approved" in lower and "changes_requested" not in lower:
        return "approved"
    return "changes_requested"


def _troubleshooter_descriptor(
    trigger: str, context_path: Path, ctx: "PipelineContext"
) -> dict:
    """Build the exit descriptor for a troubleshooter spawn."""
    return {
        "action": "spawn_agent",
        "message": f"Pipeline issue detected (trigger: {trigger}). Troubleshooter is intervening.",
        "skill": "troubleshooter",
        "trigger": trigger,
        "context_file": str(context_path),
        "cycle_count": ctx.consecutive_failures if trigger == "consecutive_failures"
                       else ctx.review_cycle_count,
    }


def _check_and_trigger_troubleshooter(
    trigger: str,
    threshold: int,
    count: int,
    ctx: "PipelineContext",
    context_path: Path,
) -> None:
    """Exit with a troubleshooter descriptor if count has reached threshold."""
    if count >= threshold:
        ctx.save(context_path)
        exit_with_actions([_troubleshooter_descriptor(trigger, context_path, ctx)])


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------

class Step(ABC):
    """A single phase of the dev-team pipeline."""

    handles: str

    # Stable event name _do_get_actions_and_exit() uses to resolve before-<event>/
    # after-<event>-<trigger> instructions from the project's `instructions:` config and
    # dispatch them as their own "hooks" pipeline steps. None means this Step has no single
    # wrappable agent/script session (e.g. an inline step, or a ParallelSteps composite with
    # no single action of its own) and no hooks apply to it.
    EVENT_NAME: str | None = None

    @abstractmethod
    def get_actions(self) -> list[dict]:
        """Return action descriptors to dispatch. Empty list means inline step."""
        ...

    @abstractmethod
    def handle_results(self) -> str:
        """Process results from the context file and return a trigger moniker."""
        ...


# Replies to an approval question that count as approval. Anything else is treated as
# feedback for the Researcher to revise the spec with.
_APPROVAL_REPLIES = frozenset({
    "approve", "approved", "yes", "y", "lgtm", "ok", "okay", "looks good", "proceed", "go",
    "go ahead", "ship it",
})


def is_approval_reply(answer: str) -> bool:
    """Return True if a human's reply to the spec-approval question approves the spec."""
    normalized = re.sub(r"[^\w\s]", "", answer).strip().lower()
    return normalized in _APPROVAL_REPLIES


def _task_count(result: dict) -> int:
    try:
        return int(result.get("task_count", 1) or 1)
    except (TypeError, ValueError):
        return 1


def spec_needs_approval(result: dict) -> bool:
    """A spec the Researcher wrote itself needs the user's approval before planning, unless it
    came from a plan the user already approved in Plan Mode (`spec_source: plan`). A generated
    spec that splits the work into several tasks always needs approval, because /implement
    runs one task per pipeline and the user should decide whether to split it first. Specs
    the Researcher located rather than wrote never need approval."""
    if result.get("status") != "generated":
        return False
    return result.get("spec_source") != "plan" or _task_count(result) > 1


def _research_is_complete(result: dict) -> bool:
    return result.get("status") in ("located", "generated") and bool(result.get("spec_path"))


class ResearchStep(Step):
    """Runs the `/implement` pipeline's `researching` state, the first real step. The
    Researcher's `research-spec` skill works out what the user asked for and either finds an
    existing spec or writes one, reporting the result in the `Spec Research` section. This step
    then records `spec_path` (and `parent_work_item`, when the Researcher found one), which
    every later step reads instead of searching. The working branch doesn't exist yet: the
    Researcher stages anything it writes, and `preparing_workspace` commits it.

    The step doesn't finish until there's a spec:
    - `status: needs_input`: the Researcher had nothing to work from. The step asks the user
      its question (`ask_user`), and the answer goes back to the Researcher.
    - A spec the Researcher wrote itself (`spec_needs_approval`): the step asks the user to
      approve it. An approval continues to `spec_ready`; anything else is feedback for another
      round.
    - An unusable result (unparseable, or no `spec_path`): the Researcher runs again, counting
      a consecutive failure so a stuck loop reaches the troubleshooter.

    The orchestration loop writes the user's replies to the `User Input` section; replies and
    the question they answer are appended to `Spec Feedback`."""

    handles = "researching"
    EVENT_NAME = "research"

    def __init__(self, ctx: "PipelineContext", context_path: Path) -> None:
        self._ctx = ctx
        self._context_path = context_path

    def get_actions(self) -> list[dict]:
        ctx = self._ctx
        if ctx.user_input:
            self._apply_user_input()

        if not ctx.spec_research:
            return [self._researcher_action()]

        result = parse_json_output(ctx.spec_research)
        if result.get("status") == "needs_input":
            ctx.spec_approval = "pending"
            return [self._input_question(result)]

        if not _research_is_complete(result):
            ctx.last_failure = (
                "The Researcher did not report a usable spec (no parseable status/spec_path):"
                f"\n\n{ctx.spec_research}"
            )
            ctx.spec_research = ""
            _handle_agent_failure(ctx)
            _check_and_trigger_troubleshooter(
                "consecutive_failures", CONSECUTIVE_FAILURES_THRESHOLD,
                ctx.consecutive_failures, ctx, self._context_path,
            )
            return [self._researcher_action()]

        if spec_needs_approval(result) and ctx.spec_approval != "approved":
            ctx.spec_approval = "pending"
            return [self._approval_question(result)]
        return []

    def handle_results(self) -> str:
        ctx = self._ctx
        result = parse_json_output(ctx.spec_research)
        if not _research_is_complete(result):
            raise RuntimeError("researching resolved without a usable Spec Research result")
        ctx.spec_path = result["spec_path"]
        ctx.spec_source = result.get("spec_source", "")
        parent = result.get("parent_work_item")
        if parent and not ctx.extra_frontmatter.get("parent_work_item"):
            ctx.extra_frontmatter["parent_work_item"] = parent
        _handle_agent_success(ctx)
        return "spec_ready"

    def _apply_user_input(self) -> None:
        """Consume the human's reply to the outstanding question, if there is one."""
        ctx = self._ctx
        answer = ctx.user_input.strip()
        ctx.user_input = ""
        if ctx.spec_approval != "pending":
            return

        result = parse_json_output(ctx.spec_research)
        asked_for_input = result.get("status") == "needs_input"
        if not asked_for_input and is_approval_reply(answer):
            ctx.spec_approval = "approved"
            return

        if result.get("spec_path"):
            # Tells the Researcher which already-generated spec to revise.
            ctx.spec_path = result["spec_path"]
        round_number = ctx.spec_feedback.count("### Feedback round ") + 1
        body = answer
        if asked_for_input:
            body = f"Researcher asked: {result.get('question', '').strip()}\n\nUser answered: {answer}"
        entry = f"### Feedback round {round_number}\n\n{body}"
        ctx.spec_feedback = (
            f"{ctx.spec_feedback.strip()}\n\n{entry}" if ctx.spec_feedback else entry
        )
        ctx.spec_research = ""
        ctx.spec_approval = ""

    def _researcher_action(self) -> dict:
        ctx = self._ctx
        verb = "revising the spec" if ctx.spec_feedback else "locating or writing the spec"
        return {
            "action": "spawn_agent",
            "message": f"Researcher is {verb} for {ctx.work_item_id}.",
            "agent": "dev-team:researcher",
            "skill": "research-spec",
            "context_file": str(self._context_path),
            "args": ctx.work_item_id,
            "read_sections": ["Invocation", "Spec Feedback"],
            "write_section": "Spec Research",
            "result_format": "located | generated | needs_input",
        }

    def _input_question(self, result: dict) -> dict:
        ctx = self._ctx
        question = result.get("question", "").strip() or (
            f"The Researcher couldn't tell what to build for {ctx.work_item_id}. "
            "What should this run implement?"
        )
        return {
            "action": "ask_user",
            "message": f"The Researcher needs more information for {ctx.work_item_id}.",
            "question": question,
            "context_file": str(self._context_path),
        }

    def _approval_question(self, result: dict) -> dict:
        ctx = self._ctx
        review = result.get("review_path") or result.get("spec_path", "")
        spec_file = Path(review)
        if not spec_file.is_absolute():
            spec_file = REPO_ROOT / spec_file
        summary = result.get("summary", "").strip()
        tasks = _task_count(result)
        split_note = (
            f"This spec splits the work into {tasks} tasks, but /implement builds one task per "
            "run. Consider stopping here and running `/write-dev-spec` on it to create work "
            "items, then `/implement up to <last task>`. Reply `approve` only if you want all "
            f"{tasks} tasks built in this one run.\n\n"
            if tasks > 1 else ""
        )
        question = (
            f"The Researcher wrote a spec for {ctx.work_item_id} "
            f"(from {result.get('spec_source', 'your request')}):\n{spec_file}\n\n"
            + (f"{summary}\n\n" if summary else "")
            + split_note
            + "Review it (you can edit the file in place). Reply `approve` to start planning, "
            "or describe the changes you want and the Researcher will revise it."
        )
        return {
            "action": "ask_user",
            "message": f"Waiting for approval of the generated spec for {ctx.work_item_id}.",
            "question": question,
            "context_file": str(self._context_path),
        }


class PrepareWorkspaceStep(Step):
    """Runs the `/implement` pipeline's `preparing_workspace` state, right after research. The
    Planner's `prepare-workspace` skill creates and checks out the working branch from what the
    Researcher recorded (`spec_path`, `parent_work_item`, the Invocation), then commits anything
    the Researcher staged: a generated spec, or the user's documentation edits. Its deliverable,
    the `Workspace Setup` section, marks the workspace as ready.

    A failure is reported by the worker itself (anything other than `successful`), which sends
    the orchestration loop to the troubleshooter. This step only ever sees success."""

    handles = "preparing_workspace"

    def __init__(self, ctx: "PipelineContext", context_path: Path) -> None:
        self._ctx = ctx
        self._context_path = context_path

    def get_actions(self) -> list[dict]:
        ctx = self._ctx
        if ctx.workspace_setup:
            return []
        return [{
            "action": "spawn_agent",
            "message": f"Planner is creating the working branch for {ctx.work_item_id}.",
            "agent": "dev-team:planner",
            "skill": "prepare-workspace",
            "context_file": str(self._context_path),
            "args": ctx.work_item_id,
            "read_sections": ["Invocation"],
            "write_section": "Workspace Setup",
            "result_format": "successful",
        }]

    def handle_results(self) -> str:
        _handle_agent_success(self._ctx)
        return "workspace_ready"


class PlanStep(Step):
    """Runs the `/implement` pipeline's `planning` state — turns a spec section into a task
    brief via the `dev-team:planner` agent's `plan-task` skill, restricted to the spec and the
    local codebase (no external research).

    `handle_results()` always returns `"ready"` today — there is no `research_needed` branch
    wired up yet; this is the fork point a future research loop would use."""

    handles = "planning"
    EVENT_NAME = "plan"

    _PENDING_KEY = "planning"

    def __init__(self, ctx: "PipelineContext", context_path: Path) -> None:
        self._ctx = ctx
        self._context_path = context_path

    def get_actions(self) -> list[dict]:
        ctx = self._ctx
        if ctx.brief:
            return []
        return [{
            "action": "spawn_agent",
            "message": f"Planner is planning work for {ctx.work_item_id}.",
            "agent": "dev-team:planner",
            "skill": "plan-task",
            "context_file": str(self._context_path),
            "args": f"{ctx.work_item_id} {ctx.spec_path}",
            "read_sections": [],
            "write_section": "Researcher Brief",
            "result_format": "success | failed",
        }]

    def handle_results(self) -> str:
        ctx = self._ctx
        if ctx.brief:
            _handle_agent_success(ctx)
            return "ready"
        _handle_agent_failure(ctx)
        _check_and_trigger_troubleshooter(
            "consecutive_failures", CONSECUTIVE_FAILURES_THRESHOLD,
            ctx.consecutive_failures, ctx, self._context_path,
        )
        return "ready"


class BuildStep(Step):
    handles = "building"
    EVENT_NAME = "implement"

    _PENDING_KEY = "implement"

    def __init__(self, ctx: "PipelineContext", context_path: Path) -> None:
        self._ctx = ctx
        self._context_path = context_path

    def get_actions(self) -> list[dict]:
        ctx = self._ctx
        if ctx.work_summaries:
            return []
        return [{
            "action": "spawn_agent",
            "message": "Task brief is ready. Hacker is now building.",
            "agent": "dev-team:hacker",
            "skill": "implement-task",
            "args": ctx.work_item_id,
            "context_file": str(self._context_path),
            "read_sections": ["Researcher Brief"],
            "write_section": "Implementation Summary",
            "result_format": "success | failed",
        }]

    def handle_results(self) -> str:
        ctx = self._ctx
        if ctx.work_summaries:
            _handle_agent_success(ctx)
            return "build_done"
        _handle_agent_failure(ctx)
        _check_and_trigger_troubleshooter(
            "consecutive_failures", CONSECUTIVE_FAILURES_THRESHOLD,
            ctx.consecutive_failures, ctx, self._context_path,
        )
        return "build_done"


class RefactorStep(Step):
    handles = "refactoring"
    EVENT_NAME = "refactor"

    _PENDING_KEY = "refactor"

    def __init__(self, ctx: "PipelineContext", context_path: Path) -> None:
        self._ctx = ctx
        self._context_path = context_path

    def get_actions(self) -> list[dict]:
        ctx = self._ctx
        if ctx.refactor_summary:
            return []
        read_sections = ["Researcher Brief", "Implementation Summary"]
        for i in range(1, len(ctx.work_summaries)):
            read_sections.append(f"Fix {i}")
        return [{
            "action": "spawn_agent",
            "message": "Code is working. Developer is applying design and coding conventions.",
            "agent": "dev-team:developer",
            "skill": "refactor-task",
            "args": ctx.work_item_id,
            "context_file": str(self._context_path),
            "read_sections": read_sections,
            "write_section": "Refactor Summary",
            "result_format": "success | failed",
        }]

    def handle_results(self) -> str:
        ctx = self._ctx
        if ctx.refactor_summary:
            _handle_agent_success(ctx)
            return "refactor_done"
        _handle_agent_failure(ctx)
        _check_and_trigger_troubleshooter(
            "consecutive_failures", CONSECUTIVE_FAILURES_THRESHOLD,
            ctx.consecutive_failures, ctx, self._context_path,
        )
        return "refactor_done"


class ValidateStep(Step):
    handles = "validating"
    EVENT_NAME = "validate"

    _PENDING_KEY = "validate"

    def __init__(self, ctx: "PipelineContext", context_path: Path, log_dir: Path) -> None:
        self._ctx = ctx
        self._context_path = context_path
        self._log_dir = log_dir

    def get_actions(self) -> list[dict]:
        ctx = self._ctx
        if ctx.validate_result:
            return []
        validate_command = _resolve_validation_script(_project_configuration(ctx), REPO_ROOT)
        if validate_command is None:
            ctx.validate_result = "Succeeded (no validation script configured for this project)"
            return []
        self._log_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
        log_path = self._log_dir / f"{ctx.work_item_id}-validate-{timestamp}.log"
        ctx.build_log = str(log_path)
        return [{
            "action": "run_script",
            "message": "Running build and test validation.",
            "command": validate_command,
            "log_file": str(log_path),
            "write_section": "Validate Result",
            "result_format": "success | failed",
        }]

    def handle_results(self) -> str:
        ctx = self._ctx
        if ctx.validate_result:
            result = ctx.validate_result.strip()
            ctx.validate_result = ""
            ctx.pending_agent = ""
            if result.startswith("Succeeded"):
                ctx.last_failure = ""
                if "(no validation script configured for this project)" in result:
                    _commit_and_push(ctx.work_item_id)
                return "clean"
            ctx.last_failure = (
                f"Build or test failures.\n\n"
                f"Full log (read this for details): {ctx.build_log}"
            )
            return "build_failed"
        # Script-runner ran but wrote nothing
        _handle_agent_failure(ctx)
        _check_and_trigger_troubleshooter(
            "consecutive_failures", CONSECUTIVE_FAILURES_THRESHOLD,
            ctx.consecutive_failures, ctx, self._context_path,
        )
        return "build_failed"


class CreatePrStep(Step):
    handles = "creating_pr"
    EVENT_NAME = "create-pr"

    def __init__(self, ctx: "PipelineContext", context_path: Path) -> None:
        self._ctx = ctx
        self._context_path = context_path
        self._pr_url_section_cache: str | None = None

    def _read_pr_url_section(self) -> str:
        if self._pr_url_section_cache is None:
            text = self._context_path.read_text(encoding="utf-8")
            _, body = _parse_frontmatter(text)
            sections = _parse_sections(body)
            self._pr_url_section_cache = sections.get("PR URL", "")
        return self._pr_url_section_cache

    def get_actions(self) -> list[dict]:
        ctx = self._ctx
        if ctx.pr_url:
            # Recovery re-entry — PR already created
            return []
        if self._read_pr_url_section():
            # The agent already wrote the "PR URL" section on this re-entry (merged onto
            # disk by merge_pending_deliverables() before this invocation, but never
            # threaded through ctx.pr_url until handle_results() parses it below) —
            # don't re-dispatch the agent a second time. Returning [] here lets
            # _do_get_actions_and_exit() fall through to handle_results() in this same
            # invocation instead of exiting with a duplicate spawn_agent action.
            return []
        read_sections = ["Researcher Brief", "Implementation Summary"]
        for i in range(1, len(ctx.work_summaries)):
            read_sections.append(f"Fix {i}")
        if ctx.refactor_summary:
            read_sections.append("Refactor Summary")
        return [{
            "action": "spawn_agent",
            "message": "Implementation complete. Hacker is creating a pull request.",
            "agent": "dev-team:hacker",
            "skill": "create-pr-from-context",
            "args": ctx.work_item_id,
            "context_file": str(self._context_path),
            "read_sections": read_sections,
            "write_section": "PR URL",
            "result_format": "success | failed",
        }]

    def handle_results(self) -> str:
        ctx = self._ctx
        if ctx.pr_url:
            # Inline path: already had pr_url
            _handle_agent_success(ctx)
            return "pr_created"
        # Extract pr_url from the JSON the skill wrote to the PR URL section
        pr_url_section = self._read_pr_url_section()
        if pr_url_section:
            pr_url = parse_json_output(pr_url_section).get("pr_url", "")
            if pr_url:
                ctx.pr_url = pr_url
                _handle_agent_success(ctx)
                ctx.save(self._context_path)
                return "pr_created"
        _handle_agent_failure(ctx)
        _check_and_trigger_troubleshooter(
            "consecutive_failures", CONSECUTIVE_FAILURES_THRESHOLD,
            ctx.consecutive_failures, ctx, self._context_path,
        )
        return "pr_created"


class ReviewStep(Step):
    handles = "reviewing"
    EVENT_NAME = "review"

    def __init__(self, ctx: "PipelineContext", context_path: Path) -> None:
        self._ctx = ctx
        self._context_path = context_path

    def get_actions(self) -> list[dict]:
        ctx = self._ctx
        if ctx.review_notes:
            return []
        return [{
            "action": "spawn_agent",
            "message": "Pull request created. Reviewer is reviewing the changes.",
            "agent": "dev-team:reviewer",
            "skill": "dev-team:reviewing-a-pr",
            "context_file": str(self._context_path),
            "read_sections": ["Researcher Brief"],
            "write_section": "Review Notes",
            "result_format": "success | failed",
        }]

    def handle_results(self) -> str:
        ctx = self._ctx
        if ctx.review_notes:
            _handle_agent_success(ctx)
            status = _parse_approval_status(ctx.review_notes)
            return status
        _handle_agent_failure(ctx)
        _check_and_trigger_troubleshooter(
            "consecutive_failures", CONSECUTIVE_FAILURES_THRESHOLD,
            ctx.consecutive_failures, ctx, self._context_path,
        )
        return "changes_requested"


class ParallelSteps(Step):
    """Composite step that dispatches multiple child steps in parallel.

    get_actions() concatenates all children's actions into a single flat list.
    handle_results() calls each child's handle_results() and passes the resulting
    monikers to combine_results().
    """

    def __init__(self, steps: list["Step"]) -> None:
        self._steps = steps

    def get_actions(self) -> list[dict]:
        all_actions: list[dict] = []
        for step in self._steps:
            actions = step.get_actions()
            all_actions.extend(actions)
        return all_actions

    def handle_results(self) -> str:
        child_monikers: list[str] = []
        for step in self._steps:
            moniker = step.handle_results()
            child_monikers.append(moniker)
        return self.combine_results(child_monikers)

    @abstractmethod
    def combine_results(self, child_monikers: list[str]) -> str:
        """Combine child monikers into a single trigger for the state machine."""
        ...


class ReviewerReadinessCheckStep(Step):
    """Wraps the review-readiness-check spawn for use inside ParallelSteps."""

    def __init__(self, ctx: "PipelineContext", context_path: Path) -> None:
        self._ctx = ctx
        self._context_path = context_path

    def get_actions(self) -> list[dict]:
        if self._ctx.readiness_check_review:
            return []
        return [{
            "action": "spawn_agent",
            "agent": "dev-team:reviewer",
            "skill": "review-readiness-check",
            "args": self._ctx.work_item_id,
            "context_file": str(self._context_path),
            "read_sections": ["Researcher Brief"],
            "write_section": "Readiness Check Review",
            "result_format": "success | failed",
        }]

    def handle_results(self) -> str:
        ctx = self._ctx
        if ctx.readiness_check_review:
            _handle_agent_success(ctx)
            return _parse_approval_status(ctx.readiness_check_review)
        _handle_agent_failure(ctx)
        _check_and_trigger_troubleshooter(
            "consecutive_failures", CONSECUTIVE_FAILURES_THRESHOLD,
            ctx.consecutive_failures, ctx, self._context_path,
        )
        return "changes_requested"


class BuildValidationStep(Step):
    """Wraps the wait-pr-checks run_script for use inside ParallelSteps."""

    def __init__(self, ctx: "PipelineContext", context_path: Path, log_dir: Path) -> None:
        self._ctx = ctx
        self._context_path = context_path
        self._log_dir = log_dir

    def get_actions(self) -> list[dict]:
        ctx = self._ctx
        if ctx.readiness_check_build_result:
            return []
        self._log_dir.mkdir(parents=True, exist_ok=True)
        timestamp = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
        log_path = self._log_dir / f"{ctx.work_item_id}-readiness-check-{timestamp}.log"
        ctx.build_log = str(log_path)
        scripts_dir = Path(__file__).parent
        wait_script = scripts_dir / "wait_pr_checks.py"
        command = f'{sys.executable} "{wait_script}" "{ctx.pr_url}"'
        return [{
            "action": "run_script",
            "command": command,
            "log_file": str(log_path),
            "write_section": "Readiness Check Build Result",
            "result_format": "success | failed",
        }]

    def handle_results(self) -> str:
        ctx = self._ctx
        if ctx.readiness_check_build_result:
            _handle_agent_success(ctx)
            status = parse_json_output(ctx.readiness_check_build_result).get("status", "")
            return "approved" if status == "passed" else "failed"
        _handle_agent_failure(ctx)
        _check_and_trigger_troubleshooter(
            "consecutive_failures", CONSECUTIVE_FAILURES_THRESHOLD,
            ctx.consecutive_failures, ctx, self._context_path,
        )
        return "failed"


class ReadinessCheckStep(ParallelSteps):
    """Runs the three readiness checks in parallel, then resolves to `"approved"` or
    `"changes_requested"`. Carries `EVENT_NAME = "signoff"` directly (rather than a
    downstream near-no-op hand-off step) — `dev_team.py` already knows exactly when this
    resolves, so a project's `before-signoff`/`after-signoff-approved` instructions (e.g.
    promoting the PR, requesting review) hang directly off this step's own trigger.
    `EVENT_NAME` (and the hook-config keys derived from it) intentionally keeps the old
    `signoff` name even though `handles` was renamed to `readiness_check` — the same
    display-name/hook-identifier split `BuildStep` uses, so an existing project's own
    `before-signoff`/`after-signoff-*` config keeps firing unchanged."""

    handles = "readiness_check"
    EVENT_NAME = "signoff"

    def __init__(self, ctx: "PipelineContext", context_path: Path, log_dir: Path) -> None:
        self._ctx = ctx
        self._context_path = context_path
        self._log_dir = log_dir
        super().__init__([
            ReviewerReadinessCheckStep(ctx, context_path),
            BuildValidationStep(ctx, context_path, log_dir),
        ])

    def get_actions(self) -> list[dict]:
        ctx = self._ctx
        # Push first so the reviewer can see the latest commits.
        _commit_and_push(ctx.work_item_id)
        return super().get_actions()

    def handle_results(self) -> str:
        ctx = self._ctx
        trigger = super().handle_results()

        # Build the failure summary for downstream steps
        failures: list[str] = []
        build_status = parse_json_output(ctx.readiness_check_build_result).get("status", "")
        if build_status != "passed":
            if ctx.readiness_check_build_result:
                failures.append(
                    f"Build/test validation failed. Log: {ctx.build_log}\n"
                    f"Script result: {ctx.readiness_check_build_result.strip()}"
                )
        if _parse_approval_status(ctx.readiness_check_review) != "approved":
            if ctx.readiness_check_review:
                failures.append(f"Reviewer readiness check:\n{ctx.readiness_check_review}")
        if not _researcher_validated(ctx.readiness_check_research):
            if ctx.readiness_check_research:
                failures.append(f"Research validation:\n{ctx.readiness_check_research}")

        # Reset sub-step sections for the next readiness-check cycle
        ctx.readiness_check_review = ""
        ctx.readiness_check_research = ""
        ctx.readiness_check_build_result = ""
        ctx.pending_agent = ""

        if failures or trigger != "approved":
            ctx.review_notes = "\n\n---\n\n".join(failures) if failures else "Readiness check failed."
            ctx.last_failure = ctx.review_notes
            return "changes_requested"

        ctx.last_failure = ""
        return "approved"

    def combine_results(self, child_monikers: list[str]) -> str:
        """Readiness check: 'failed' > 'changes_requested' > 'approved'."""
        if "failed" in child_monikers:
            return "failed"
        if "changes_requested" in child_monikers:
            return "changes_requested"
        return "approved"


class FixStep(Step):
    handles = "fixing"
    EVENT_NAME = "fix"

    def __init__(self, ctx: "PipelineContext", context_path: Path) -> None:
        self._ctx = ctx
        self._context_path = context_path

    def get_actions(self) -> list[dict]:
        ctx = self._ctx
        completed = 1 + ctx.fix_iteration + ctx.review_fix_iteration
        if len(ctx.work_summaries) > completed:
            return []
        if ctx.fix_iteration >= MAX_FIX_ITERATIONS:
            return []
        write_section = f"Fix {completed}"
        read_sections = ["Researcher Brief", "Last Failure"]
        if ctx.work_summaries:
            read_sections.append("Implementation Summary")
        for i in range(1, len(ctx.work_summaries)):
            read_sections.append(f"Fix {i}")
        if ctx.refactor_summary:
            read_sections.append("Refactor Summary")
        return [{
            "action": "spawn_agent",
            "message": (
                f"Build or tests failed. Developer is fixing "
                f"(iteration {ctx.fix_iteration + 1} of {MAX_FIX_ITERATIONS})."
            ),
            "agent": "dev-team:developer",
            "skill": "fix-draft",
            "args": ctx.work_item_id,
            "context_file": str(self._context_path),
            "read_sections": read_sections,
            "write_section": write_section,
            "result_format": "success | failed",
        }]

    def handle_results(self) -> str:
        ctx = self._ctx
        completed = 1 + ctx.fix_iteration + ctx.review_fix_iteration
        if len(ctx.work_summaries) > completed:
            _handle_agent_success(ctx)
            ctx.fix_iteration += 1
            return "fix_done"
        if ctx.fix_iteration >= MAX_FIX_ITERATIONS:
            print(
                f"Error: still failing after {MAX_FIX_ITERATIONS} fix iterations. "
                f"Manual intervention needed.",
                file=sys.stderr,
            )
            return "max_retries"
        _handle_agent_failure(ctx)
        _check_and_trigger_troubleshooter(
            "consecutive_failures", CONSECUTIVE_FAILURES_THRESHOLD,
            ctx.consecutive_failures, ctx, self._context_path,
        )
        return "fix_done"


class FixPrStep(Step):
    handles = "fixing_pr"
    EVENT_NAME = "fix"

    def __init__(self, ctx: "PipelineContext", context_path: Path) -> None:
        self._ctx = ctx
        self._context_path = context_path

    def get_actions(self) -> list[dict]:
        ctx = self._ctx
        completed = 1 + ctx.fix_iteration + ctx.review_fix_iteration
        if len(ctx.work_summaries) > completed:
            return []
        if ctx.review_fix_iteration >= MAX_REVIEW_FIX_ITERATIONS:
            return []
        write_section = f"Fix {completed}"
        read_sections = ["Researcher Brief", "Review Notes", "Implementation Summary"]
        for i in range(1, len(ctx.work_summaries)):
            read_sections.append(f"Fix {i}")
        # When a PR exists, include failing GitHub Actions check output
        if ctx.pr_url:
            pr_checks_output = _get_failing_pr_checks(ctx.pr_url)
            if pr_checks_output:
                ctx.last_failure = (
                    f"{ctx.review_notes}\n\n"
                    f"Failing GitHub Actions checks:\n```\n{pr_checks_output}\n```"
                )
        return [{
            "action": "spawn_agent",
            "message": (
                f"Review requested changes. Developer is addressing review comments "
                f"(iteration {ctx.review_fix_iteration + 1} of {MAX_REVIEW_FIX_ITERATIONS})."
            ),
            "agent": "dev-team:developer",
            "skill": "fix-pr",
            "args": ctx.work_item_id,
            "context_file": str(self._context_path),
            "read_sections": read_sections,
            "write_section": write_section,
            "result_format": "success | failed",
        }]

    def handle_results(self) -> str:
        ctx = self._ctx
        completed = 1 + ctx.fix_iteration + ctx.review_fix_iteration
        if len(ctx.work_summaries) > completed:
            _handle_agent_success(ctx)
            ctx.review_fix_iteration += 1
            ctx.review_notes = ""  # ensure ReviewStep re-runs reviewer on next cycle
            return "fix_done"
        if ctx.review_fix_iteration >= MAX_REVIEW_FIX_ITERATIONS:
            print(
                f"Error: still failing review after {MAX_REVIEW_FIX_ITERATIONS} "
                f"review fix iterations. Manual intervention needed.",
                file=sys.stderr,
            )
            return "max_retries"
        _handle_agent_failure(ctx)
        _check_and_trigger_troubleshooter(
            "consecutive_failures", CONSECUTIVE_FAILURES_THRESHOLD,
            ctx.consecutive_failures, ctx, self._context_path,
        )
        return "fix_done"


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

class DevTeamPipeline:
    """Drives the dev-team state machine from init (or a resumed state) to done."""

    def __init__(
        self,
        ctx: PipelineContext,
        context_path: Path,
        log_dir: Path,
        workflow: WorkflowDefinition,
    ) -> None:
        self.ctx = ctx
        self.context_path = context_path
        self.log_dir = log_dir
        self.workflow = workflow
        self.machine = StateMachine(workflow.transitions, initial=ctx.state)
        self.step_handlers: dict[str, Step] = {
            "researching": ResearchStep(ctx, context_path),
            "preparing_workspace": PrepareWorkspaceStep(ctx, context_path),
            "planning": PlanStep(ctx, context_path),
            "building": BuildStep(ctx, context_path),
            "refactoring": RefactorStep(ctx, context_path),
            "validating": ValidateStep(ctx, context_path, log_dir),
            "fixing": FixStep(ctx, context_path),
            "creating_pr": CreatePrStep(ctx, context_path),
            "reviewing": ReviewStep(ctx, context_path),
            "readiness_check": ReadinessCheckStep(ctx, context_path, log_dir),
            "fixing_pr": FixPrStep(ctx, context_path),
        }

    def _dispatch_step(self, step: Step) -> str:
        """Dispatch a step: get actions, exit if non-empty, else return trigger inline."""
        return self._do_get_actions_and_exit(step)

    def _do_get_actions_and_exit(self, step: Step) -> str:
        """Gate a step's dispatch through before-hook / main action / after-hook phases.

        For a step with no EVENT_NAME, this is exactly get_actions()-then-handle_results(),
        unchanged. For a step with EVENT_NAME set, before returning a trigger to run() it also
        resolves and dispatches this project's configured before-<event>/after-<event>-<trigger>
        instructions (if any) as their own "hooks" action — a step this function may be
        re-entered for multiple times, tracked via ctx.hook_phase, before the real trigger is
        ever returned. The orchestration loop is synchronous (dispatch an action, await its
        result, re-invoke this script), so by the time this function sees hook_phase == "before"
        or "after" again, that hook dispatch has already finished — nothing about its outcome is
        inspected here; a failed hook surfaces through the orchestrator's own per-item result
        logging, the same as any other failed dispatch item.

        ctx.hook_phase == "" is reserved for "before-hooks haven't been resolved for this step
        yet" — the one signal the top-of-function check uses to decide whether to dispatch them.
        Once a before-hook has actually been dispatched and completes, this must NOT go back to
        "" — the main action's own get_actions()/handle_results() cycle can legitimately take
        several more re-entries of this function to resolve (e.g. a spawned agent needing a
        retry), and resetting to "" here would make the very next re-entry misread "" as "fresh
        step, haven't dispatched before-hooks yet" and re-dispatch them a second time before the
        main action ever gets a chance to complete. Instead it moves to the intermediate "main"
        phase, which the after-hook check below also treats as "ready" (alongside "" itself, for
        steps whose before-hooks were never configured), so a step whose main action takes
        multiple re-entries to resolve never re-fires either hook.
        """
        ctx = self.ctx
        event_name = getattr(step, "EVENT_NAME", None)
        config = _project_configuration(ctx) if event_name else None

        if event_name:
            if ctx.hook_phase == "":
                before = _resolve_hook_map(config, f"before-{event_name}")
                if before:
                    ctx.hook_phase = "before"
                    ctx.save(self.context_path)
                    exit_with_actions([{
                        "action": "hooks",
                        "message": f"Running before-{event_name} instructions.",
                        "instructions": list(before.values()),
                        "context_file": str(self.context_path),
                    }])
            elif ctx.hook_phase == "before":
                ctx.hook_phase = "main"
                ctx.save(self.context_path)

        if not ctx.pending_trigger:
            # Only call get_actions() while the trigger hasn't been computed yet. Once
            # pending_trigger is set, handle_results() already consumed the step's own
            # "is my data here yet" signal (e.g. ctx.validate_result) — calling get_actions()
            # again during an after-hook resumption would misread that consumed signal as
            # "no result yet" and re-dispatch the main action a second time.
            actions = step.get_actions()
            if actions:
                self.ctx.pending_agent = _step_pending_key(step)
                self.ctx.save(self.context_path)
                exit_with_actions(actions)

        if not event_name:
            # Inline step, no hooks apply.
            return step.handle_results()

        if ctx.pending_trigger:
            trigger = ctx.pending_trigger
        else:
            trigger = step.handle_results()
            ctx.pending_trigger = trigger
            ctx.save(self.context_path)

        if ctx.hook_phase in ("", "main"):
            after = _resolve_hook_map(config, f"after-{event_name}-{trigger}")
            after_unconditional = _resolve_hook_map(config, f"after-{event_name}")
            merged = {**after, **after_unconditional}
            if merged:
                ctx.hook_phase = "after"
                ctx.save(self.context_path)
                exit_with_actions([{
                    "action": "hooks",
                    "message": f"Running after-{event_name} instructions.",
                    "instructions": list(merged.values()),
                    "context_file": str(self.context_path),
                }])
            elif ctx.hook_phase == "main":
                # No after-hooks configured: clear the "main" marker now, rather than let it
                # leak into the next step (a different EVENT_NAME) and be mistaken there for
                # "before-hooks already handled" when they never were for that step.
                ctx.hook_phase = ""
                ctx.save(self.context_path)
        elif ctx.hook_phase == "after":
            ctx.hook_phase = ""
            ctx.save(self.context_path)

        ctx.pending_trigger = ""
        return trigger

    def run(self) -> None:
        if self.machine.state == self.workflow.initial_state:
            boot_trigger = next(iter(self.workflow.transitions[self.workflow.initial_state]))
            self.machine.transition(boot_trigger)
            self.ctx.state = self.machine.state
            self.ctx.save(self.context_path)

        while self.machine.state not in self.workflow.terminal_states:
            step = self.step_handlers.get(self.machine.state)
            if step is None:
                # Unknown state — trigger troubleshooter
                self.ctx.save(self.context_path)
                exit_with_actions([{
                    "action": "spawn_agent",
                    "message": "Pipeline entered an unknown state. Troubleshooter is intervening.",
                    "skill": "troubleshooter",
                    "trigger": "unknown_state",
                    "context_file": str(self.context_path),
                    "cycle_count": 0,
                }])

            current_state = self.machine.state
            trigger = self._dispatch_step(step)

            _apply_counter_updates(self.ctx, current_state, trigger)

            self.machine.transition(trigger)
            self.ctx.state = self.machine.state
            self.ctx.save(self.context_path)

            # Check trigger-based troubleshooter conditions — only once the transition above has
            # had its chance to run, and skipped entirely once we've already reached a terminal
            # state on our own (e.g. fixing_pr's own max_retries -> failed) — that's already a
            # clear, self-explanatory outcome reported via the normal "done"/failed descriptor
            # below; escalating to a troubleshooter on top of it would be a redundant, confusing
            # second signal for the same thing.
            #
            # There used to be an equivalent readiness_check_cycle_count-based "signoff_deadlock"
            # check here (#205/#201's fix attempt) — removed entirely (not just
            # re-threshold/re-ordered) after discovering no placement of it is actually correct
            # for this workflow's shape: every changes_requested from readiness_check routes
            # unconditionally to fixing_pr, which already has its own complete, correctly-ordered
            # max_retries -> failed path. Any readiness_check_cycle_count check placed after the
            # transition into fixing_pr — regardless of threshold — still runs before fixing_pr's
            # own step ever gets a turn through this same loop whenever readiness_check itself
            # resolved inline (a normal recovery re-entry), so it
            # preempts fixing_pr's own legitimate resolution exactly like the original bug, just at
            # a shifted cycle count. fixing_pr's own path already reaches a terminal, reported
            # outcome on its own; nothing here needs to duplicate or race it.
            if self.machine.state not in self.workflow.terminal_states:
                if self.ctx.review_cycle_count >= REVIEW_LOOP_THRESHOLD:
                    exit_with_actions([_troubleshooter_descriptor(
                        "review_loop", self.context_path, self.ctx
                    )])

        if self.machine.state == "done":
            exit_with_actions([{
                "action": "done",
                "result": "success",
                "reason": f"Pipeline completed for {self.ctx.work_item_id}",
            }])
        else:
            exit_with_actions([{
                "action": "done",
                "result": "failed",
                "reason": f"Pipeline ended in state '{self.machine.state}' for {self.ctx.work_item_id}",
            }])


def _step_pending_key(step: Step) -> str:
    """Return the pending_agent key for a step, falling back to handles."""
    if hasattr(step, "_PENDING_KEY"):
        return step._PENDING_KEY  # type: ignore[attr-defined]
    if hasattr(step, "handles"):
        return step.handles
    return ""


# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------

def _find_repo_root() -> Path:
    """Walk up from cwd until a directory containing .claude/ or a .git file or directory is found."""
    current = Path(os.getcwd()).resolve()
    while True:
        if (current / ".claude").is_dir() or (current / ".git").exists():
            return current
        parent = current.parent
        if parent == current:
            raise RuntimeError(
                f"Could not locate repo root: no .claude/ or .git file or directory found "
                f"in any ancestor of {Path(os.getcwd()).resolve()}"
            )
        current = parent


REPO_ROOT = _find_repo_root()


def _parse_frontmatter(text: str) -> tuple[dict, str]:
    """Split YAML frontmatter from body. Returns (metadata_dict, body)."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, text

    end = None
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            end = i
            break

    if end is None:
        return {}, text

    frontmatter_lines = lines[1:end]
    body = "\n".join(lines[end + 1:]).lstrip("\n")

    metadata: dict = {}
    i = 0
    while i < len(frontmatter_lines):
        line = frontmatter_lines[i]
        if ":" in line and not line.startswith(" ") and not line.startswith("-"):
            key, _, value = line.partition(":")
            key = key.strip()
            value = value.strip()
            if not value:
                items: list[str] = []
                j = i + 1
                while j < len(frontmatter_lines):
                    item_line = frontmatter_lines[j].strip()
                    if item_line.startswith("- "):
                        items.append(item_line[2:].strip())
                        j += 1
                    else:
                        break
                if items:
                    metadata[key] = items
                    i = j
                    continue
            metadata[key] = value
        i += 1

    return metadata, body




def find_spec_file(work_item_id: str) -> Path:
    """Find the unique _spec_*.md file that contains the work item ID.

    Used by concurrent-orchestrate's scheduler to find an epic's task list. The /implement
    pipeline itself no longer calls this — its `researching` state (research-spec) owns
    locating a task's spec."""
    candidates = [
        p
        for p in REPO_ROOT.rglob("_spec_*.md")
        if ".git" not in p.parts
    ]

    matches = [
        p for p in candidates
        if work_item_id in p.read_text(encoding="utf-8")
    ]

    if not matches:
        print(
            f"Error: no _spec_*.md file found containing '{work_item_id}'.\n"
            f"Verify the task key is correct and you are on the right branch.",
            file=sys.stderr,
        )
        sys.exit(1)

    if len(matches) > 1:
        paths = "\n  ".join(str(m.relative_to(REPO_ROOT)) for m in matches)
        print(
            f"Error: multiple spec files found containing '{work_item_id}' — "
            f"cannot determine which to use:\n  {paths}\n"
            f"Resolve the ambiguity (e.g. deduplicate the task key) and retry.",
            file=sys.stderr,
        )
        sys.exit(1)

    return matches[0]


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        prog="dev_team.py",
        description="dev-team pipeline step machine",
    )
    parser.add_argument("work_item_id", metavar="work-item-id",
                        help="Work item ID (e.g. ADR-172 or Issue-444)")
    parser.add_argument("--workflow", metavar="path", default=None,
                        help="Path to a Mermaid stateDiagram-v2 workflow file")
    parser.add_argument("--plugin-root", metavar="path", default=None,
                        help="Plugin installation root (agents/ and commands/ resolved here)")
    parser.add_argument("--context-file", metavar="path", default=None,
                        help="Path to the pipeline context file (computed by dev-team.md)")
    parser.add_argument("--print-context-path", metavar="repo-slug", default=None,
                        help="Print the context file path for the given repo slug and exit")
    parser.add_argument(
        "--resume", nargs="?", const="__auto__", default=None, metavar="state",
        help="Resume from a prior terminal 'failed' state after a manual fix outside the "
             "pipeline: resets every fix/readiness-check retry counter to 0 and re-enters at "
             "<state>. With no <state>, the target is chosen automatically from which retry loop "
             "actually exhausted its budget ('readiness_check' if a PR already exists, "
             "'validating' if the failure happened before one was ever created). Never valid "
             "when the prior run ended in 'done'.",
    )
    args = parser.parse_args()

    # --print-context-path mode: compute and print the context file path, then exit.
    if args.print_context_path is not None:
        print(compute_context_path(args.work_item_id, args.print_context_path), flush=True)
        sys.exit(0)

    # Normal pipeline mode requires --workflow and --context-file.
    if not args.workflow:
        parser.error("--workflow is required")
    if not args.context_file:
        parser.error("--context-file is required")

    work_item_id = args.work_item_id
    workflow_path = Path(args.workflow)
    if not workflow_path.is_absolute():
        workflow_path = REPO_ROOT / workflow_path

    try:
        workflow = parse_workflow(workflow_path)
    except (FileNotFoundError, ValueError) as e:
        print(f"Error loading workflow: {e}", file=sys.stderr)
        sys.exit(1)

    context_path = Path(args.context_file)
    log_dir = context_path.parent / "logs"

    merge_pending_deliverables(context_path, work_item_id)

    if context_path.exists():
        ctx = PipelineContext.load(context_path)
        if ctx.state in workflow.terminal_states:
            if args.resume is not None:
                resume_state = (
                    default_resume_state(ctx) if args.resume == "__auto__" else args.resume
                )
                try:
                    resume_from_terminal_state(ctx, workflow, resume_state)
                except ResumeError as e:
                    print(f"Error: {e}", file=sys.stderr)
                    sys.exit(1)
                print(
                    f"Resuming {work_item_id} from terminal state via --resume: "
                    f"retry counters reset, re-entering at '{ctx.state}'.", flush=True,
                )
                ctx.save(context_path)
            else:
                print(f"Previous run ended with state '{ctx.state}'.")
                print(
                    f"Delete {context_path} to run again from scratch, or pass "
                    f"--resume[=<state>] to retry after a manual fix instead (never valid from "
                    f"the terminal 'done' state)."
                )
                exit_with_actions([{
                    "action": "done",
                    "result": "success" if ctx.state == "done" else "failed",
                    "reason": f"Pipeline previously ended in state '{ctx.state}'",
                }])
        else:
            print(f"Resuming {work_item_id} from state '{ctx.state}'...", flush=True)
    else:
        print(
            f"Error: context file {context_path} does not exist. The orchestrator "
            f"(workflow-orchestrate's own 'ensure the context file exists' step) must create it, "
            f"with its Project Configuration section, before this script ever runs.",
            file=sys.stderr,
        )
        sys.exit(1)

    DevTeamPipeline(ctx, context_path, log_dir, workflow).run()


if __name__ == "__main__":
    main()
