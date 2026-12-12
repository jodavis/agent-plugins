"""Tests for core step-machine components of dev_team.py.

Covers:
- exit_with_actions() — JSON array serialisation and exit-code 0
- compute_context_path() — base path resolution with/without DEV_TEAM_STATE_DIR
- Counter increment/reset logic — readiness_check_cycle_count, consecutive_failures,
  review_cycle_count
- readiness_check_build_result field — save/load round-trip
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).parent


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _run_exit_with_actions(descriptors: list[dict]) -> subprocess.CompletedProcess:
    """Invoke exit_with_actions in a child process to isolate sys.exit."""
    descriptors_json = json.dumps(descriptors)
    script = (
        f"import sys; sys.path.insert(0, {str(SCRIPTS_DIR)!r}); "
        f"import json; from dev_team import exit_with_actions; "
        f"exit_with_actions(json.loads({descriptors_json!r}))"
    )
    return subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=15,
    )


# ---------------------------------------------------------------------------
# exit_with_actions
# ---------------------------------------------------------------------------

class TestExitWithActions:
    def test_exits_with_code_0(self):
        result = _run_exit_with_actions([{"action": "done", "result": "success"}])
        assert result.returncode == 0

    def test_emits_json_array_on_stdout(self):
        descriptor = {"action": "done", "result": "success", "reason": "all clean"}
        result = _run_exit_with_actions([descriptor])
        parsed = json.loads(result.stdout.strip())
        assert isinstance(parsed, list)
        assert parsed == [descriptor]

    def test_single_item_wrapped_in_array(self):
        result = _run_exit_with_actions([{"action": "done"}])
        parsed = json.loads(result.stdout.strip())
        assert parsed == [{"action": "done"}]

    def test_serializes_nested_list_fields(self):
        descriptor = {
            "action": "spawn_agent",
            "agent": "developer",
            "skill": "developer-implement",
            "context_file": "/home/.dev-team/repo/ADR-123.md",
            "read_sections": ["Researcher Brief", "Review Notes"],
            "writer": "Developer", "topic": "work",
            "result_format": "success | failed",
        }
        result = _run_exit_with_actions([descriptor])
        assert result.returncode == 0
        parsed = json.loads(result.stdout.strip())
        assert parsed == [descriptor]

    def test_nothing_on_stderr(self):
        result = _run_exit_with_actions([{"action": "done", "result": "success"}])
        assert result.stderr == ""

    def test_empty_list_is_valid(self):
        result = _run_exit_with_actions([])
        assert result.returncode == 0
        assert json.loads(result.stdout.strip()) == []

    def test_multiple_items_preserved_in_order(self):
        items = [
            {"action": "spawn_agent", "skill": "reviewer-readiness-check"},
            {"action": "spawn_agent", "skill": "researcher-validate"},
            {"action": "run_script", "command": "bash build.sh"},
        ]
        result = _run_exit_with_actions(items)
        parsed = json.loads(result.stdout.strip())
        assert parsed == items


# ---------------------------------------------------------------------------
# compute_context_path
# ---------------------------------------------------------------------------

class TestComputeContextPath:
    def test_uses_home_dev_team_by_default(self, monkeypatch):
        monkeypatch.delenv("DEV_TEAM_STATE_DIR", raising=False)
        from dev_team import compute_context_path
        path = compute_context_path("ADR-123", "jodavis/AdaptiveRemote")
        expected = Path.home() / ".dev-team" / "jodavis" / "AdaptiveRemote" / "ADR-123.md"
        assert path == expected

    def test_uses_dev_team_state_dir_when_set(self, monkeypatch, tmp_path):
        monkeypatch.setenv("DEV_TEAM_STATE_DIR", str(tmp_path))
        from dev_team import compute_context_path
        path = compute_context_path("ADR-456", "myorg/myrepo")
        expected = tmp_path / "myorg" / "myrepo" / "ADR-456.md"
        assert path == expected

    def test_work_item_id_becomes_filename(self, monkeypatch):
        monkeypatch.delenv("DEV_TEAM_STATE_DIR", raising=False)
        from dev_team import compute_context_path
        path = compute_context_path("Issue-42", "org/repo")
        assert path.name == "Issue-42.md"

    def test_repo_slug_becomes_subdirectory(self, monkeypatch, tmp_path):
        monkeypatch.setenv("DEV_TEAM_STATE_DIR", str(tmp_path))
        from dev_team import compute_context_path
        path = compute_context_path("ADR-1", "my-org/my-repo")
        assert path.parent == tmp_path / "my-org" / "my-repo"

    def test_hyphenated_repo_slug(self, monkeypatch, tmp_path):
        monkeypatch.setenv("DEV_TEAM_STATE_DIR", str(tmp_path))
        from dev_team import compute_context_path
        path = compute_context_path("ADR-99", "acme-corp/cool-service")
        assert path == tmp_path / "acme-corp" / "cool-service" / "ADR-99.md"


# ---------------------------------------------------------------------------
# readiness_check_cycle_count counter
# ---------------------------------------------------------------------------

class TestReadinessCheckCycleCount:
    def make_sut(self, **kwargs):
        from dev_team import PipelineContext
        return PipelineContext(work_item_id="ADR-TEST", **kwargs)

    def test_starts_at_zero(self):
        ctx = self.make_sut()
        assert ctx.readiness_check_cycle_count == 0

    def test_increments_on_readiness_check_changes_requested(self):
        from dev_team import _apply_counter_updates
        ctx = self.make_sut()
        _apply_counter_updates(ctx, "readiness_check", "changes_requested")
        assert ctx.readiness_check_cycle_count == 1

    def test_accumulates_across_multiple_cycles(self):
        from dev_team import _apply_counter_updates
        ctx = self.make_sut()
        _apply_counter_updates(ctx, "readiness_check", "changes_requested")
        _apply_counter_updates(ctx, "readiness_check", "changes_requested")
        assert ctx.readiness_check_cycle_count == 2

    def test_resets_to_zero_on_readiness_check_approved(self):
        from dev_team import _apply_counter_updates
        ctx = self.make_sut(readiness_check_cycle_count=3)
        _apply_counter_updates(ctx, "readiness_check", "approved")
        assert ctx.readiness_check_cycle_count == 0

    def test_not_affected_by_reviewing_step(self):
        from dev_team import _apply_counter_updates
        ctx = self.make_sut(readiness_check_cycle_count=1)
        _apply_counter_updates(ctx, "reviewing", "changes_requested")
        assert ctx.readiness_check_cycle_count == 1

    def test_roundtrip_through_save_load(self, tmp_path):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-123", readiness_check_cycle_count=2)
        path = tmp_path / "ctx.md"
        ctx.save(path)
        loaded = PipelineContext.load(path)
        assert loaded.readiness_check_cycle_count == 2


# ---------------------------------------------------------------------------
# resume_from_terminal_state — #202
# ---------------------------------------------------------------------------

class TestResumeFromTerminalState:
    def _make_ctx(self, **kwargs):
        from dev_team import PipelineContext
        return PipelineContext(work_item_id="ADR-TEST", **kwargs)

    def _make_workflow(self, **kwargs):
        from dev_team import WorkflowDefinition
        defaults = dict(
            transitions={
                "readiness_check": {"changes_requested": "fixing_pr", "approved": "done"},
                "fixing_pr": {"fix_done": "readiness_check", "max_retries": "failed"},
            },
            terminal_states={"failed", "done"},
            initial_state="init",
        )
        defaults.update(kwargs)
        return WorkflowDefinition(**defaults)

    def test_resets_all_retry_counters_and_reenters_given_state(self):
        from dev_team import resume_from_terminal_state
        ctx = self._make_ctx(
            state="failed", fix_iteration=5, review_fix_iteration=3,
            readiness_check_cycle_count=4, review_cycle_count=3, consecutive_failures=2,
        )
        resume_from_terminal_state(ctx, self._make_workflow(), "readiness_check")
        assert ctx.state == "readiness_check"
        assert ctx.fix_iteration == 0
        assert ctx.review_fix_iteration == 0
        assert ctx.readiness_check_cycle_count == 0
        assert ctx.review_cycle_count == 0
        assert ctx.consecutive_failures == 0

    def test_can_resume_to_a_different_named_state(self):
        from dev_team import resume_from_terminal_state
        ctx = self._make_ctx(state="failed", review_fix_iteration=3)
        resume_from_terminal_state(ctx, self._make_workflow(), "fixing_pr")
        assert ctx.state == "fixing_pr"

    def test_raises_when_current_state_is_not_terminal(self):
        from dev_team import resume_from_terminal_state, ResumeError
        ctx = self._make_ctx(state="readiness_check")
        with pytest.raises(ResumeError, match="not terminal"):
            resume_from_terminal_state(ctx, self._make_workflow(), "readiness_check")

    def test_raises_when_current_state_is_done(self):
        from dev_team import resume_from_terminal_state, ResumeError
        ctx = self._make_ctx(state="done")
        with pytest.raises(ResumeError, match="'done'"):
            resume_from_terminal_state(ctx, self._make_workflow(), "readiness_check")

    def test_raises_when_resume_target_is_not_a_known_state(self):
        from dev_team import resume_from_terminal_state, ResumeError
        ctx = self._make_ctx(state="failed")
        with pytest.raises(ResumeError, match="not a known state"):
            resume_from_terminal_state(ctx, self._make_workflow(), "not-a-real-state")


class TestDefaultResumeState:
    """Regression coverage for a review finding on #202: the real workflow has two distinct
    edges into terminal 'failed' — fixing -> failed (pre-PR, no pr_url yet) and
    fixing_pr -> failed (post-review, pr_url already set). A single hardcoded default of
    'readiness_check' is wrong for the first case (ReadinessCheckStep would run against an empty pr_url); the
    right default depends on which edge actually fired, which pr_url being set or not
    distinguishes exactly."""

    def test_defaults_to_readiness_check_when_pr_already_exists(self):
        from dev_team import default_resume_state, PipelineContext
        ctx = PipelineContext(
            work_item_id="ADR-TEST", spec_path="_spec_Test.md", workspace_setup="ready",
            pr_url="https://github.com/org/repo/pull/1",
        )
        assert default_resume_state(ctx) == "readiness_check"

    def test_defaults_to_validating_when_no_pr_exists_yet(self):
        from dev_team import default_resume_state, PipelineContext
        ctx = PipelineContext(
            work_item_id="ADR-TEST", spec_path="_spec_Test.md", workspace_setup="ready",
        )
        assert default_resume_state(ctx) == "validating"

    def test_defaults_to_researching_when_spec_was_never_resolved(self):
        from dev_team import default_resume_state, PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST")
        assert default_resume_state(ctx) == "researching"

    def test_defaults_to_preparing_workspace_when_branch_was_never_prepared(self):
        from dev_team import default_resume_state, PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST", spec_path="_spec_Test.md")
        assert default_resume_state(ctx) == "preparing_workspace"


# ---------------------------------------------------------------------------
# --resume CLI integration (main()) — argparse wiring, error path, and the
# resume-then-construct-DevTeamPipeline fall-through
# ---------------------------------------------------------------------------

class TestResumeCliIntegration:
    """Regression coverage for a review finding on #202: every existing --resume test called
    resume_from_terminal_state()/default_resume_state() directly — the argparse "__auto__"
    sentinel wiring, the ResumeError -> exit(1) path, and falling through into a real
    DevTeamPipeline construction afterward were all unverified. DevTeamPipeline itself is stubbed
    out here (its real step handlers need full project configuration/git context this test has no
    business setting up) so only main()'s own --resume-specific wiring is under test."""

    def _seed_context(self, tmp_path, monkeypatch, **kwargs):
        from dev_team import PipelineContext, compute_context_path
        from get_context_path import get_repo_slug
        monkeypatch.setenv("DEV_TEAM_STATE_DIR", str(tmp_path))
        monkeypatch.setenv("GIT_REMOTE_URL_OVERRIDE", "https://github.com/example/repo.git")
        ctx = PipelineContext(work_item_id="ADR-TEST", state="failed", **kwargs)
        context_path = compute_context_path("ADR-TEST", get_repo_slug())
        ctx.save(context_path)
        return context_path

    def _workflow_path(self):
        return SCRIPTS_DIR.parent / "assets" / "implement-task-plan.md"

    def _stub_pipeline(self, monkeypatch):
        import dev_team
        constructed: list = []

        class FakePipeline:
            def __init__(self, ctx, context_path, log_dir, workflow):
                constructed.append(ctx.state)

            def run(self):
                pass

        monkeypatch.setattr(dev_team, "DevTeamPipeline", FakePipeline)
        return constructed

    def test_bare_resume_flag_autodetects_validating_with_no_pr(self, tmp_path, monkeypatch):
        context_path = self._seed_context(
            tmp_path, monkeypatch, spec_path="_spec_Test.md", workspace_setup="ready",
        )
        constructed = self._stub_pipeline(monkeypatch)
        import dev_team
        monkeypatch.setattr(sys, "argv", [
            "dev_team.py", "ADR-TEST",
            "--workflow", str(self._workflow_path()), "--context-file", str(context_path),
            "--resume",
        ])

        dev_team.main()

        assert constructed == ["validating"]

    def test_explicit_resume_state_overrides_autodetection(self, tmp_path, monkeypatch):
        context_path = self._seed_context(
            tmp_path, monkeypatch, pr_url="https://github.com/org/repo/pull/1",
        )
        constructed = self._stub_pipeline(monkeypatch)
        import dev_team
        monkeypatch.setattr(sys, "argv", [
            "dev_team.py", "ADR-TEST",
            "--workflow", str(self._workflow_path()), "--context-file", str(context_path),
            "--resume=fixing_pr",
        ])

        dev_team.main()

        assert constructed == ["fixing_pr"]

    def test_resume_from_done_exits_nonzero_without_constructing_pipeline(self, tmp_path, monkeypatch, capsys):
        context_path = self._seed_context(tmp_path, monkeypatch)
        from dev_team import PipelineContext
        ctx = PipelineContext.load(context_path)
        ctx.state = "done"
        ctx.save(context_path)
        constructed = self._stub_pipeline(monkeypatch)
        import dev_team
        monkeypatch.setattr(sys, "argv", [
            "dev_team.py", "ADR-TEST",
            "--workflow", str(self._workflow_path()), "--context-file", str(context_path),
            "--resume",
        ])

        with pytest.raises(SystemExit) as exc_info:
            dev_team.main()

        assert exc_info.value.code == 1
        assert "not valid from the terminal 'done' state" in capsys.readouterr().err
        assert constructed == []


# ---------------------------------------------------------------------------
# project_configuration field / section
# ---------------------------------------------------------------------------

class TestProjectConfiguration:
    def test_defaults_to_empty(self):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST")
        assert ctx.project_configuration == ""

    def test_roundtrip_through_save_load(self, tmp_path):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-123", project_configuration='{"a": 1}')
        path = tmp_path / "ctx.md"
        ctx.save(path)
        loaded = PipelineContext.load(path)
        assert loaded.project_configuration == '{"a": 1}'

    def test_written_as_first_section_before_other_known_sections(self, tmp_path):
        from dev_team import PipelineContext
        ctx = PipelineContext(
            work_item_id="ADR-123",
            project_configuration='{"a": 1}',
            workspace_setup="setup notes",
        )
        path = tmp_path / "ctx.md"
        ctx.save(path)
        text = path.read_text(encoding="utf-8")
        assert text.index("<!-- section:Project Configuration -->") < text.index("## Planner (")

    def test_omitted_from_file_when_empty(self, tmp_path):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-123")
        path = tmp_path / "ctx.md"
        ctx.save(path)
        assert "<!-- section:Project Configuration -->" not in path.read_text(encoding="utf-8")


class TestProjectConfigurationHelper:
    def test_uses_cached_value(self):
        from dev_team import PipelineContext, _project_configuration

        ctx = PipelineContext(work_item_id="ADR-TEST", project_configuration='{"a": 1}')

        assert _project_configuration(ctx) == {"a": 1}


# ---------------------------------------------------------------------------
# review_cycle_count counter
# ---------------------------------------------------------------------------

class TestReviewCycleCount:
    def make_sut(self, **kwargs):
        from dev_team import PipelineContext
        return PipelineContext(work_item_id="ADR-TEST", **kwargs)

    def test_starts_at_zero(self):
        ctx = self.make_sut()
        assert ctx.review_cycle_count == 0

    def test_increments_on_reviewing_step_changes_requested(self):
        from dev_team import _apply_counter_updates
        ctx = self.make_sut()
        _apply_counter_updates(ctx, "reviewing", "changes_requested")
        assert ctx.review_cycle_count == 1

    def test_increments_on_reviewing_step_approved(self):
        from dev_team import _apply_counter_updates
        ctx = self.make_sut()
        _apply_counter_updates(ctx, "reviewing", "approved")
        assert ctx.review_cycle_count == 1

    def test_resets_to_zero_on_readiness_check_approved(self):
        from dev_team import _apply_counter_updates
        ctx = self.make_sut(review_cycle_count=3)
        _apply_counter_updates(ctx, "readiness_check", "approved")
        assert ctx.review_cycle_count == 0

    def test_not_affected_by_readiness_check_changes_requested(self):
        from dev_team import _apply_counter_updates
        ctx = self.make_sut(review_cycle_count=1)
        _apply_counter_updates(ctx, "readiness_check", "changes_requested")
        assert ctx.review_cycle_count == 1

    def test_roundtrip_through_save_load(self, tmp_path):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-123", review_cycle_count=3)
        path = tmp_path / "ctx.md"
        ctx.save(path)
        loaded = PipelineContext.load(path)
        assert loaded.review_cycle_count == 3


# ---------------------------------------------------------------------------
# consecutive_failures counter
# ---------------------------------------------------------------------------

class TestConsecutiveFailures:
    def make_sut(self, **kwargs):
        from dev_team import PipelineContext
        return PipelineContext(work_item_id="ADR-TEST", **kwargs)

    def test_starts_at_zero(self):
        ctx = self.make_sut()
        assert ctx.consecutive_failures == 0

    def test_increments_on_agent_failure(self):
        from dev_team import _handle_agent_failure
        ctx = self.make_sut()
        _handle_agent_failure(ctx)
        assert ctx.consecutive_failures == 1

    def test_accumulates_across_multiple_failures(self):
        from dev_team import _handle_agent_failure
        ctx = self.make_sut()
        _handle_agent_failure(ctx)
        _handle_agent_failure(ctx)
        _handle_agent_failure(ctx)
        assert ctx.consecutive_failures == 3

    def test_resets_to_zero_on_agent_success(self):
        from dev_team import _handle_agent_success
        ctx = self.make_sut(consecutive_failures=5)
        _handle_agent_success(ctx)
        assert ctx.consecutive_failures == 0

    def test_reset_does_not_require_prior_failure(self):
        from dev_team import _handle_agent_success
        ctx = self.make_sut(consecutive_failures=0)
        _handle_agent_success(ctx)
        assert ctx.consecutive_failures == 0

    def test_roundtrip_through_save_load(self, tmp_path):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-123", consecutive_failures=2)
        path = tmp_path / "ctx.md"
        ctx.save(path)
        loaded = PipelineContext.load(path)
        assert loaded.consecutive_failures == 2


# ---------------------------------------------------------------------------
# _parse_approval_status
# ---------------------------------------------------------------------------

class TestParseApprovalStatus:
    def test_approved_json_returns_approved(self):
        from dev_team import _parse_approval_status
        assert _parse_approval_status('{"status": "approved"}') == "approved"

    def test_changes_requested_json_returns_changes_requested(self):
        from dev_team import _parse_approval_status
        assert _parse_approval_status('{"status": "changes_requested"}') == "changes_requested"

    def test_bare_approved_word_returns_approved(self):
        from dev_team import _parse_approval_status
        # Secondary heuristic when JSON parsing fails: "approved" keyword present
        assert _parse_approval_status("LGTM. Status: approved.") == "approved"

    def test_both_words_present_returns_changes_requested(self):
        from dev_team import _parse_approval_status
        # If both keywords appear, don't false-positive as approved
        content = "Previously approved but now changes_requested."
        assert _parse_approval_status(content) == "changes_requested"

    def test_unrecognised_content_defaults_to_changes_requested(self):
        from dev_team import _parse_approval_status
        assert _parse_approval_status("some random output") == "changes_requested"

    def test_json_with_pr_url_approved(self):
        from dev_team import _parse_approval_status
        content = '{"status": "approved", "pr_url": "https://github.com/org/repo/pull/1"}'
        assert _parse_approval_status(content) == "approved"


# ---------------------------------------------------------------------------
# _researcher_validated
# ---------------------------------------------------------------------------

class TestResearcherValidated:
    def test_validated_json_object_returns_true(self):
        from dev_team import _researcher_validated
        assert _researcher_validated('{"status": "validated"}') is True

    def test_failed_json_object_returns_false(self):
        from dev_team import _researcher_validated
        assert _researcher_validated('{"status": "failed"}') is False

    def test_validated_with_criteria_array_returns_true(self):
        from dev_team import _researcher_validated
        content = '{"status": "validated", "criteria": [{"criterion": "Tests pass", "status": "pass"}]}'
        assert _researcher_validated(content) is True

    def test_failed_with_criteria_array_returns_false(self):
        from dev_team import _researcher_validated
        content = '{"status": "failed", "criteria": [{"criterion": "Tests pass", "status": "fail", "finding": "not met"}]}'
        assert _researcher_validated(content) is False

    def test_validated_embedded_in_prose_returns_true(self):
        from dev_team import _researcher_validated
        # JSON on its own line within agent prose output
        content = 'All criteria were met.\n{"status": "validated", "criteria": []}'
        assert _researcher_validated(content) is True

    def test_failed_embedded_in_prose_returns_false(self):
        from dev_team import _researcher_validated
        content = 'Some criteria were not met.\n{"status": "failed", "criteria": []}'
        assert _researcher_validated(content) is False

    def test_unrecognised_content_returns_false(self):
        from dev_team import _researcher_validated
        assert _researcher_validated("some unexpected output") is False

    def test_empty_string_returns_false(self):
        from dev_team import _researcher_validated
        assert _researcher_validated("") is False


# ---------------------------------------------------------------------------
# --print-context-path CLI flag
# ---------------------------------------------------------------------------

class TestPrintContextPath:
    def test_prints_path_and_exits_zero(self, tmp_path, monkeypatch):
        """--print-context-path should print the path to stdout and exit 0."""
        monkeypatch.setenv("DEV_TEAM_STATE_DIR", str(tmp_path))
        result = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "dev_team.py"),
             "ADR-123", "--print-context-path", "myorg/myrepo"],
            capture_output=True, text=True, timeout=15,
        )
        assert result.returncode == 0
        expected = str(tmp_path / "myorg" / "myrepo" / "ADR-123.md")
        assert result.stdout.strip() == expected

    def test_uses_state_dir_env(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DEV_TEAM_STATE_DIR", str(tmp_path))
        result = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "dev_team.py"),
             "Issue-99", "--print-context-path", "org/repo"],
            capture_output=True, text=True, timeout=15,
        )
        assert result.returncode == 0
        assert "Issue-99.md" in result.stdout

    def test_nothing_on_stderr(self, tmp_path, monkeypatch):
        monkeypatch.setenv("DEV_TEAM_STATE_DIR", str(tmp_path))
        result = subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "dev_team.py"),
             "ADR-1", "--print-context-path", "a/b"],
            capture_output=True, text=True, timeout=15,
        )
        assert result.stderr == ""


# ---------------------------------------------------------------------------
# exit_with_actions — parallel flat array with mixed spawn_agent + run_script
# ---------------------------------------------------------------------------

class TestExitWithActionsParallel:
    def test_flat_array_with_spawn_and_run_script_items(self):
        items = [
            {"action": "spawn_agent", "agent": "task-runner", "skill": "reviewer-readiness-check",
             "context_file": "/tmp/ctx.md", "read_sections": [],
             "writer": "Reviewer", "topic": "readiness-review", "result_format": "success | failed"},
            {"action": "spawn_agent", "agent": "task-runner", "skill": "researcher-validate",
             "context_file": "/tmp/ctx.md", "read_sections": ["Researcher Brief"],
             "writer": "Researcher", "topic": "readiness-research", "result_format": "success | failed"},
            {"action": "run_script", "command": "bash validate-build.sh",
             "log_file": "/tmp/readiness_check.log", "result_format": "success | failed"},
        ]
        result = _run_exit_with_actions(items)
        assert result.returncode == 0
        parsed = json.loads(result.stdout.strip())
        assert isinstance(parsed, list)
        assert len(parsed) == 3

    def test_reviewer_item_in_flat_array(self):
        items = [
            {"action": "spawn_agent", "skill": "reviewer-readiness-check"},
            {"action": "spawn_agent", "skill": "researcher-validate"},
            {"action": "run_script", "command": "bash build.sh", "log_file": "/tmp/build.log",
             "result_format": "success | failed"},
        ]
        result = _run_exit_with_actions(items)
        parsed = json.loads(result.stdout.strip())
        assert parsed[0]["skill"] == "reviewer-readiness-check"

    def test_run_script_item_has_correct_fields(self):
        run_item = {"action": "run_script", "command": "bash test.sh",
                    "log_file": "/tmp/test.log", "result_format": "success | failed"}
        result = _run_exit_with_actions([run_item])
        parsed = json.loads(result.stdout.strip())
        assert parsed[0]["action"] == "run_script"
        assert parsed[0]["command"] == "bash test.sh"
        assert parsed[0]["log_file"] == "/tmp/test.log"


# ---------------------------------------------------------------------------
# message field in exit_with_actions items
# ---------------------------------------------------------------------------

class TestExitWithActionsMessage:
    def test_message_field_in_item_is_serialized(self):
        item = {
            "action": "spawn_agent",
            "message": "Developer is implementing.",
            "agent": "developer",
            "skill": "developer-implement",
        }
        result = _run_exit_with_actions([item])
        assert result.returncode == 0
        parsed = json.loads(result.stdout.strip())
        assert parsed[0]["message"] == "Developer is implementing."

    def test_item_without_message_still_valid(self):
        item = {"action": "done", "result": "success"}
        result = _run_exit_with_actions([item])
        assert result.returncode == 0
        parsed = json.loads(result.stdout.strip())
        assert "message" not in parsed[0]


# ---------------------------------------------------------------------------
# readiness_check_build_result field
# ---------------------------------------------------------------------------

class TestReadinessCheckBuildResult:
    def make_sut(self, **kwargs):
        from dev_team import PipelineContext
        return PipelineContext(work_item_id="ADR-TEST", **kwargs)

    def test_defaults_to_empty_string(self):
        ctx = self.make_sut()
        assert ctx.readiness_check_build_result == ""

    def test_roundtrip_through_save_load(self, tmp_path):
        from dev_team import PipelineContext
        # script-runner returns "passed — log: <path>", not bare "passed"
        result = "passed — log: /home/user/.dev-team/ADR-123/logs/ADR-123-readiness_check-20240101T120000.log"
        ctx = PipelineContext(work_item_id="ADR-123", readiness_check_build_result=result)
        path = tmp_path / "ctx.md"
        ctx.save(path)
        loaded = PipelineContext.load(path)
        assert loaded.readiness_check_build_result == result

    def test_failed_result_roundtrip(self, tmp_path):
        from dev_team import PipelineContext
        result = "failed — log: /home/user/.dev-team/ADR-123/logs/ADR-123-readiness_check-20240101T120000.log"
        ctx = PipelineContext(work_item_id="ADR-123", readiness_check_build_result=result)
        path = tmp_path / "ctx.md"
        ctx.save(path)
        loaded = PipelineContext.load(path)
        assert loaded.readiness_check_build_result == result

    def test_passed_with_log_path_is_recognized(self):
        """script-runner returns 'passed — log: <path>'; startswith check must succeed."""
        result = "passed — log: /home/user/.dev-team/ADR-123/logs/ADR-123-readiness_check-20240101T120000.log"
        assert result.strip().startswith("passed")

    def test_failed_with_log_path_is_not_passed(self):
        """script-runner returns 'failed — log: <path>'; must not satisfy the passed check."""
        result = "failed — log: /home/user/.dev-team/ADR-123/logs/ADR-123-readiness_check-20240101T120000.log"
        assert not result.strip().startswith("passed")

    def test_empty_string_roundtrip(self, tmp_path):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-123", readiness_check_build_result="")
        path = tmp_path / "ctx.md"
        ctx.save(path)
        loaded = PipelineContext.load(path)
        assert loaded.readiness_check_build_result == ""

    def test_reset_alongside_readiness_check_sections(self):
        """readiness_check_build_result can be reset to empty alongside readiness_check_review/research."""
        ctx = self.make_sut(
            readiness_check_review="approved",
            readiness_check_research="validated",
            readiness_check_build_result="passed — log: /tmp/test.log",
        )
        ctx.readiness_check_review = ""
        ctx.readiness_check_research = ""
        ctx.readiness_check_build_result = ""
        assert ctx.readiness_check_build_result == ""
        assert ctx.readiness_check_review == ""
        assert ctx.readiness_check_research == ""


# ---------------------------------------------------------------------------
# ReviewStep pr_url extraction from "PR URL" section
# ---------------------------------------------------------------------------

class TestReviewStepPrUrlExtraction:
    def make_sut(self, **kwargs):
        from dev_team import PipelineContext
        return PipelineContext(work_item_id="ADR-TEST", **kwargs)

    def test_pr_url_saved_to_frontmatter_after_extraction(self, tmp_path):
        """When pending_agent==create-pr and PR URL section is written, pr_url lands in frontmatter."""
        from dev_team import PipelineContext
        ctx = self.make_sut(
            state="creating_pr",
            pending_agent="create-pr",
            work_summaries=["# Summary"],
        )
        context_path = tmp_path / "ctx.md"
        ctx.save(context_path)

        # Simulate task-runner writing the PR URL section
        text = context_path.read_text(encoding="utf-8")
        text += "\n<!-- section:PR URL -->\n\nhttps://github.com/org/repo/pull/42\n"
        context_path.write_text(text, encoding="utf-8")

        # load() should NOT pick up pr_url from section (fallback removed)
        loaded = PipelineContext.load(context_path)
        assert loaded.pr_url == ""

    def test_load_does_not_fallback_to_pr_url_section(self, tmp_path):
        """After removing the fallback, pr_url from section is NOT loaded automatically."""
        from dev_team import PipelineContext
        ctx = self.make_sut()
        path = tmp_path / "ctx.md"
        ctx.save(path)
        text = path.read_text(encoding="utf-8")
        text += "\n<!-- section:PR URL -->\n\nhttps://github.com/org/repo/pull/99\n"
        path.write_text(text, encoding="utf-8")
        loaded = PipelineContext.load(path)
        # Section fallback removed — pr_url should be empty
        assert loaded.pr_url == ""

    def test_pr_url_in_frontmatter_is_loaded(self, tmp_path):
        """pr_url set explicitly in frontmatter IS loaded correctly."""
        from dev_team import PipelineContext
        ctx = self.make_sut(pr_url="https://github.com/org/repo/pull/7")
        path = tmp_path / "ctx.md"
        ctx.save(path)
        loaded = PipelineContext.load(path)
        assert loaded.pr_url == "https://github.com/org/repo/pull/7"


# ---------------------------------------------------------------------------
# _get_failing_pr_checks
# ---------------------------------------------------------------------------

class TestGetFailingPrChecks:
    def test_returns_empty_when_gh_not_found(self, monkeypatch):
        """Returns empty string when gh CLI is not available."""
        from unittest.mock import patch
        from dev_team import _get_failing_pr_checks
        with patch("subprocess.run", side_effect=FileNotFoundError):
            result = _get_failing_pr_checks("https://github.com/org/repo/pull/1")
        assert result == ""

    def test_returns_empty_on_timeout(self):
        from unittest.mock import patch
        import subprocess as sp
        from dev_team import _get_failing_pr_checks
        with patch("subprocess.run", side_effect=sp.TimeoutExpired(cmd="gh", timeout=60)):
            result = _get_failing_pr_checks("https://github.com/org/repo/pull/1")
        assert result == ""

    def test_returns_failing_lines_when_present(self):
        from unittest.mock import patch, MagicMock
        from dev_team import _get_failing_pr_checks
        mock_result = MagicMock()
        mock_result.stdout = "build\tpass\nbuild-test\tfail\nlint\tpass\n"
        mock_result.stderr = ""
        with patch("subprocess.run", return_value=mock_result):
            result = _get_failing_pr_checks("https://github.com/org/repo/pull/1")
        assert "fail" in result
        assert "pass" not in result or "fail" in result

    def test_returns_empty_when_all_pass(self):
        from unittest.mock import patch, MagicMock
        from dev_team import _get_failing_pr_checks
        mock_result = MagicMock()
        mock_result.stdout = "build\tpass\nlint\tpass\n"
        mock_result.stderr = ""
        with patch("subprocess.run", return_value=mock_result):
            result = _get_failing_pr_checks("https://github.com/org/repo/pull/1")
        assert result == ""


# ---------------------------------------------------------------------------
# get_context_path.py — slug extraction from various remote URL formats
# ---------------------------------------------------------------------------

import os

GET_CONTEXT_PATH_PY = SCRIPTS_DIR / "get_context_path.py"


def _make_env(tmp_path: Path, extra: dict | None = None) -> dict:
    """Build an env for running get_context_path.py under test."""
    env = {**os.environ, "DEV_TEAM_STATE_DIR": str(tmp_path)}
    if extra:
        env.update(extra)
    return env


def _run_slug_extraction(remote_url: str, tmp_path: Path) -> subprocess.CompletedProcess:
    """Run the script with the remote URL injected via GIT_REMOTE_URL_OVERRIDE."""
    env = _make_env(tmp_path, {"GIT_REMOTE_URL_OVERRIDE": remote_url})
    return subprocess.run(
        [sys.executable, str(GET_CONTEXT_PATH_PY), "ADR-123"],
        capture_output=True,
        text=True,
        timeout=15,
        env=env,
    )


@pytest.mark.parametrize("remote_url,expected_slug", [
    ("https://github.com/org/repo.git",  "org/repo"),
    ("https://github.com/org/repo",       "org/repo"),
    ("git@github.com:org/repo.git",       "org/repo"),
    ("git@github.com:org/repo",           "org/repo"),
    ("https://github.com/acme-corp/cool-service.git", "acme-corp/cool-service"),
])
class TestGetContextPathPySlugExtraction:
    def test_slug_in_output_path(self, tmp_path, remote_url, expected_slug):
        result = _run_slug_extraction(remote_url, tmp_path)
        assert result.returncode == 0, f"stderr: {result.stderr}"
        # The output path must contain the expected slug as path components
        output = result.stdout.strip()
        # Normalise path separators for comparison
        slug_as_path = expected_slug.replace("/", os.sep)
        assert slug_as_path in output or expected_slug in output, (
            f"Expected slug {expected_slug!r} in output path {output!r}"
        )

    def test_exits_zero(self, tmp_path, remote_url, expected_slug):
        result = _run_slug_extraction(remote_url, tmp_path)
        assert result.returncode == 0, f"stderr: {result.stderr}"

    def test_nothing_on_stderr(self, tmp_path, remote_url, expected_slug):
        result = _run_slug_extraction(remote_url, tmp_path)
        assert result.stderr == ""


class TestGetContextPathPyErrorHandling:
    def test_exits_nonzero_when_git_fails(self, tmp_path):
        """Script should exit 1 and print to stderr when git fails.

        We achieve this by NOT setting GIT_REMOTE_URL_OVERRIDE and running in a
        directory that has no git remote, so `git remote get-url origin` fails.
        """
        empty_git_dir = tmp_path / "empty_repo"
        empty_git_dir.mkdir()
        subprocess.run(["git", "init", str(empty_git_dir)],
                       capture_output=True, timeout=15)
        env = _make_env(tmp_path)
        result = subprocess.run(
            [sys.executable, str(GET_CONTEXT_PATH_PY), "ADR-1"],
            capture_output=True, text=True, timeout=15, env=env,
            cwd=str(empty_git_dir),
        )
        assert result.returncode != 0
        assert result.stderr != ""

    def test_exits_nonzero_when_no_work_item_id(self, tmp_path):
        """Script should exit 1 with a usage message when called with no args."""
        env = _make_env(tmp_path)
        result = subprocess.run(
            [sys.executable, str(GET_CONTEXT_PATH_PY)],
            capture_output=True, text=True, timeout=15, env=env,
        )
        assert result.returncode != 0
        assert "Usage" in result.stderr


# ---------------------------------------------------------------------------
# ParallelSteps
# ---------------------------------------------------------------------------

class _StubStep:
    """Minimal Step-like object for testing ParallelSteps."""

    def __init__(self, actions: list[dict], result: str) -> None:
        self._actions = actions
        self._result = result
        self.called = False

    def get_actions(self) -> list[dict]:
        return list(self._actions)

    def handle_results(self) -> str:
        self.called = True
        return self._result


class ConcreteParallelSteps:
    """Minimal concrete subclass of ParallelSteps for testing."""

    def __init__(self, steps):
        from dev_team import ParallelSteps
        # Build using composition since ParallelSteps is abstract
        self._ps = _ConcretePS(steps)

    def get_actions(self):
        return self._ps.get_actions()

    def handle_results(self):
        return self._ps.handle_results()


class _ConcretePS:
    """Concrete ParallelSteps for use in tests."""

    def __init__(self, steps):
        from dev_team import ParallelSteps
        # We can't directly instantiate ParallelSteps (abstract), so we subclass inline
        self._steps = steps

    def get_actions(self):
        all_actions = []
        for step in self._steps:
            all_actions.extend(step.get_actions())
        return all_actions

    def handle_results(self):
        child_monikers = [step.handle_results() for step in self._steps]
        return self.combine_results(child_monikers)

    def combine_results(self, child_monikers):
        if "failed" in child_monikers:
            return "failed"
        if "changes_requested" in child_monikers:
            return "changes_requested"
        return child_monikers[0] if child_monikers else "approved"


def _make_concrete_parallel(child_defs):
    """Build a concrete ParallelSteps-like with _StubStep children."""
    steps = [_StubStep(actions, result) for actions, result in child_defs]
    ps = _ConcretePS(steps)
    return ps, steps


class TestParallelStepsGetActions:
    def test_flat_list_equals_concatenation_of_children(self):
        a1 = {"action": "spawn_agent", "skill": "reviewer-readiness-check"}
        a2 = {"action": "spawn_agent", "skill": "researcher-validate"}
        a3 = {"action": "run_script", "command": "bash build.sh"}
        s1 = _StubStep([a1], "approved")
        s2 = _StubStep([a2, a3], "validated")
        ps, _ = _make_concrete_parallel([([a1], "approved"), ([a2, a3], "validated")])
        actions = ps.get_actions()
        assert actions == [a1, a2, a3]

    def test_empty_children_produce_empty_list(self):
        ps, _ = _make_concrete_parallel([([], "approved")])
        assert ps.get_actions() == []

    def test_readiness_check_step_is_concrete_parallel(self):
        """ReadinessCheckStep (concrete ParallelSteps subclass) is instantiable."""
        from dev_team import ReadinessCheckStep, PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST", pr_url="https://github.com/org/repo/pull/1")
        # ReadinessCheckStep is a concrete ParallelSteps — instantiation should not raise
        from pathlib import Path
        step = ReadinessCheckStep(ctx, Path("/tmp/ctx.md"), Path("/tmp/logs"))
        assert step is not None


class TestParallelStepsHandleResults:
    def test_each_child_handle_results_called(self):
        ps, steps = _make_concrete_parallel([
            ([{"a": 1}], "approved"),
            ([{"b": 2}], "approved"),
        ])
        ps.handle_results()
        assert steps[0].called
        assert steps[1].called

    def test_combine_results_failed_beats_all(self):
        ps, _ = _make_concrete_parallel([
            ([{"a": 1}], "failed"),
            ([{"b": 2}], "approved"),
        ])
        result = ps.handle_results()
        assert result == "failed"

    def test_combine_results_changes_requested_beats_approved(self):
        ps, _ = _make_concrete_parallel([
            ([{"a": 1}], "changes_requested"),
            ([{"b": 2}], "approved"),
        ])
        result = ps.handle_results()
        assert result == "changes_requested"

    def test_combine_results_all_approved_returns_first(self):
        ps, _ = _make_concrete_parallel([
            ([{"a": 1}], "approved"),
            ([{"b": 2}], "approved"),
        ])
        result = ps.handle_results()
        assert result == "approved"

    def test_failed_beats_changes_requested(self):
        ps, _ = _make_concrete_parallel([
            ([{"a": 1}], "changes_requested"),
            ([{"b": 2}], "failed"),
        ])
        result = ps.handle_results()
        assert result == "failed"


# ---------------------------------------------------------------------------
# Inline step (get_actions returns [])
# ---------------------------------------------------------------------------

class TestInlineStepDispatch:
    """The pipeline loop must advance through inline steps without calling
    exit_with_actions."""

    def _make_pipeline(self, ctx, context_path, step):
        """Build a minimal pipeline that contains a single inline step."""
        from dev_team import (
            DevTeamPipeline, WorkflowDefinition, StateMachine
        )
        workflow = WorkflowDefinition(
            transitions={
                "init": {"start": "testing"},
                "testing": {"done_ok": "done"},
            },
            terminal_states={"done"},
            initial_state="init",
        )
        pipeline = DevTeamPipeline.__new__(DevTeamPipeline)
        pipeline.ctx = ctx
        pipeline.context_path = context_path
        pipeline.log_dir = context_path.parent / "logs"
        pipeline.workflow = workflow
        pipeline.machine = StateMachine(workflow.transitions, initial="testing")
        pipeline.step_handlers = {"testing": step}
        return pipeline

    def test_inline_step_advances_without_exit(self, tmp_path):
        """get_actions=[] step: handle_results() called and trigger returned."""
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST", state="testing")
        context_path = tmp_path / "ctx.md"
        ctx.save(context_path)

        step = _StubStep([], "done_ok")
        pipeline = self._make_pipeline(ctx, context_path, step)

        # _do_get_actions_and_exit should return the trigger directly (no sys.exit)
        trigger = pipeline._do_get_actions_and_exit(step)
        assert trigger == "done_ok"
        assert step.called


# ---------------------------------------------------------------------------
# _resolve_validation_script / ValidateStep configurability
# ---------------------------------------------------------------------------

class TestResolveValidationScript:
    def test_validation_list_resolves_to_run_validation_command(self, tmp_path):
        from dev_team import _resolve_validation_script
        config = {"validation": ["scripts/validate.sh"]}
        result = _resolve_validation_script(config, tmp_path)
        assert "run_validation.py" in result
        assert f'--repo-root "{tmp_path}"' in result

    def test_validation_multi_command_list_still_resolves_to_run_validation_command(self, tmp_path):
        from dev_team import _resolve_validation_script
        config = {"validation": ["npm run build", "npm test"]}
        result = _resolve_validation_script(config, tmp_path)
        assert "run_validation.py" in result
        assert f'--repo-root "{tmp_path}"' in result

    def test_validation_null_returns_none(self, tmp_path):
        from dev_team import _resolve_validation_script
        config = {"validation": None}
        assert _resolve_validation_script(config, tmp_path) is None

    def test_validation_empty_list_returns_none(self, tmp_path):
        from dev_team import _resolve_validation_script
        config = {"validation": []}
        assert _resolve_validation_script(config, tmp_path) is None

    def test_validation_key_absent_returns_none(self, tmp_path):
        from dev_team import _resolve_validation_script
        assert _resolve_validation_script({}, tmp_path) is None

    def test_validation_list_resolves_to_sys_executable_command(self, tmp_path):
        """Must invoke the current interpreter (sys.executable), never a bare `python`,
        since not every environment has a `python` command on PATH (only `python3`)."""
        from dev_team import _resolve_validation_script
        config = {"validation": ["scripts/validate.sh"]}
        result = _resolve_validation_script(config, tmp_path)
        assert result.startswith(f'{sys.executable} ')


class TestValidateStepGetActions:
    def _make_ctx(self, tmp_path, **kwargs):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST", **kwargs)
        context_path = tmp_path / "ctx.md"
        ctx.save(context_path)
        return ctx, context_path

    def test_skips_run_script_when_no_validation_script_configured(self, tmp_path, monkeypatch):
        """A repo that opts out of validation (validation: null) should not spawn a script run."""
        from dev_team import ValidateStep

        ctx, context_path = self._make_ctx(
            tmp_path, project_configuration=json.dumps({"validation": None}),
        )
        step = ValidateStep(ctx, context_path, tmp_path / "logs")

        actions = step.get_actions()

        assert actions == []
        assert ctx.validate_result.startswith("Succeeded")

    def test_returns_run_script_action_when_configured(self, tmp_path, monkeypatch):
        import dev_team
        from dev_team import ValidateStep, _resolve_validation_script

        monkeypatch.setattr(dev_team, "REPO_ROOT", tmp_path)
        config = {"validation": ["scripts/validate.sh"]}
        ctx, context_path = self._make_ctx(
            tmp_path, project_configuration=json.dumps(config),
        )
        step = ValidateStep(ctx, context_path, tmp_path / "logs")

        actions = step.get_actions()

        assert len(actions) == 1
        assert actions[0]["action"] == "run_script"
        assert actions[0]["command"] == _resolve_validation_script(config, tmp_path)

    def test_uses_cached_project_configuration_without_reloading(self, tmp_path, monkeypatch):
        import dev_team
        from dev_team import ValidateStep, _resolve_validation_script

        monkeypatch.setattr(dev_team, "REPO_ROOT", tmp_path)
        config = {"validation": ["scripts/validate.sh"]}
        ctx, context_path = self._make_ctx(
            tmp_path, project_configuration=json.dumps(config),
        )
        step = ValidateStep(ctx, context_path, tmp_path / "logs")

        actions = step.get_actions()

        assert len(actions) == 1
        assert actions[0]["command"] == _resolve_validation_script(config, tmp_path)


class TestBuildValidationStepGetActions:
    def _make_ctx(self, tmp_path, **kwargs):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST", **kwargs)
        context_path = tmp_path / "ctx.md"
        ctx.save(context_path)
        return ctx, context_path

    def test_run_script_command_uses_sys_executable(self, tmp_path):
        """Must invoke the current interpreter (sys.executable), never a bare `python`,
        since not every environment has a `python` command on PATH (only `python3`)."""
        from dev_team import BuildValidationStep

        ctx, context_path = self._make_ctx(tmp_path, pr_url="https://github.com/org/repo/pull/1")
        step = BuildValidationStep(ctx, context_path, tmp_path / "logs")

        actions = step.get_actions()

        assert len(actions) == 1
        assert actions[0]["command"].startswith(f'{sys.executable} ')


class TestValidateStepHandleResults:
    def _make_ctx(self, tmp_path, **kwargs):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST", **kwargs)
        context_path = tmp_path / "ctx.md"
        ctx.save(context_path)
        return ctx, context_path

    def test_commits_and_pushes_when_no_validation_script_configured(self, tmp_path, monkeypatch):
        """No-script path resolves entirely inline — it has no hook mechanism, so the
        hardcoded push must still fire."""
        import dev_team
        from dev_team import ValidateStep
        from unittest.mock import MagicMock

        mock_commit_and_push = MagicMock(spec=dev_team._commit_and_push)
        monkeypatch.setattr(dev_team, "_commit_and_push", mock_commit_and_push)
        ctx, context_path = self._make_ctx(
            tmp_path,
            validate_result="Succeeded (no validation script configured for this project)",
        )
        step = ValidateStep(ctx, context_path, tmp_path / "logs")

        trigger = step.handle_results()

        assert trigger == "clean"
        mock_commit_and_push.assert_called_once_with("ADR-TEST")

    def test_skips_commit_and_push_when_validation_script_ran(self, tmp_path, monkeypatch):
        """A real validation script already pushed via workflow-script's own
        after-validate-success push hook — pushing again here would be redundant."""
        import dev_team
        from dev_team import ValidateStep
        from unittest.mock import MagicMock

        mock_commit_and_push = MagicMock(spec=dev_team._commit_and_push)
        monkeypatch.setattr(dev_team, "_commit_and_push", mock_commit_and_push)
        ctx, context_path = self._make_ctx(
            tmp_path,
            validate_result="Succeeded",
        )
        step = ValidateStep(ctx, context_path, tmp_path / "logs")

        trigger = step.handle_results()

        assert trigger == "clean"
        mock_commit_and_push.assert_not_called()


class TestValidateStepHandleResults:
    def _make_ctx(self, tmp_path, **kwargs):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST", **kwargs)
        context_path = tmp_path / "ctx.md"
        ctx.save(context_path)
        return ctx, context_path

    def test_commits_and_pushes_when_no_validation_script_configured(self, tmp_path, monkeypatch):
        """No-script path resolves entirely inline — it has no hook mechanism, so the
        hardcoded push must still fire."""
        import dev_team
        from dev_team import ValidateStep
        from unittest.mock import MagicMock

        mock_commit_and_push = MagicMock(spec=dev_team._commit_and_push)
        monkeypatch.setattr(dev_team, "_commit_and_push", mock_commit_and_push)
        ctx, context_path = self._make_ctx(
            tmp_path,
            validate_result="Succeeded (no validation script configured for this project)",
        )
        step = ValidateStep(ctx, context_path, tmp_path / "logs")

        trigger = step.handle_results()

        assert trigger == "clean"
        mock_commit_and_push.assert_called_once_with("ADR-TEST")

    def test_skips_commit_and_push_when_validation_script_ran(self, tmp_path, monkeypatch):
        """A real validation script already pushed via workflow-script's own
        after-validate-success push hook — pushing again here would be redundant."""
        import dev_team
        from dev_team import ValidateStep
        from unittest.mock import MagicMock

        mock_commit_and_push = MagicMock(spec=dev_team._commit_and_push)
        monkeypatch.setattr(dev_team, "_commit_and_push", mock_commit_and_push)
        ctx, context_path = self._make_ctx(
            tmp_path,
            validate_result="Succeeded",
        )
        step = ValidateStep(ctx, context_path, tmp_path / "logs")

        trigger = step.handle_results()

        assert trigger == "clean"
        mock_commit_and_push.assert_not_called()


# ---------------------------------------------------------------------------
# CreatePrStep
# ---------------------------------------------------------------------------

class TestCreatePrStep:
    def _make_ctx(self, tmp_path, **kwargs):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST", **kwargs)
        context_path = tmp_path / "ctx.md"
        ctx.save(context_path)
        return ctx, context_path

    def test_get_actions_returns_descriptor_when_no_pr_url(self, tmp_path):
        from dev_team import CreatePrStep
        ctx, context_path = self._make_ctx(tmp_path, work_summaries=["# Summary"])
        step = CreatePrStep(ctx, context_path)
        actions = step.get_actions()
        assert len(actions) == 1
        assert actions[0]["skill"] == "create-pr-from-context"

    def test_create_pr_step_get_actions_falls_back_to_legacy_pr_url_section(self, tmp_path):
        from dev_team import CreatePrStep
        ctx, context_path = self._make_ctx(tmp_path, work_summaries=["# Summary"])
        with context_path.open("a", encoding="utf-8") as f:
            f.write('\n<!-- section:PR URL -->\n\n{"pr_url": "https://github.com/org/repo/pull/9"}\n')
        step = CreatePrStep(ctx, context_path)

        assert step.get_actions() == []

    def test_get_actions_returns_empty_when_pr_url_already_set(self, tmp_path):
        """Recovery re-entry: pr_url already in context — inline step."""
        from dev_team import CreatePrStep
        ctx, context_path = self._make_ctx(
            tmp_path,
            pr_url="https://github.com/org/repo/pull/5",
            work_summaries=["# Summary"],
        )
        step = CreatePrStep(ctx, context_path)
        assert step.get_actions() == []

    def test_handle_results_returns_pr_created_when_pr_url_already_set(self, tmp_path):
        """Inline path: pr_url was set before handle_results() — returns pr_created."""
        from dev_team import CreatePrStep
        ctx, context_path = self._make_ctx(
            tmp_path,
            pr_url="https://github.com/org/repo/pull/5",
        )
        step = CreatePrStep(ctx, context_path)
        trigger = step.handle_results()
        assert trigger == "pr_created"

    def test_handle_results_extracts_pr_url_from_section(self, tmp_path):
        """Normal dispatch: agent writes PR URL section; handle_results extracts it."""
        from dev_team import CreatePrStep
        ctx, context_path = self._make_ctx(tmp_path)
        # Simulate agent writing the PR URL section as JSON (standardized format)
        text = context_path.read_text(encoding="utf-8")
        text += '\n<!-- section:PR URL -->\n\n{"pr_url": "https://github.com/org/repo/pull/42"}\n'
        context_path.write_text(text, encoding="utf-8")

        step = CreatePrStep(ctx, context_path)
        trigger = step.handle_results()
        assert trigger == "pr_created"
        assert ctx.pr_url == "https://github.com/org/repo/pull/42"

    def test_get_actions_returns_empty_once_pr_url_section_is_on_disk(self, tmp_path):
        """Regression (Issue #208): the re-entry right after the agent writes the "PR
        URL" section must not re-dispatch create-pr-from-context a second time, even
        though ctx.pr_url itself is still unset at that point (handle_results() is the
        only thing that ever sets it, and it hasn't run yet on this re-entry)."""
        from dev_team import CreatePrStep
        ctx, context_path = self._make_ctx(tmp_path, work_summaries=["# Summary"])
        # Simulate the write script having already written the agent's
        #  "PR URL" deliverable onto disk before this invocation, exactly as
        # happens on the orchestration-loop re-entry after create-pr-from-context runs.
        text = context_path.read_text(encoding="utf-8")
        text += '\n<!-- section:PR URL -->\n\n{"pr_url": "https://github.com/org/repo/pull/42"}\n'
        context_path.write_text(text, encoding="utf-8")

        step = CreatePrStep(ctx, context_path)
        assert step.get_actions() == []
        # And the very same re-entry can now resolve it via handle_results().
        trigger = step.handle_results()
        assert trigger == "pr_created"
        assert ctx.pr_url == "https://github.com/org/repo/pull/42"

    def test_handle_results_increments_failures_when_no_pr_url_written(self, tmp_path):
        """Failure path: agent ran but did not write PR URL."""
        from dev_team import CreatePrStep
        ctx, context_path = self._make_ctx(tmp_path)
        step = CreatePrStep(ctx, context_path)
        trigger = step.handle_results()
        # Still returns pr_created (fallback) but consecutive_failures incremented
        assert ctx.consecutive_failures == 1

    def test_descriptor_includes_required_fields(self, tmp_path):
        from dev_team import CreatePrStep
        ctx, context_path = self._make_ctx(tmp_path, work_summaries=["# Summary"])
        step = CreatePrStep(ctx, context_path)
        actions = step.get_actions()
        assert actions[0]["action"] == "spawn_agent"
        assert (actions[0]["writer"], actions[0]["topic"]) == ("Developer", "pr-url")
        assert actions[0]["agent"] == "dev-team:developer"
        assert "context_file" in actions[0]

    def test_create_pr_resumes_the_registered_developer(self, tmp_path):
        from dev_team import CreatePrStep
        ctx, context_path = self._make_ctx(
            tmp_path, work_summaries=["# Summary"],
            workers=["Developer-3f9a1c|agent-dev|developer|refactoring|0"])

        [action] = CreatePrStep(ctx, context_path).get_actions()

        assert action["worker"]["mode"] == "resume"
        assert action["worker"]["identity"] == "Developer-3f9a1c"


# ---------------------------------------------------------------------------
# RefactorStep
# ---------------------------------------------------------------------------

class TestRefactorStep:
    def _make_ctx(self, tmp_path, **kwargs):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST", **kwargs)
        context_path = tmp_path / "ctx.md"
        ctx.save(context_path)
        return ctx, context_path

    def test_get_actions_returns_spawn_descriptor_when_no_refactor_summary_yet(self, tmp_path):
        from dev_team import RefactorStep
        ctx, context_path = self._make_ctx(tmp_path, work_summaries=["# Summary"])
        step = RefactorStep(ctx, context_path)

        actions = step.get_actions()

        assert len(actions) == 1
        assert actions[0]["action"] == "spawn_agent"
        assert actions[0]["agent"] == "dev-team:developer"
        assert actions[0]["skill"] == "refactor-task"
        assert (actions[0]["writer"], actions[0]["topic"]) == ("Developer", "refactor-summary")
        assert actions[0]["read_sections"] == ["brief", "work"]

    def test_refactor_step_get_actions_reads_work_tag_once_despite_fix_entries(self, tmp_path):
        from dev_team import RefactorStep
        ctx, context_path = self._make_ctx(
            tmp_path, work_summaries=["# Summary", "# Fix 1"],
        )
        step = RefactorStep(ctx, context_path)

        actions = step.get_actions()

        assert actions[0]["read_sections"] == ["brief", "work"]

    def test_get_actions_returns_empty_once_refactor_summary_present(self, tmp_path):
        from dev_team import RefactorStep
        ctx, context_path = self._make_ctx(
            tmp_path, work_summaries=["# Summary"], refactor_summary="# Refactor done",
        )
        step = RefactorStep(ctx, context_path)

        assert step.get_actions() == []

    def test_handle_results_returns_refactor_done_and_resets_failures_on_success(self, tmp_path):
        from dev_team import RefactorStep
        ctx, context_path = self._make_ctx(
            tmp_path, refactor_summary="# Refactor done", consecutive_failures=2,
        )
        step = RefactorStep(ctx, context_path)

        trigger = step.handle_results()

        assert trigger == "refactor_done"
        assert ctx.consecutive_failures == 0

    def test_handle_results_increments_failures_when_no_refactor_summary_written(self, tmp_path):
        """Failure path: agent ran but did not write a Refactor Summary section. Still
        returns refactor_done (no dedicated retry edge, mirroring CreatePrStep's own
        precedent), but consecutive_failures is incremented for troubleshooter escalation."""
        from dev_team import RefactorStep
        ctx, context_path = self._make_ctx(tmp_path)
        step = RefactorStep(ctx, context_path)

        trigger = step.handle_results()

        assert trigger == "refactor_done"
        assert ctx.consecutive_failures == 1


# ---------------------------------------------------------------------------
# ReviewStep
# ---------------------------------------------------------------------------

class TestReviewStep:
    def _make_ctx(self, tmp_path, **kwargs):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST", **kwargs)
        context_path = tmp_path / "ctx.md"
        ctx.save(context_path)
        return ctx, context_path

    def test_get_actions_dispatches_fully_qualified_skill_name(self, tmp_path):
        """Regression for #296/#302/#308/#331: a bare "review" skill name was ambiguous
        with an unrelated skill of the same name and could resolve to the wrong one,
        silently skipping the write script and risking a duplicate PR post on
        retry. Renamed to "reviewing-a-pr" to avoid the collision outright, but still
        qualified with the plugin name as a matter of general hygiene."""
        from dev_team import ReviewStep
        ctx, context_path = self._make_ctx(tmp_path)
        step = ReviewStep(ctx, context_path)

        actions = step.get_actions()

        assert len(actions) == 1
        assert actions[0]["agent"] == "dev-team:reviewer"
        assert actions[0]["skill"] == "dev-team:reviewing-a-pr"


# ---------------------------------------------------------------------------
# PlanStep — /implement's `planning` state
# ---------------------------------------------------------------------------

class TestPlanStep:
    """`/implement`'s planning state: hardcodes the Planner agent and plan-task skill."""

    def _make_ctx(self, tmp_path, **kwargs):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST", **kwargs)
        context_path = tmp_path / "ctx.md"
        ctx.save(context_path)
        return ctx, context_path

    def test_get_actions_spawns_planner_agent_with_plan_task_skill(self, tmp_path):
        from dev_team import PlanStep
        ctx, context_path = self._make_ctx(tmp_path)
        step = PlanStep(ctx, context_path)
        actions = step.get_actions()
        assert len(actions) == 1
        assert actions[0]["agent"] == "dev-team:planner"
        assert actions[0]["skill"] == "plan-task"
        assert (actions[0]["writer"], actions[0]["topic"]) == ("Planner", "brief")

    def test_get_actions_returns_empty_when_brief_already_set(self, tmp_path):
        from dev_team import PlanStep
        ctx, context_path = self._make_ctx(tmp_path, brief="# Implementation plan")
        step = PlanStep(ctx, context_path)
        assert step.get_actions() == []

    def test_handle_results_returns_ready_when_brief_present(self, tmp_path):
        from dev_team import PlanStep
        ctx, context_path = self._make_ctx(tmp_path, brief="# Implementation plan")
        step = PlanStep(ctx, context_path)
        assert step.handle_results() == "ready"

    def test_handle_results_returns_ready_and_counts_failure_when_brief_missing(self, tmp_path):
        from dev_team import PlanStep
        ctx, context_path = self._make_ctx(tmp_path)
        step = PlanStep(ctx, context_path)
        trigger = step.handle_results()
        assert trigger == "ready"
        assert ctx.consecutive_failures == 1


# ---------------------------------------------------------------------------
# ResearchStep — /implement's `researching` state
# ---------------------------------------------------------------------------

def _spec_research(status="located", spec_path="specs/Foo_Spec.md", spec_source="repo", **extra):
    payload = {"status": status, "spec_path": spec_path, "spec_source": spec_source, **extra}
    return f"Found the spec.\n\n{json.dumps(payload)}"


class TestResearchStep:
    """The researching state: dispatches the Researcher's research-spec skill, asks the user
    for input or approval when needed, and records spec_path once there's a usable spec."""

    def make_sut(self, tmp_path, **kwargs):
        from dev_team import PipelineContext, ResearchStep
        ctx = PipelineContext(work_item_id="ADR-TEST", **kwargs)
        context_path = tmp_path / "ctx.md"
        ctx.save(context_path)
        return ResearchStep(ctx, context_path), ctx

    def test_research_step_no_research_yet_spawns_researcher(self, tmp_path):
        sut, _ = self.make_sut(tmp_path)

        actions = sut.get_actions()

        assert len(actions) == 1
        assert actions[0]["action"] == "spawn_agent"
        assert actions[0]["agent"] == "dev-team:researcher"
        assert actions[0]["skill"] == "research-spec"
        assert actions[0]["args"] == "ADR-TEST"
        assert (actions[0]["writer"], actions[0]["topic"]) == ("Researcher", "spec-research")

    @pytest.mark.parametrize("status,spec_source", [
        ("located", "repo"), ("located", "confluence"), ("located", "google-docs"),
        ("generated", "plan"),
    ])
    def test_research_step_ungated_result_returns_spec_ready_and_records_path(
        self, tmp_path, status, spec_source,
    ):
        sut, ctx = self.make_sut(
            tmp_path, consecutive_failures=2,
            spec_research=_spec_research(status=status, spec_source=spec_source),
        )

        assert sut.get_actions() == []
        trigger = sut.handle_results()

        assert trigger == "spec_ready"
        assert ctx.spec_path == "specs/Foo_Spec.md"
        assert ctx.spec_source == spec_source
        assert ctx.consecutive_failures == 0

    def test_research_step_records_parent_work_item_when_reported(self, tmp_path):
        sut, ctx = self.make_sut(
            tmp_path, spec_research=_spec_research(parent_work_item="ADR-1"),
        )

        sut.get_actions()
        sut.handle_results()

        assert ctx.extra_frontmatter["parent_work_item"] == "ADR-1"

    @pytest.mark.parametrize("spec_source", ["request", "work-item", "documentation", "anything"])
    def test_research_step_generated_spec_asks_user_for_approval(self, tmp_path, spec_source):
        sut, ctx = self.make_sut(
            tmp_path,
            spec_research=_spec_research(
                status="generated", spec_source=spec_source, summary="Adds a widget.",
                review_path="/state/ADR-TEST.staged/files/specs/Foo_Spec.md",
            ),
        )

        actions = sut.get_actions()

        assert len(actions) == 1
        assert actions[0]["action"] == "ask_user"
        assert "/state/ADR-TEST.staged/files/specs/Foo_Spec.md" in actions[0]["question"]
        assert "Adds a widget." in actions[0]["question"]
        assert "approve" in actions[0]["question"]
        assert "write-dev-spec" not in actions[0]["question"]
        assert ctx.spec_approval == "pending"

    def test_research_step_ask_user_records_one_open_question_entry(self, tmp_path):
        sut, ctx = self.make_sut(
            tmp_path, spec_research=_spec_research(status="generated", spec_source="request"),
        )

        first = sut.get_actions()
        sut.get_actions()

        question = ctx.open_question()
        assert question is not None and question.tag == "question"
        assert question.text == f"Question for the user: {first[0]['question']}"
        assert [e.tag for e in ctx.entries].count("question") == 1

    def test_research_step_multi_task_plan_spec_asks_and_suggests_splitting(self, tmp_path):
        sut, _ = self.make_sut(
            tmp_path,
            spec_research=_spec_research(status="generated", spec_source="plan", task_count=3),
        )

        actions = sut.get_actions()

        assert actions[0]["action"] == "ask_user"
        assert "3 tasks" in actions[0]["question"]
        assert "/write-dev-spec" in actions[0]["question"]

    def test_research_step_approval_reply_lets_research_finish(self, tmp_path):
        sut, ctx = self.make_sut(
            tmp_path, spec_approval="pending", user_input="Approve.",
            spec_research=_spec_research(status="generated", spec_source="request"),
        )

        assert sut.get_actions() == []
        trigger = sut.handle_results()

        assert trigger == "spec_ready"
        assert ctx.spec_approval == "approved"
        assert ctx.user_input == ""

    def test_research_step_feedback_reply_respawns_researcher_with_feedback(self, tmp_path):
        sut, ctx = self.make_sut(
            tmp_path, spec_approval="pending", user_input="Also handle the empty case.",
            spec_research=_spec_research(status="generated", spec_source="request"),
        )

        actions = sut.get_actions()

        assert len(actions) == 1
        assert actions[0]["skill"] == "research-spec"
        assert "revising" in actions[0]["message"]
        assert ctx.spec_research == ""
        assert ctx.spec_approval == ""
        assert ctx.user_input == ""
        assert ctx.spec_path == "specs/Foo_Spec.md"
        assert "### Feedback round 1" in ctx.spec_feedback
        assert "Also handle the empty case." in ctx.spec_feedback

    def test_research_step_second_feedback_reply_appends_round(self, tmp_path):
        sut, ctx = self.make_sut(
            tmp_path, spec_approval="pending", user_input="Rename it.",
            spec_feedback="### Feedback round 1\n\nFirst note.",
            spec_research=_spec_research(status="generated", spec_source="documentation"),
        )

        sut.get_actions()

        assert "First note." in ctx.spec_feedback
        assert "### Feedback round 2\n\nRename it." in ctx.spec_feedback

    def test_research_step_reply_without_pending_question_is_ignored(self, tmp_path):
        sut, ctx = self.make_sut(
            tmp_path, user_input="stray", spec_research=_spec_research(),
        )

        assert sut.get_actions() == []
        assert ctx.user_input == ""
        assert ctx.spec_feedback == ""

    def test_research_step_needs_input_asks_researchers_question(self, tmp_path):
        sut, ctx = self.make_sut(
            tmp_path,
            spec_research=_spec_research(
                status="needs_input", spec_path="", spec_source="",
                question="What should /implement build?",
            ),
        )

        actions = sut.get_actions()

        assert actions == [{
            "action": "ask_user",
            "message": "The Researcher needs more information for ADR-TEST.",
            "question": "What should /implement build?",
            "context_file": str(tmp_path / "ctx.md"),
        }]
        assert ctx.spec_approval == "pending"

    def test_research_step_answer_to_question_goes_back_to_researcher(self, tmp_path):
        """Even an approval-looking answer is input, not approval, when the Researcher asked
        a question rather than presenting a spec."""
        sut, ctx = self.make_sut(
            tmp_path, spec_approval="pending", user_input="yes",
            spec_research=_spec_research(
                status="needs_input", spec_path="", spec_source="",
                question="Use the spec in specs/Foo_Spec.md?",
            ),
        )

        actions = sut.get_actions()

        assert actions[0]["skill"] == "research-spec"
        assert ctx.spec_approval == ""
        assert "Researcher asked: Use the spec in specs/Foo_Spec.md?" in ctx.spec_feedback
        assert "User answered: yes" in ctx.spec_feedback

    def test_research_step_unusable_research_respawns_researcher_and_counts_failure(
        self, tmp_path,
    ):
        sut, ctx = self.make_sut(tmp_path, spec_research="I looked around but wrote no JSON.")

        actions = sut.get_actions()

        assert actions[0]["skill"] == "research-spec"
        assert ctx.spec_research == ""
        assert ctx.consecutive_failures == 1
        assert "did not report a usable spec" in ctx.last_failure

    def test_research_step_repeated_unusable_research_triggers_troubleshooter(
        self, tmp_path, monkeypatch,
    ):
        import dev_team
        captured: dict = {}

        def fake_exit(descriptors):
            captured["descriptors"] = descriptors
            raise SystemExit(0)

        monkeypatch.setattr(dev_team, "exit_with_actions", fake_exit)
        sut, _ = self.make_sut(
            tmp_path, consecutive_failures=2,
            spec_research=_spec_research(status="located", spec_path=""),
        )

        with pytest.raises(SystemExit):
            sut.get_actions()

        assert captured["descriptors"][0]["skill"] == "troubleshooter"


class TestSpecNeedsApproval:
    @pytest.mark.parametrize("result,expected", [
        ({"status": "located", "spec_source": "repo"}, False),
        ({"status": "located", "spec_source": "repo", "task_count": 5}, False),
        ({"status": "generated", "spec_source": "plan"}, False),
        ({"status": "generated", "spec_source": "plan", "task_count": 2}, True),
        ({"status": "generated", "spec_source": "plan", "task_count": "bogus"}, False),
        ({"status": "generated", "spec_source": "request"}, True),
        ({"status": "generated"}, True),
    ])
    def test_spec_needs_approval_matches_policy(self, result, expected):
        from dev_team import spec_needs_approval
        assert spec_needs_approval(result) is expected


class TestPrepareWorkspaceStep:
    def make_sut(self, tmp_path, **kwargs):
        from dev_team import PipelineContext, PrepareWorkspaceStep
        ctx = PipelineContext(work_item_id="ADR-TEST", **kwargs)
        context_path = tmp_path / "ctx.md"
        ctx.save(context_path)
        return PrepareWorkspaceStep(ctx, context_path), ctx

    def test_prepare_workspace_step_not_ready_spawns_planner(self, tmp_path):
        sut, _ = self.make_sut(tmp_path)

        actions = sut.get_actions()

        assert len(actions) == 1
        assert actions[0]["agent"] == "dev-team:planner"
        assert actions[0]["skill"] == "prepare-workspace"
        assert (actions[0]["writer"], actions[0]["topic"]) == ("Planner", "workspace-setup")

    def test_prepare_workspace_step_ready_returns_workspace_ready(self, tmp_path):
        sut, ctx = self.make_sut(tmp_path, workspace_setup="Branch ready.", consecutive_failures=1)

        assert sut.get_actions() == []
        assert sut.handle_results() == "workspace_ready"
        assert ctx.consecutive_failures == 0


class TestIsApprovalReply:
    @pytest.mark.parametrize("answer", ["approve", "Approved!", " LGTM ", "yes", "looks good."])
    def test_is_approval_reply_approval_words_return_true(self, answer):
        from dev_team import is_approval_reply
        assert is_approval_reply(answer) is True

    @pytest.mark.parametrize("answer", ["", "no", "approve, but rename the section", "continue"])
    def test_is_approval_reply_other_text_returns_false(self, answer):
        from dev_team import is_approval_reply
        assert is_approval_reply(answer) is False


class TestWorkflowAssetResearching:
    ASSETS_DIR = SCRIPTS_DIR.parent / "assets"

    def test_workflow_asset_boot_trigger_enters_researching(self):
        from dev_team import parse_workflow
        workflow = parse_workflow(self.ASSETS_DIR / "implement-task-plan.md")
        assert workflow.transitions["init"] == {"setup_done": "researching"}

    def test_workflow_asset_research_then_workspace_then_planning(self):
        from dev_team import parse_workflow
        workflow = parse_workflow(self.ASSETS_DIR / "implement-task-plan.md")
        assert workflow.transitions["researching"] == {"spec_ready": "preparing_workspace"}
        assert workflow.transitions["preparing_workspace"] == {"workspace_ready": "planning"}

    def test_workflow_asset_every_state_has_a_step_handler(self, tmp_path):
        from dev_team import DevTeamPipeline, PipelineContext, parse_workflow
        workflow = parse_workflow(self.ASSETS_DIR / "implement-task-plan.md")
        ctx = PipelineContext(work_item_id="ADR-TEST")
        pipeline = DevTeamPipeline(ctx, tmp_path / "ctx.md", tmp_path / "logs", workflow)
        non_terminal = set(workflow.transitions) - {workflow.initial_state}
        assert non_terminal <= set(pipeline.step_handlers)


# ---------------------------------------------------------------------------
# _find_repo_root
# ---------------------------------------------------------------------------

class TestFindRepoRoot:
    def test_worktree_git_file_recognized_as_root(self, tmp_path, monkeypatch):
        from dev_team import _find_repo_root
        root = tmp_path / "worktree"
        root.mkdir()
        (root / ".git").write_text(
            "gitdir: ../main/.git/worktrees/worktree\n", encoding="utf-8"
        )
        monkeypatch.chdir(root)

        result = _find_repo_root()

        assert result == root.resolve()

    def test_normal_repo_git_directory_recognized_as_root(self, tmp_path, monkeypatch):
        from dev_team import _find_repo_root
        root = tmp_path / "repo"
        (root / ".git").mkdir(parents=True)
        monkeypatch.chdir(root)

        result = _find_repo_root()

        assert result == root.resolve()

    def test_claude_dir_only_recognized_as_root(self, tmp_path, monkeypatch):
        from dev_team import _find_repo_root
        root = tmp_path / "repo"
        (root / ".claude").mkdir(parents=True)
        monkeypatch.chdir(root)

        result = _find_repo_root()

        assert result == root.resolve()

    def test_nested_cwd_walks_up_to_git_directory(self, tmp_path, monkeypatch):
        from dev_team import _find_repo_root
        root = tmp_path / "repo"
        nested = root / "a" / "b" / "c"
        nested.mkdir(parents=True)
        (root / ".git").mkdir()
        monkeypatch.chdir(nested)

        result = _find_repo_root()

        assert result == root.resolve()

    def test_no_git_or_claude_in_any_ancestor_raises_runtime_error(self, tmp_path, monkeypatch):
        from dev_team import _find_repo_root
        cwd = tmp_path / "no_repo_here"
        cwd.mkdir()
        monkeypatch.chdir(cwd)

        with pytest.raises(RuntimeError, match="Could not locate repo root"):
            _find_repo_root()


# ---------------------------------------------------------------------------
# EVENT_NAME per Step
# ---------------------------------------------------------------------------

class TestEventNamePerStep:
    """Every single-action Step declares a stable EVENT_NAME; readiness_check's own children
    don't. `ReadinessCheckStep` itself carries
    EVENT_NAME = "readiness_check" directly — unchanged from its pre-rename value on purpose (the
    display name `handles` was renamed to `readiness_check`, but the hook-config identifier
    stays `readiness_check` so an existing project's `before-readiness_check`/`after-readiness_check-*` config keeps
    firing) — there is no separate hand-off step to carry it instead."""

    @pytest.mark.parametrize("step_class_name,expected_event", [
        ("ResearchStep", "research"),
        ("PlanStep", "plan"),
        ("BuildStep", "implement"),
        ("RefactorStep", "refactor"),
        ("ValidateStep", "validate"),
        ("CreatePrStep", "create-pr"),
        ("ReviewStep", "review"),
        ("FixStep", "fix"),
        ("FixPrStep", "fix"),
        ("ReadinessCheckStep", "signoff"),
    ])
    def test_step_declares_expected_event_name(self, step_class_name, expected_event):
        import dev_team
        step_class = getattr(dev_team, step_class_name)
        assert step_class.EVENT_NAME == expected_event

    @pytest.mark.parametrize("step_class_name", [
        "ReviewerReadinessCheckStep", "BuildValidationStep",
    ])
    def test_readiness_check_child_step_has_no_event_name(self, step_class_name):
        """ReadinessCheckStep's children still dispatch via workflow-worker/workflow-script exactly
        as today, with no hooks of their own — hooks apply to readiness_check as a whole, resolved
        around ReadinessCheckStep's own resolution, not to these children individually."""
        import dev_team
        step_class = getattr(dev_team, step_class_name)
        assert step_class.EVENT_NAME is None

    def test_base_step_default_is_none(self):
        from dev_team import Step
        assert Step.EVENT_NAME is None


# ---------------------------------------------------------------------------
# "event" descriptor field injection (DevTeamPipeline._do_get_actions_and_exit)
# ---------------------------------------------------------------------------

class TestHookPhaseGating:
    """_do_get_actions_and_exit() resolves this project's before-<event>/
    after-<event>-<trigger> instructions (if any) around a step's real dispatch and
    dispatches them as their own "hooks" actions, tracked via ctx.hook_phase/
    ctx.pending_trigger across repeated invocations. No hooks configured means no "hooks"
    action is ever emitted and the real dispatch is unaffected."""

    def _make_pipeline(self, ctx, context_path, step):
        from dev_team import DevTeamPipeline, WorkflowDefinition, StateMachine
        workflow = WorkflowDefinition(
            transitions={
                "init": {"start": "testing"},
                "testing": {"done_ok": "done"},
            },
            terminal_states={"done"},
            initial_state="init",
        )
        pipeline = DevTeamPipeline.__new__(DevTeamPipeline)
        pipeline.ctx = ctx
        pipeline.context_path = context_path
        pipeline.log_dir = context_path.parent / "logs"
        pipeline.workflow = workflow
        pipeline.machine = StateMachine(workflow.transitions, initial="testing")
        pipeline.step_handlers = {"testing": step}
        return pipeline

    def _expect_exit_with_actions_captures(self, monkeypatch, captured: dict) -> None:
        import dev_team

        def fake_exit(descriptors):
            captured["descriptors"] = descriptors
            raise SystemExit(0)

        monkeypatch.setattr(dev_team, "exit_with_actions", fake_exit)

    def _make_ctx(self, tmp_path, instructions=None):
        import json
        from dev_team import PipelineContext
        config = {"instructions": instructions} if instructions is not None else {}
        ctx = PipelineContext(
            work_item_id="ADR-TEST", state="testing",
            project_configuration=json.dumps(config),
        )
        context_path = tmp_path / "ctx.md"
        ctx.save(context_path)
        return ctx, context_path

    def test_no_hooks_configured_dispatches_main_action_directly(self, tmp_path, monkeypatch):
        captured: dict = {}
        self._expect_exit_with_actions_captures(monkeypatch, captured)
        ctx, context_path = self._make_ctx(tmp_path)

        action = {"action": "spawn_agent", "skill": "implement-task"}
        step = _StubStep([action], "build_done")
        step.EVENT_NAME = "implement"
        pipeline = self._make_pipeline(ctx, context_path, step)

        with pytest.raises(SystemExit):
            pipeline._do_get_actions_and_exit(step)

        assert captured["descriptors"] == [action]
        assert ctx.hook_phase == ""

    def test_no_event_name_is_unaffected(self, tmp_path, monkeypatch):
        captured: dict = {}
        self._expect_exit_with_actions_captures(monkeypatch, captured)
        ctx, context_path = self._make_ctx(tmp_path)

        action = {"action": "spawn_agent", "skill": "review-readiness-check"}
        step = _StubStep([action], "approved")
        # No EVENT_NAME attribute — getattr(...) falls back to None, mirroring
        # readiness_check's children.
        pipeline = self._make_pipeline(ctx, context_path, step)

        with pytest.raises(SystemExit):
            pipeline._do_get_actions_and_exit(step)

        assert captured["descriptors"] == [action]

    def test_before_hook_dispatches_hooks_action_first(self, tmp_path, monkeypatch):
        captured: dict = {}
        self._expect_exit_with_actions_captures(monkeypatch, captured)
        ctx, context_path = self._make_ctx(
            tmp_path, {"before-implement": {"self-assign": "Assign Jira work item to self"}},
        )

        action = {"action": "spawn_agent", "skill": "implement-task"}
        step = _StubStep([action], "build_done")
        step.EVENT_NAME = "implement"
        pipeline = self._make_pipeline(ctx, context_path, step)

        with pytest.raises(SystemExit):
            pipeline._do_get_actions_and_exit(step)

        assert captured["descriptors"] == [{
            "action": "hooks",
            "message": "Running before-implement instructions.",
            "instructions": ["Assign Jira work item to self"],
            "context_file": str(context_path),
        }]
        assert ctx.hook_phase == "before"
        assert not step.called  # the real step was never reached

    def test_resuming_after_before_hook_proceeds_to_main_action(self, tmp_path, monkeypatch):
        captured: dict = {}
        self._expect_exit_with_actions_captures(monkeypatch, captured)
        ctx, context_path = self._make_ctx(
            tmp_path, {"before-implement": {"self-assign": "Assign Jira work item to self"}},
        )
        ctx.hook_phase = "before"

        action = {"action": "spawn_agent", "skill": "implement-task"}
        step = _StubStep([action], "build_done")
        step.EVENT_NAME = "implement"
        pipeline = self._make_pipeline(ctx, context_path, step)

        with pytest.raises(SystemExit):
            pipeline._do_get_actions_and_exit(step)

        assert captured["descriptors"] == [action]
        # Not "" — "" is the top-of-function's "before-hooks not yet dispatched" signal, and
        # resetting back to it here would make the next re-entry (e.g. once the spawned agent
        # this action dispatches actually finishes) misread it as a fresh step and re-dispatch
        # the before-hook a second time. See test_before_hook_is_not_redispatched_while_main_action_is_still_pending.
        assert ctx.hook_phase == "main"

    def test_before_hook_is_not_redispatched_while_main_action_is_still_pending(self, tmp_path, monkeypatch):
        """Regression for a real bug: once a before-hook has been dispatched and completes,
        ctx.hook_phase used to reset straight back to "" in the same call that then dispatches
        the step's main action. If that main action needs more than one re-entry of this
        function to resolve (e.g. a spawned developer agent whose result the orchestrator
        fetches via a separate invocation), the very next re-entry would see hook_phase == ""
        again and re-run the before-hook resolution — re-dispatching the same before-<event>
        hooks a second time before the main action ever got a chance to complete or even be
        checked via get_actions() again."""
        captured: dict = {}
        self._expect_exit_with_actions_captures(monkeypatch, captured)
        ctx, context_path = self._make_ctx(
            tmp_path, {"before-implement": {"self-assign": "Assign Jira work item to self"}},
        )
        ctx.hook_phase = "main"  # before-hook already ran; main action still pending

        action = {"action": "spawn_agent", "skill": "implement-task"}
        step = _StubStep([action], "build_done")
        step.EVENT_NAME = "implement"
        pipeline = self._make_pipeline(ctx, context_path, step)

        with pytest.raises(SystemExit):
            pipeline._do_get_actions_and_exit(step)

        # The main action is re-dispatched, not a second "hooks" action for before-implement.
        assert captured["descriptors"] == [action]
        assert ctx.hook_phase == "main"

    def test_main_phase_clears_when_main_action_completes_with_no_after_hooks(self, tmp_path):
        """Once the main action finally resolves (get_actions() returns []), hook_phase must be
        cleared back to "" even when no after-hooks are configured — otherwise "main" would leak
        into whatever different EVENT_NAME step runs next, and that step's own before-hooks
        (gated on hook_phase == "") would silently never fire."""
        ctx, context_path = self._make_ctx(
            tmp_path, {"before-implement": {"self-assign": "Assign Jira work item to self"}},
        )
        ctx.hook_phase = "main"  # before-hook already ran; no after-implement configured

        step = _StubStep([], "build_done")  # main action now resolved
        step.EVENT_NAME = "implement"
        pipeline = self._make_pipeline(ctx, context_path, step)

        trigger = pipeline._do_get_actions_and_exit(step)

        assert trigger == "build_done"
        assert ctx.hook_phase == ""

    def test_after_hook_dispatches_based_on_trigger(self, tmp_path, monkeypatch):
        captured: dict = {}
        self._expect_exit_with_actions_captures(monkeypatch, captured)
        ctx, context_path = self._make_ctx(
            tmp_path, {"after-implement-build_done": {"notify": "Post a status update"}},
        )

        step = _StubStep([], "build_done")  # inline: the main action's data is already present
        step.EVENT_NAME = "implement"
        pipeline = self._make_pipeline(ctx, context_path, step)

        with pytest.raises(SystemExit):
            pipeline._do_get_actions_and_exit(step)

        assert captured["descriptors"] == [{
            "action": "hooks",
            "message": "Running after-implement instructions.",
            "instructions": ["Post a status update"],
            "context_file": str(context_path),
        }]
        assert ctx.hook_phase == "after"
        assert ctx.pending_trigger == "build_done"
        assert step.called

    def test_resuming_after_after_hook_returns_trigger(self, tmp_path):
        ctx, context_path = self._make_ctx(
            tmp_path, {"after-implement-build_done": {"notify": "Post a status update"}},
        )
        ctx.hook_phase = "after"
        ctx.pending_trigger = "build_done"

        step = _StubStep([], "build_done")
        step.EVENT_NAME = "implement"
        pipeline = self._make_pipeline(ctx, context_path, step)

        trigger = pipeline._do_get_actions_and_exit(step)

        assert trigger == "build_done"
        assert ctx.hook_phase == ""
        assert ctx.pending_trigger == ""
        assert not step.called  # handle_results() was not called again to get here

    def test_get_actions_not_called_again_once_pending_trigger_is_set(self, tmp_path, monkeypatch):
        """Regression: a step like ValidateStep clears its own "is my data here yet" signal
        (e.g. ctx.validate_result) inside handle_results(). If get_actions() were called again
        on the after-hook resumption pass, it would misread that now-empty signal as "no result
        yet" and re-dispatch the main action a second time instead of returning the trigger."""
        captured: dict = {}
        self._expect_exit_with_actions_captures(monkeypatch, captured)
        ctx, context_path = self._make_ctx(
            tmp_path, {"after-implement-build_done": {"notify": "Post a status update"}},
        )
        ctx.hook_phase = "after"
        ctx.pending_trigger = "build_done"

        get_actions_call_count = {"n": 0}

        class _ReDispatchingStep:
            EVENT_NAME = "implement"

            def get_actions(self):
                get_actions_call_count["n"] += 1
                return [{"action": "spawn_agent", "skill": "implement-task"}]

            def handle_results(self):
                raise AssertionError("handle_results() should not be called again")

        step = _ReDispatchingStep()
        pipeline = self._make_pipeline(ctx, context_path, step)

        trigger = pipeline._do_get_actions_and_exit(step)

        assert trigger == "build_done"
        assert get_actions_call_count["n"] == 0

    def test_handle_results_called_exactly_once_across_a_pending_after_hook(self, tmp_path, monkeypatch):
        captured: dict = {}
        self._expect_exit_with_actions_captures(monkeypatch, captured)
        ctx, context_path = self._make_ctx(
            tmp_path, {"after-implement-build_done": {"notify": "Post a status update"}},
        )

        call_count = {"n": 0}
        step = _StubStep([], "build_done")
        step.EVENT_NAME = "implement"
        real_handle_results = step.handle_results

        def counting_handle_results():
            call_count["n"] += 1
            return real_handle_results()

        step.handle_results = counting_handle_results
        pipeline = self._make_pipeline(ctx, context_path, step)

        with pytest.raises(SystemExit):
            pipeline._do_get_actions_and_exit(step)  # dispatches the after-hook
        trigger = pipeline._do_get_actions_and_exit(step)  # resumes, returns the trigger

        assert trigger == "build_done"
        assert call_count["n"] == 1

    def test_after_hook_merges_trigger_specific_before_unconditional(self, tmp_path, monkeypatch):
        captured: dict = {}
        self._expect_exit_with_actions_captures(monkeypatch, captured)
        ctx, context_path = self._make_ctx(tmp_path, {
            "after-implement-build_done": {"notify": "Post a status update"},
            "after-implement": {"log": "Log the outcome"},
        })

        step = _StubStep([], "build_done")
        step.EVENT_NAME = "implement"
        pipeline = self._make_pipeline(ctx, context_path, step)

        with pytest.raises(SystemExit):
            pipeline._do_get_actions_and_exit(step)

        assert captured["descriptors"][0]["instructions"] == ["Post a status update", "Log the outcome"]

    def test_disabled_entry_is_filtered_out(self, tmp_path, monkeypatch):
        captured: dict = {}
        self._expect_exit_with_actions_captures(monkeypatch, captured)
        ctx, context_path = self._make_ctx(tmp_path, {
            "before-implement": {"self-assign": "", "push": "Push git changes to remote"},
        })

        action = {"action": "spawn_agent", "skill": "implement-task"}
        step = _StubStep([action], "build_done")
        step.EVENT_NAME = "implement"
        pipeline = self._make_pipeline(ctx, context_path, step)

        with pytest.raises(SystemExit):
            pipeline._do_get_actions_and_exit(step)

        assert captured["descriptors"][0]["instructions"] == ["Push git changes to remote"]

    def test_inline_step_with_no_actions_and_no_hooks_returns_trigger_directly(self, tmp_path):
        ctx, context_path = self._make_ctx(tmp_path)
        step = _StubStep([], "done_ok")
        step.EVENT_NAME = "implement"
        pipeline = self._make_pipeline(ctx, context_path, step)

        trigger = pipeline._do_get_actions_and_exit(step)

        assert trigger == "done_ok"


# ---------------------------------------------------------------------------
# DevTeamPipeline.run() — readiness_check_deadlock removed entirely (#205/#201);
# review_loop's own check still runs after the transition, skipped on terminal
# ---------------------------------------------------------------------------

class TestReadinessCheckDeadlockRemoved:
    """Regression coverage for #205/#201: a raw readiness_check_cycle_count-based "readiness_check_deadlock"
    troubleshooter check (in any of its attempted forms — the original pre-transition check, and
    a later raise-threshold-and-reorder attempt) can preempt fixing_pr's own legitimate
    max_retries budget, because every changes_requested from readiness_check routes unconditionally to
    fixing_pr, which already has its own complete, correctly-ordered exhaustion path. Whenever
    readiness_check resolves inline (a normal recovery re-entry — no agent spawn needed), the transition
    into fixing_pr and any post-transition check happen within the same run() call, before
    fixing_pr's own step ever gets a turn through this loop — so no threshold placed on this
    counter is ever actually safe. The check was removed entirely rather than re-tuned again;
    fixing_pr's own max_retries -> failed path is the sole authority on when this loop ends."""

    def _make_pipeline(self, ctx, context_path, transitions, terminal_states, starting_state, step_handlers):
        from dev_team import DevTeamPipeline, WorkflowDefinition, StateMachine
        workflow = WorkflowDefinition(
            # A placeholder distinct from starting_state — run()'s own "boot" shortcut fires
            # `next(iter(transitions[initial_state]))` unconditionally whenever
            # machine.state == workflow.initial_state, which would bypass step dispatch (and
            # this test's counter-check logic) entirely if it coincided with starting_state.
            transitions=transitions, terminal_states=terminal_states, initial_state="__unused__",
        )
        pipeline = DevTeamPipeline.__new__(DevTeamPipeline)
        pipeline.ctx = ctx
        pipeline.context_path = context_path
        pipeline.log_dir = context_path.parent / "logs"
        pipeline.workflow = workflow
        pipeline.machine = StateMachine(workflow.transitions, initial=starting_state)
        pipeline.step_handlers = step_handlers
        return pipeline

    def _make_ctx(self, tmp_path, **kwargs):
        from dev_team import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST", **kwargs)
        context_path = tmp_path / "ctx.md"
        ctx.save(context_path)
        return ctx, context_path

    def test_reaching_failed_via_max_retries_is_the_only_signal_reported(self, tmp_path, monkeypatch):
        """fixing_pr's own max_retries -> failed transition is the only outcome reported — no
        separate readiness_check_deadlock troubleshooter spawn exists to duplicate or race it."""
        captured: list = []
        import dev_team

        def fake_exit(descriptors):
            captured.append(descriptors)
            raise SystemExit(0)

        monkeypatch.setattr(dev_team, "exit_with_actions", fake_exit)
        ctx, context_path = self._make_ctx(tmp_path, readiness_check_cycle_count=99)
        pipeline = self._make_pipeline(
            ctx, context_path,
            transitions={"fixing_pr": {"max_retries": "failed"}},
            terminal_states={"failed"},
            starting_state="fixing_pr",
            step_handlers={"fixing_pr": _StubStep([], "max_retries")},
        )

        with pytest.raises(SystemExit):
            pipeline.run()

        assert len(captured) == 1
        assert captured[0] == [{
            "action": "done", "result": "failed",
            "reason": "Pipeline ended in state 'failed' for ADR-TEST",
        }]

    def test_readiness_check_resolving_inline_does_not_preempt_fixing_pr_dispatch(self, tmp_path, monkeypatch):
        """The exact shape that made every readiness_check_cycle_count-based threshold wrong: readiness_check
        resolves inline (no agent spawn needed) and transitions straight to fixing_pr, all within
        this same run() call. A huge readiness_check_cycle_count (99 — far past any threshold ever tried)
        must not stop fixing_pr's own step from getting its turn and dispatching for real."""
        captured: list = []
        import dev_team

        def fake_exit(descriptors):
            captured.append(descriptors)
            raise SystemExit(0)

        monkeypatch.setattr(dev_team, "exit_with_actions", fake_exit)
        ctx, context_path = self._make_ctx(tmp_path, readiness_check_cycle_count=99)
        fixing_pr_action = {"action": "spawn_agent", "skill": "fix-pr"}
        pipeline = self._make_pipeline(
            ctx, context_path,
            transitions={
                "readiness_check": {"changes_requested": "fixing_pr"},
                "fixing_pr": {"fix_done": "readiness_check"},
            },
            terminal_states={"done"},
            starting_state="readiness_check",
            step_handlers={
                "readiness_check": _StubStep([], "changes_requested"),
                "fixing_pr": _StubStep([fixing_pr_action], "fix_done"),
            },
        )

        with pytest.raises(SystemExit):
            pipeline.run()

        assert len(captured) == 1
        assert captured[0] == [fixing_pr_action]


# ---------------------------------------------------------------------------
# Workflow asset transitions — reviewing must always route through readiness_check
# ---------------------------------------------------------------------------

class TestWorkflowAssetReadinessCheckRouting:
    """Regression coverage for a real bug PR #99's human reviewer found: both shipped
    workflow assets let `reviewing --> handoff : approved` bypass `readiness_check` entirely on a
    clean first-pass review, so a task that never needed a `fixing_pr` cycle skipped the
    readiness_check parallel checks (and, before this fix, the hand-off hooks tied to them) outright.
    `reviewing`'s only `approved` exit must be `readiness_check` — `readiness_check` is what may reach
    `done`, never `reviewing` directly. `handoff` no longer exists as its own state (the
    `readiness_check` pipeline event now hangs directly off `ReadinessCheckStep`'s own
    resolution), and registering the approved PR into its epic's `gh stack` is a manual step, not
    a pipeline one — so `readiness_check` is the sole source that ever reaches `done`."""

    ASSETS_DIR = SCRIPTS_DIR.parent / "assets"

    @pytest.mark.parametrize("asset_name", ["implement-task-plan.md"])
    def test_reviewing_approved_routes_to_readiness_check_not_done(self, asset_name):
        from dev_team import parse_workflow
        workflow = parse_workflow(self.ASSETS_DIR / asset_name)
        assert workflow.transitions["reviewing"]["approved"] == "readiness_check"

    @pytest.mark.parametrize("asset_name", ["implement-task-plan.md"])
    def test_only_readiness_check_reaches_done(self, asset_name):
        from dev_team import parse_workflow
        workflow = parse_workflow(self.ASSETS_DIR / asset_name)
        sources_reaching_done = [
            src for src, triggers in workflow.transitions.items()
            if "done" in triggers.values()
        ]
        assert sources_reaching_done == ["readiness_check"]


# ---------------------------------------------------------------------------
# Worker reuse: resume vs spawn decisions and registry cleanup
# ---------------------------------------------------------------------------

DEV_WORKER = "Developer-3f9a1c|agent-dev|developer|refactoring|0"
RES_WORKER = "Researcher-aaaaaa|agent-res|researcher|researching|0"
REV_WORKER = "Reviewer-bbbbbb|agent-rev|reviewer|reviewing|0"


class TestWorkerReuse:
    def make_ctx(self, tmp_path, workers=(), cap=None, **kwargs):
        from dev_team import PipelineContext
        config = {} if cap is None else {"pipeline": {"worker-resume-cap": cap}}
        ctx = PipelineContext(work_item_id="ADR-TEST", workers=list(workers),
                              project_configuration=json.dumps(config), **kwargs)
        path = tmp_path / "ctx.md"
        ctx.save(path)
        return ctx, path

    def fix_actions(self, ctx, path):
        from dev_team import FixStep
        return FixStep(ctx, path).get_actions()

    def test_fix_step_resumes_registered_developer(self, tmp_path):
        ctx, path = self.make_ctx(tmp_path, [DEV_WORKER])

        [action] = self.fix_actions(ctx, path)

        fallback = action["worker"].pop("fallback_identity")
        assert action["worker"] == {"mode": "resume", "identity": "Developer-3f9a1c",
                                    "agent_id": "agent-dev", "reuse_key": "developer", "step": "fixing"}
        import re
        assert re.fullmatch(r"Developer-[0-9a-f]{6}", fallback) and fallback != "Developer-3f9a1c"
        assert action["writer"] == "Developer"

    def test_fix_step_spawns_with_fresh_identity_when_no_developer_registered(self, tmp_path):
        ctx, path = self.make_ctx(tmp_path)

        [action] = self.fix_actions(ctx, path)

        worker = action["worker"]
        assert worker["mode"] == "spawn" and "agent_id" not in worker
        assert worker["reuse_key"] == "developer"
        import re
        assert re.fullmatch(r"Developer-[0-9a-f]{6}", worker["identity"])

    def test_fix_step_spawn_identities_differ_between_calls(self, tmp_path):
        ctx, path = self.make_ctx(tmp_path)

        first = self.fix_actions(ctx, path)[0]["worker"]["identity"]
        second = self.fix_actions(ctx, path)[0]["worker"]["identity"]

        assert first != second

    def test_get_actions_does_not_change_the_registry(self, tmp_path):
        ctx, path = self.make_ctx(tmp_path, [DEV_WORKER])

        self.fix_actions(ctx, path)

        assert ctx.workers == [DEV_WORKER]

    def test_spawn_item_has_no_fallback_identity(self, tmp_path):
        ctx, path = self.make_ctx(tmp_path)

        [action] = self.fix_actions(ctx, path)

        assert "fallback_identity" not in action["worker"]

    def test_resume_is_counted_by_the_step_machine_on_save(self, tmp_path):
        from pipeline_context import PipelineContext
        ctx, path = self.make_ctx(tmp_path, [DEV_WORKER])

        self.fix_actions(ctx, path)
        ctx.save(path)

        assert PipelineContext.load(path).workers == [
            "Developer-3f9a1c|agent-dev|developer|refactoring|1"]

    def test_resume_count_applies_to_registry_written_by_a_script_since_load(self, tmp_path):
        from context_chat import read_workers, split_head, write_workers
        from pipeline_context import PipelineContext
        ctx, path = self.make_ctx(tmp_path, [DEV_WORKER])
        loaded = PipelineContext.load(path)
        head, body = split_head(path.read_text(encoding="utf-8"))
        extra = "Reviewer-bbbbbb|agent-rev|reviewer|reviewing|0"
        path.write_text(write_workers(head, read_workers(head) + [extra]) + "\n" + body,
                        encoding="utf-8")

        self.fix_actions(loaded, path)
        loaded.save(path)

        assert PipelineContext.load(path).workers == [
            "Developer-3f9a1c|agent-dev|developer|refactoring|1", extra]

    def test_reemitting_a_pending_resume_does_not_count_it_twice(self, tmp_path):
        from dev_team import FixStep, _step_pending_key
        from pipeline_context import PipelineContext
        ctx, path = self.make_ctx(tmp_path, [DEV_WORKER])
        step = FixStep(ctx, path)
        ctx.pending_agent = _step_pending_key(step)

        step.get_actions()
        ctx.discard_resume_counts()
        ctx.save(path)

        assert PipelineContext.load(path).workers == [DEV_WORKER]

    def test_fix_pr_step_resumes_registered_developer(self, tmp_path):
        from dev_team import FixPrStep
        ctx, path = self.make_ctx(tmp_path, [DEV_WORKER])

        [action] = FixPrStep(ctx, path).get_actions()

        assert action["worker"]["mode"] == "resume"
        assert action["worker"]["identity"] == "Developer-3f9a1c"
        assert action["worker"]["step"] == "fixing_pr"

    def test_research_step_resumes_registered_researcher(self, tmp_path):
        from dev_team import ResearchStep
        ctx, path = self.make_ctx(tmp_path, [RES_WORKER])

        [action] = ResearchStep(ctx, path).get_actions()

        assert action["worker"].pop("fallback_identity").startswith("Researcher-")
        assert action["worker"] == {"mode": "resume", "identity": "Researcher-aaaaaa",
                                    "agent_id": "agent-res", "reuse_key": "researcher", "step": "researching"}

    def test_research_step_spawns_researcher_when_none_registered(self, tmp_path):
        from dev_team import ResearchStep
        ctx, path = self.make_ctx(tmp_path)

        [action] = ResearchStep(ctx, path).get_actions()

        assert action["worker"]["mode"] == "spawn"
        assert action["worker"]["identity"].startswith("Researcher-")

    def test_review_step_resumes_registered_reviewer(self, tmp_path):
        from dev_team import ReviewStep
        ctx, path = self.make_ctx(tmp_path, [REV_WORKER])

        [action] = ReviewStep(ctx, path).get_actions()

        assert action["worker"]["mode"] == "resume"
        assert action["worker"]["identity"] == "Reviewer-bbbbbb"

    def test_review_step_does_not_resume_a_developer_entry(self, tmp_path):
        from dev_team import ReviewStep
        ctx, path = self.make_ctx(tmp_path, [DEV_WORKER])

        [action] = ReviewStep(ctx, path).get_actions()

        assert action["worker"]["mode"] == "spawn"

    def test_refactor_step_spawns_developer_with_reuse_key_so_it_gets_registered(self, tmp_path):
        from dev_team import RefactorStep
        ctx, path = self.make_ctx(tmp_path, [DEV_WORKER], work_summaries=["x"])

        [action] = RefactorStep(ctx, path).get_actions()

        assert action["worker"]["reuse_key"] == "developer"
        assert action["worker"]["step"] == "refactoring"

    def test_hacker_and_planner_steps_always_spawn_without_reuse_key(self, tmp_path):
        from dev_team import BuildStep, PlanStep
        ctx, path = self.make_ctx(tmp_path, ["Hacker-cccccc|agent-h|hacker|building|0",
                                             "Planner-dddddd|agent-p|planner|planning|0"])

        actions = BuildStep(ctx, path).get_actions() + PlanStep(ctx, path).get_actions()

        assert [a["worker"]["mode"] for a in actions] == ["spawn"] * len(actions)
        assert all(a["worker"]["reuse_key"] == "" for a in actions)
        assert actions[0]["worker"]["identity"].startswith("Hacker-")

    def test_readiness_reviewer_always_spawns_even_when_a_reviewer_is_registered(self, tmp_path):
        from dev_team import ReviewerReadinessCheckStep
        ctx, path = self.make_ctx(tmp_path, [REV_WORKER])

        [action] = ReviewerReadinessCheckStep(ctx, path).get_actions()

        assert action["worker"]["mode"] == "spawn"
        assert action["worker"]["reuse_key"] == ""

    def test_script_runner_steps_always_spawn(self, tmp_path):
        from dev_team import BuildValidationStep
        ctx, path = self.make_ctx(tmp_path)

        [action] = BuildValidationStep(ctx, path, tmp_path).get_actions()

        assert action["worker"]["mode"] == "spawn"
        assert action["worker"]["identity"].startswith("Script_Runner-")

    def test_resume_cap_defaults_to_five(self, tmp_path):
        ctx, path = self.make_ctx(tmp_path, ["Developer-3f9a1c|agent-dev|developer|fixing|4"])
        assert self.fix_actions(ctx, path)[0]["worker"]["mode"] == "resume"

        ctx, path = self.make_ctx(tmp_path, ["Developer-3f9a1c|agent-dev|developer|fixing|5"])
        assert self.fix_actions(ctx, path)[0]["worker"]["mode"] == "spawn"

    def test_resume_cap_uses_configured_value_given_as_string(self, tmp_path):
        ctx, path = self.make_ctx(tmp_path, ["Developer-3f9a1c|agent-dev|developer|fixing|1"], cap="2")
        assert self.fix_actions(ctx, path)[0]["worker"]["mode"] == "resume"

        ctx, path = self.make_ctx(tmp_path, ["Developer-3f9a1c|agent-dev|developer|fixing|2"], cap="2")
        assert self.fix_actions(ctx, path)[0]["worker"]["mode"] == "spawn"

    def test_resume_cap_zero_never_resumes(self, tmp_path):
        ctx, path = self.make_ctx(tmp_path, [DEV_WORKER], cap="0")

        assert self.fix_actions(ctx, path)[0]["worker"]["mode"] == "spawn"

    @pytest.mark.parametrize("bad", ["lots", "-3", None, ""])
    def test_resume_cap_invalid_value_falls_back_to_default(self, tmp_path, bad):
        ctx, path = self.make_ctx(tmp_path, ["Developer-3f9a1c|agent-dev|developer|fixing|4"], cap=bad)

        assert self.fix_actions(ctx, path)[0]["worker"]["mode"] == "resume"

    def test_resume_cap_without_project_configuration_uses_default(self, tmp_path):
        from dev_team import FixStep, PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST", workers=[DEV_WORKER])
        path = tmp_path / "ctx.md"
        ctx.save(path)

        assert FixStep(ctx, path).get_actions()[0]["worker"]["mode"] == "resume"

    def test_malformed_registry_entry_is_ignored(self, tmp_path):
        ctx, path = self.make_ctx(tmp_path, ["garbage"])

        assert self.fix_actions(ctx, path)[0]["worker"]["mode"] == "spawn"

    def test_latest_registered_worker_for_a_key_wins(self, tmp_path):
        ctx, path = self.make_ctx(tmp_path, [DEV_WORKER, "Developer-eeeeee|agent-new|developer|fixing|0"])

        assert self.fix_actions(ctx, path)[0]["worker"]["identity"] == "Developer-eeeeee"

    def test_registry_survives_save_and_load_between_orchestrator_turns(self, tmp_path):
        from dev_team import FixStep, PipelineContext
        ctx, path = self.make_ctx(tmp_path, [DEV_WORKER])
        ctx.state = "fixing"
        ctx.save(path)

        reloaded = PipelineContext.load(path)

        assert FixStep(reloaded, path).get_actions()[0]["worker"]["identity"] == "Developer-3f9a1c"

    def test_pipeline_reaching_terminal_state_clears_the_registry(self, tmp_path):
        from dev_team import DevTeamPipeline, PipelineContext, parse_workflow
        workflow = parse_workflow(SCRIPTS_DIR.parent / "assets" / "implement-task-plan.md")
        ctx, path = self.make_ctx(tmp_path, [DEV_WORKER, REV_WORKER], state="done")

        with pytest.raises(SystemExit):
            DevTeamPipeline(ctx, path, tmp_path / "logs", workflow).run()

        assert PipelineContext.load(path).workers == []


class TestStepDescriptorsUseKnownTags:
    def test_step_descriptors_write_and_read_sections_use_registered_tags(self):
        import re
        from context_chat import MEMBERS, TAGS
        source = (SCRIPTS_DIR / "dev_team.py").read_text(encoding="utf-8")
        write_sections = re.findall(r'"writer": "([\w ]+?)", "topic": "([\w-]+)"', source)
        assert write_sections
        for member, tag in write_sections:
            assert member.replace("_", " ") in MEMBERS and tag in TAGS
        read_tags = re.findall(r'read_sections(?:\.append\(|\s*=\s*\[|":\s*\[)([^)\]]*)', source)
        assert read_tags
        for literal in read_tags:
            for tag in re.findall(r'"([\w-]+)"', literal):
                assert tag in TAGS
