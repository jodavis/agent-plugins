"""Tests for pipeline_context.py — the PipelineContext dataclass and its
save()/load() persistence to/from a markdown file with YAML-ish frontmatter
plus named '<!-- section:Name -->' body sections.

Covers:
- Known frontmatter field defaults and save/load round-trips
- extra_frontmatter preservation for unrecognized frontmatter keys
- Known body sections, written only when non-empty and read back by load()
- The new 'Project Configuration' section (first section, before Workspace Setup)
- Logs section write-only behavior
- started/last_updated parse-failure fallback
- _parse_frontmatter / _parse_sections standalone helper behaviors
"""

import datetime
import time
from pathlib import Path

import pytest


# ---------------------------------------------------------------------------
# PipelineContext construction defaults
# ---------------------------------------------------------------------------

class TestPipelineContextDefaults:
    def make_sut(self, **kwargs):
        from pipeline_context import PipelineContext
        return PipelineContext(work_item_id="ADR-TEST", **kwargs)

    def test_construction_with_only_work_item_id_uses_defaults_for_all_other_fields(self):
        ctx = self.make_sut()

        assert ctx.work_item_id == "ADR-TEST"
        assert ctx.spec_path == ""
        assert ctx.state == "init"
        assert ctx.fix_iteration == 0
        assert ctx.review_fix_iteration == 0
        assert ctx.pr_url == ""
        assert ctx.build_log == ""
        assert ctx.test_log == ""
        assert ctx.readiness_check_cycle_count == 0
        assert ctx.consecutive_failures == 0
        assert ctx.review_cycle_count == 0
        assert ctx.troubleshooter_input == ""
        assert ctx.pending_agent == ""
        assert ctx.hook_phase == ""
        assert ctx.pending_trigger == ""
        assert ctx.project_configuration == ""
        assert isinstance(ctx.started, datetime.datetime)
        assert isinstance(ctx.last_updated, datetime.datetime)


# ---------------------------------------------------------------------------
# save() / load() round trip for known frontmatter fields
# ---------------------------------------------------------------------------

class TestPipelineContextSaveLoadRoundTrip:
    def make_sut(self, **kwargs):
        from pipeline_context import PipelineContext
        return PipelineContext(work_item_id="ADR-TEST", **kwargs)

    def test_save_then_load_roundtrips_all_known_scalar_frontmatter_fields(self, tmp_path):
        # Arrange
        from pipeline_context import PipelineContext
        ctx = self.make_sut(
            spec_path="_spec_Foo.md",
            state="researching",
            fix_iteration=2,
            review_fix_iteration=1,
            pr_url="https://github.com/example/pr/1",
            build_log="build.log",
            test_log="test.log",
            readiness_check_cycle_count=3,
            consecutive_failures=1,
            review_cycle_count=4,
            troubleshooter_input="some input",
            pending_agent="researcher",
            hook_phase="before",
            pending_trigger="impl_done",
        )
        path = tmp_path / "ctx.md"

        # Act
        ctx.save(path)
        loaded = PipelineContext.load(path)

        # Assert
        assert loaded.work_item_id == "ADR-TEST"
        assert loaded.spec_path == "_spec_Foo.md"
        assert loaded.state == "researching"
        assert loaded.fix_iteration == 2
        assert loaded.review_fix_iteration == 1
        assert loaded.pr_url == "https://github.com/example/pr/1"
        assert loaded.build_log == "build.log"
        assert loaded.test_log == "test.log"
        assert loaded.readiness_check_cycle_count == 3
        assert loaded.consecutive_failures == 1
        assert loaded.review_cycle_count == 4
        assert loaded.troubleshooter_input == "some input"
        assert loaded.pending_agent == "researcher"
        assert loaded.hook_phase == "before"
        assert loaded.pending_trigger == "impl_done"

    def test_save_then_load_roundtrips_started_and_last_updated_timestamps(self, tmp_path):
        # Arrange
        from pipeline_context import PipelineContext
        ctx = self.make_sut()
        path = tmp_path / "ctx.md"

        # Act
        ctx.save(path)
        loaded = PipelineContext.load(path)

        # Assert
        assert loaded.started == ctx.started
        assert loaded.last_updated == ctx.last_updated

    def test_save_then_load_roundtrips_default_empty_string_scalar_frontmatter_fields(self, tmp_path):
        # Arrange
        from pipeline_context import PipelineContext
        ctx = self.make_sut()
        path = tmp_path / "ctx.md"

        # Act
        ctx.save(path)
        loaded = PipelineContext.load(path)

        # Assert
        assert loaded.spec_path == ""
        assert loaded.pr_url == ""
        assert loaded.build_log == ""
        assert loaded.test_log == ""
        assert loaded.troubleshooter_input == ""
        assert loaded.pending_agent == ""
        assert loaded.hook_phase == ""
        assert loaded.pending_trigger == ""


# ---------------------------------------------------------------------------
# save() side effects: parent directory creation, last_updated bump, heading
# ---------------------------------------------------------------------------

class TestPipelineContextResearchFrontmatter:
    def make_sut(self, **kwargs):
        from pipeline_context import PipelineContext
        return PipelineContext(work_item_id="add-widget-export", **kwargs)

    def test_save_then_load_roundtrips_research_frontmatter_fields(self, tmp_path):
        # Arrange
        from pipeline_context import PipelineContext
        ctx = self.make_sut(
            tracked_work_item=False,
            plan_file="/home/u/.claude/plans/widget.md",
            source_checkout="/workspaces/repo",
            spec_source="plan",
            spec_approval="pending",
        )
        path = tmp_path / "ctx.md"

        # Act
        ctx.save(path)
        loaded = PipelineContext.load(path)

        # Assert
        assert loaded.tracked_work_item is False
        assert loaded.plan_file == "/home/u/.claude/plans/widget.md"
        assert loaded.source_checkout == "/workspaces/repo"
        assert loaded.spec_source == "plan"
        assert loaded.spec_approval == "pending"

    def test_load_context_file_without_research_fields_defaults_to_tracked_work_item(self, tmp_path):
        """Context files written before the researching state existed (and by
        init-context-file.py's template with blank values) keep today's behavior."""
        # Arrange
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        path.write_text(
            "---\nwork_item_id: ADR-1\nstate: planning\ntracked_work_item:\n---\n\n# ADR-1\n",
            encoding="utf-8",
        )

        # Act
        loaded = PipelineContext.load(path)

        # Assert
        assert loaded.tracked_work_item is True


class TestPipelineContextSaveCreatesParentDirectory:
    def make_sut(self, **kwargs):
        from pipeline_context import PipelineContext
        return PipelineContext(work_item_id="ADR-TEST", **kwargs)

    def test_save_to_path_with_missing_parent_directory_creates_it_and_writes_file(self, tmp_path):
        # Arrange
        ctx = self.make_sut()
        path = tmp_path / "nested" / "subdir" / "ctx.md"

        # Act
        ctx.save(path)

        # Assert
        assert path.exists()


class TestPipelineContextSaveBumpsLastUpdated:
    def make_sut(self, **kwargs):
        from pipeline_context import PipelineContext
        return PipelineContext(work_item_id="ADR-TEST", **kwargs)

    def test_save_updates_last_updated_to_current_time_on_each_call(self, tmp_path):
        # Arrange
        ctx = self.make_sut()
        original_last_updated = ctx.last_updated
        path = tmp_path / "ctx.md"
        time.sleep(0.01)

        # Act
        ctx.save(path)

        # Assert
        assert ctx.last_updated > original_last_updated


class TestPipelineContextSaveWritesHeading:
    def make_sut(self, **kwargs):
        from pipeline_context import PipelineContext
        return PipelineContext(work_item_id="ADR-TEST", **kwargs)

    def test_save_writes_work_item_id_heading_after_frontmatter(self, tmp_path):
        # Arrange
        ctx = self.make_sut()
        path = tmp_path / "ctx.md"

        # Act
        ctx.save(path)

        # Assert
        text = path.read_text(encoding="utf-8")
        assert "# ADR-TEST Dev Team Context" in text



# ---------------------------------------------------------------------------
# extra_frontmatter preservation for unrecognized frontmatter keys
# ---------------------------------------------------------------------------

class TestPipelineContextExtraFrontmatter:
    def make_sut(self, **kwargs):
        from pipeline_context import PipelineContext
        return PipelineContext(work_item_id="ADR-TEST", **kwargs)

    def test_prepopulated_extra_frontmatter_field_survives_save_load_roundtrip(self, tmp_path):
        # Arrange
        from pipeline_context import PipelineContext
        ctx = self.make_sut(extra_frontmatter={"base_branch": "main"})
        path = tmp_path / "ctx.md"

        # Act
        ctx.save(path)
        loaded = PipelineContext.load(path)

        # Assert
        assert loaded.extra_frontmatter["base_branch"] == "main"

    def _inject_frontmatter_line(self, path: Path, line: str) -> None:
        """Insert a raw line into the frontmatter block, just before the closing '---'."""
        lines = path.read_text(encoding="utf-8").split("\n")
        closing_idx = lines.index("---", 1)
        lines.insert(closing_idx, line)
        path.write_text("\n".join(lines), encoding="utf-8")

    @pytest.mark.parametrize(
        "injected_line",
        [
            pytest.param("working_branch: feature/ADR-335-foo", id="unknown_scalar_field"),
            pytest.param("extra_list:\n- alpha\n- beta", id="unknown_list_valued_field"),
        ],
    )
    def test_unknown_field_written_directly_survives_load_save_roundtrip(self, tmp_path, injected_line):
        # Arrange: simulate a frontmatter key PipelineContext doesn't declare as a
        # named field, written directly (e.g. via Edit) rather than through save().
        # Covers both a plain scalar value and a multi-line YAML list ('- item') value.
        from pipeline_context import PipelineContext
        ctx = self.make_sut()
        path = tmp_path / "ctx.md"
        ctx.save(path)
        self._inject_frontmatter_line(path, injected_line)

        # Act
        loaded = PipelineContext.load(path)
        loaded.save(path)

        # Assert
        resaved_text = path.read_text(encoding="utf-8")
        assert injected_line in resaved_text


# ---------------------------------------------------------------------------
# Known body sections, written only when non-empty and read back by load()
# ---------------------------------------------------------------------------

class TestPipelineContextBodySections:
    def make_sut(self, **kwargs):
        from pipeline_context import PipelineContext
        return PipelineContext(work_item_id="ADR-TEST", **kwargs)

    @pytest.mark.parametrize(
        "field_name, value",
        [
            pytest.param("workspace_setup", "Cloned repo to /tmp/workspace", id="workspace_setup"),
            pytest.param("brief", "Implement the frobnicator using the widget API.", id="brief"),
            pytest.param("project_configuration", "work_tracking: jira", id="project_configuration"),
            pytest.param("review_notes", "Please rename this variable.", id="review_notes"),
            pytest.param("last_failure", "Build failed: missing dependency.", id="last_failure"),
            pytest.param("readiness_check_review", "Looks good, approved.", id="readiness_check_review"),
            pytest.param("readiness_check_research", "Checked prior readiness-check cycles for regressions.", id="readiness_check_research"),
            pytest.param("readiness_check_build_result", "Build passed on readiness-check attempt 2.", id="readiness_check_build_result"),
            pytest.param("validate_result", "All exit criteria satisfied.", id="validate_result"),
            pytest.param("refactor_summary", "Renamed types to match naming convention.", id="refactor_summary"),
            pytest.param("spec_research", 'Found it.\n{"status": "located"}', id="spec_research"),
            pytest.param("spec_feedback", "### Feedback round 1\n\nAdd a test.", id="spec_feedback"),
            pytest.param("user_input", "Approve, line one.\nLine two.", id="user_input"),
        ],
    )
    def test_save_then_load_roundtrips_body_section(self, tmp_path, field_name, value):
        # Arrange
        from pipeline_context import PipelineContext
        ctx = self.make_sut(**{field_name: value})
        path = tmp_path / "ctx.md"

        # Act
        ctx.save(path)
        loaded = PipelineContext.load(path)

        # Assert
        assert getattr(loaded, field_name) == value

    @pytest.mark.parametrize(
        "work_summaries",
        [
            pytest.param(["Added feature X"], id="single_work_summary_as_implementation_summary_section"),
            pytest.param(
                ["Added feature X", "Fixed edge case A", "Fixed edge case B"],
                id="additional_work_summaries_as_numbered_fix_sections",
            ),
        ],
    )
    def test_save_then_load_roundtrips_work_summaries(self, tmp_path, work_summaries):
        # Arrange
        from pipeline_context import PipelineContext
        ctx = self.make_sut(work_summaries=work_summaries)
        path = tmp_path / "ctx.md"

        # Act
        ctx.save(path)
        loaded = PipelineContext.load(path)

        # Assert
        assert loaded.work_summaries == work_summaries


# ---------------------------------------------------------------------------
# Logs section: write-only, built from build_log/test_log, never read by load()
# ---------------------------------------------------------------------------

class TestPipelineContextLogsSection:
    def make_sut(self, **kwargs):
        from pipeline_context import PipelineContext
        return PipelineContext(work_item_id="ADR-TEST", **kwargs)

    def test_save_writes_logs_section_with_build_and_test_log_bullets(self, tmp_path):
        # Arrange
        ctx = self.make_sut(build_log="logs/build.txt", test_log="logs/test.txt")
        path = tmp_path / "ctx.md"

        # Act
        ctx.save(path)

        # Assert
        text = path.read_text(encoding="utf-8")
        assert "## Script Runner (" in text
        assert "> Build log: logs/build.txt" in text
        assert "> Test log: logs/test.txt" in text

    def test_log_entry_is_not_repeated_on_later_saves(self, tmp_path):
        from pipeline_context import PipelineContext
        ctx = self.make_sut(build_log="logs/build.txt")
        path = tmp_path / "ctx.md"
        ctx.save(path)
        loaded = PipelineContext.load(path)
        loaded.save(path)
        loaded.test_log = "logs/test.txt"
        loaded.save(path)
        text = path.read_text(encoding="utf-8")
        assert text.count("> Build log: logs/build.txt") == 1
        assert text.count("> Test log: logs/test.txt") == 1


# ---------------------------------------------------------------------------
# started/last_updated parse-failure fallback
# ---------------------------------------------------------------------------

class TestPipelineContextTimestampParseFailure:
    @pytest.mark.parametrize(
        "frontmatter_lines",
        [
            pytest.param(
                "work_item_id: ADR-TEST\nlast_updated: 2024-01-01T00:00:00\n",
                id="started_key_missing",
            ),
            pytest.param(
                "work_item_id: ADR-TEST\nstarted: not-a-real-timestamp\nlast_updated: 2024-01-01T00:00:00\n",
                id="started_value_malformed",
            ),
        ],
    )
    def test_load_falls_back_to_default_started_when_frontmatter_value_is_missing_or_invalid(self, tmp_path, frontmatter_lines):
        # Arrange
        path = tmp_path / "ctx.md"
        path.write_text(f"---\n{frontmatter_lines}---\n", encoding="utf-8")

        # Act
        from pipeline_context import PipelineContext
        loaded = PipelineContext.load(path)

        # Assert
        assert abs((loaded.started - datetime.datetime.now()).total_seconds()) < 5


# ---------------------------------------------------------------------------
# Project Configuration section ordering
# ---------------------------------------------------------------------------

class TestPipelineContextProjectConfigurationOrdering:
    def test_save_writes_project_configuration_section_before_workspace_setup_section(self, tmp_path):
        # Arrange
        from pipeline_context import PipelineContext
        ctx = PipelineContext(
            work_item_id="ADR-TEST",
            project_configuration="work_tracking: jira",
            workspace_setup="Cloned repo to /tmp/workspace",
        )
        path = tmp_path / "ctx.md"

        # Act
        ctx.save(path)

        # Assert
        text = path.read_text(encoding="utf-8")
        assert text.index("<!-- section:Project Configuration -->") < text.index("## Planner (")
        assert text.index("---\n\n") < text.index("<!-- section:Project Configuration -->")


# ---------------------------------------------------------------------------
# Chat-style entries
# ---------------------------------------------------------------------------

class TestPipelineContextChatEntries:
    def test_save_then_load_roundtrips_fields_through_chat_entries(self, tmp_path):
        from pipeline_context import PipelineContext
        ctx = PipelineContext(
            work_item_id="ADR-TEST", invocation_prompt="do it\n\n## heading\n```\ncode\n```",
            brief="the brief", work_summaries=["first", "second"], spec_feedback="### Feedback round 1\n\nx",
        )
        path = tmp_path / "ctx.md"
        ctx.save(path)
        loaded = PipelineContext.load(path)
        assert loaded.invocation_prompt == "do it\n\n## heading\n```\ncode\n```"
        assert loaded.brief == "the brief"
        assert loaded.work_summaries == ["first", "second"]
        assert loaded.spec_feedback == "### Feedback round 1\n\nx"
        text = path.read_text(encoding="utf-8")
        assert "## User (" in text and "## Planner (" in text and "## Hacker (" in text and "## Developer (" in text

    def test_save_writes_invocation_as_first_user_entry_after_project_configuration(self, tmp_path):
        from context_chat import parse_entries
        from pipeline_context import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST", invocation_prompt="go", project_configuration="{}")
        path = tmp_path / "ctx.md"
        ctx.save(path)
        text = path.read_text(encoding="utf-8")
        assert text.index("<!-- section:Project Configuration -->") < text.index("## User (")
        assert parse_entries(text)[0].name == "User"

    def test_save_after_clearing_field_marks_entry_consumed_and_keeps_history(self, tmp_path):
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        PipelineContext(work_item_id="ADR-TEST", spec_research="{}").save(path)
        loaded = PipelineContext.load(path)
        assert loaded.spec_research == "{}"
        loaded.spec_research = ""
        loaded.save(path)
        again = PipelineContext.load(path)
        assert again.spec_research == ""
        assert "> {}" in path.read_text(encoding="utf-8")
        assert "<!-- read: step-machine -->" in path.read_text(encoding="utf-8")

    def test_save_after_replacing_field_appends_new_entry_and_keeps_old_one(self, tmp_path):
        from context_chat import parse_entries
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        PipelineContext(work_item_id="ADR-TEST", review_notes="old").save(path)
        loaded = PipelineContext.load(path)
        loaded.review_notes = "new"
        loaded.save(path)
        assert PipelineContext.load(path).review_notes == "new"
        assert [e.text for e in parse_entries(path.read_text(encoding="utf-8")) if e.tag == "review-notes"] == ["old", "new"]

    def test_load_with_two_unconsumed_entries_for_a_field_uses_the_latest(self, tmp_path):
        from context_chat import format_entry
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        PipelineContext(work_item_id="ADR-TEST").save(path)
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n" + format_entry("Reviewer", "2026-01-01T00:00:00+00:00", "review-notes-a", "one"))
            f.write("\n" + format_entry("Reviewer", "2026-01-01T00:00:01+00:00", "review-notes-b", "two"))
        assert PipelineContext.load(path).review_notes == "two"

    def test_save_after_appending_work_summary_keeps_earlier_summaries(self, tmp_path):
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        PipelineContext(work_item_id="ADR-TEST", work_summaries=["a"]).save(path)
        loaded = PipelineContext.load(path)
        loaded.work_summaries.append("b")
        loaded.save(path)
        assert PipelineContext.load(path).work_summaries == ["a", "b"]

    def test_save_after_extending_spec_feedback_appends_one_user_entry_per_round(self, tmp_path):
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        PipelineContext(work_item_id="ADR-TEST", spec_feedback="round 1").save(path)
        loaded = PipelineContext.load(path)
        loaded.spec_feedback = f"{loaded.spec_feedback}\n\nround 2"
        loaded.save(path)
        assert PipelineContext.load(path).spec_feedback == "round 1\n\nround 2"
        assert path.read_text(encoding="utf-8").count("## User (") == 2


class TestPipelineContextLegacyConversion:
    LEGACY = (
        "---\nwork_item_id: ADR-TEST\nstate: building\n---\n\n# t\n\n"
        "<!-- section:Invocation -->\n\nrun it\n\n"
        "<!-- section:Project Configuration -->\n\n{\"a\": 1}\n\n"
        "<!-- section:Researcher Brief -->\n\nthe brief\n\n"
        "<!-- section:Implementation Summary -->\n\nbuilt\n\n"
        "<!-- section:Fix 1 -->\n\nfixed\n\n"
        "<!-- section:Review Notes -->\n\nnotes\n"
    )

    def test_load_legacy_sentinel_sections_populates_fields(self, tmp_path):
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        path.write_text(self.LEGACY, encoding="utf-8")
        ctx = PipelineContext.load(path)
        assert ctx.invocation_prompt == "run it"
        assert ctx.project_configuration == '{"a": 1}'
        assert ctx.brief == "the brief"
        assert ctx.work_summaries == ["built", "fixed"]
        assert ctx.review_notes == "notes"

    def test_save_after_loading_legacy_file_rewrites_it_as_chat_entries(self, tmp_path):
        from context_chat import parse_entries
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        path.write_text(self.LEGACY, encoding="utf-8")
        PipelineContext.load(path).save(path)
        text = path.read_text(encoding="utf-8")
        assert "<!-- section:Researcher Brief -->" not in text
        assert "<!-- section:Project Configuration -->" in text
        entries = parse_entries(text)
        assert [(e.name, e.tag) for e in entries] == [
            ("User", "invocation"), ("Planner", "brief"), ("Hacker", "work"),
            ("Developer", "work"), ("Reviewer", "review-notes"),
        ]
        reloaded = PipelineContext.load(path)
        assert reloaded.work_summaries == ["built", "fixed"]
        assert reloaded.invocation_prompt == "run it"

    def test_resave_of_converted_legacy_file_does_not_duplicate_entries(self, tmp_path):
        from context_chat import parse_entries
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        path.write_text(self.LEGACY, encoding="utf-8")
        PipelineContext.load(path).save(path)
        first = [(e.name, e.id) for e in parse_entries(path.read_text(encoding="utf-8"))]
        PipelineContext.load(path).save(path)
        second = [(e.name, e.id) for e in parse_entries(path.read_text(encoding="utf-8"))]
        assert second == first


def test_pipeline_context_save_trailing_newline_on_unchanged_field_does_not_duplicate_entry(tmp_path):
    from pipeline_context import PipelineContext
    path = tmp_path / "ctx.md"
    PipelineContext(work_item_id="X", brief="the brief").save(path)
    loaded = PipelineContext.load(path)
    loaded.brief = "the brief\n"

    loaded.save(path)

    reloaded = PipelineContext.load(path)
    assert len([e for e in reloaded.entries if e.tag == "brief"]) == 1


class TestSaveMergesScriptWrites:
    def test_save_rederives_fields_from_entries_written_to_disk_since_load(self, tmp_path):
        from context_chat import format_entry
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        PipelineContext(work_item_id="ADR-TEST", spec_research="{}").save(path)
        loaded = PipelineContext.load(path)
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n" + format_entry("User", "2026-01-01T00:00:00+00:00", "user-input-abc123", "late reply"))
        loaded.state = "researching"

        loaded.save(path)

        assert loaded.user_input == "late reply"

    def test_save_keeps_entries_appended_to_disk_since_load(self, tmp_path):
        from context_chat import format_entry, parse_entries
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        PipelineContext(work_item_id="ADR-TEST", spec_research="{}").save(path)
        loaded = PipelineContext.load(path)
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n" + format_entry("User", "2026-01-01T00:00:00+00:00", "user-input-abc123", "late reply"))
        loaded.state = "researching"
        loaded.save(path)
        texts = [e.text for e in parse_entries(path.read_text(encoding="utf-8"))]
        assert "late reply" in texts

    def test_save_preserves_other_readers_markers_and_writer(self, tmp_path):
        from context_chat import format_entry, parse_entries
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        PipelineContext(work_item_id="ADR-TEST").save(path)
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n" + format_entry("Developer", "2026-01-01T00:00:00+00:00", "work-aaaaaa", "done",
                                        writer="Developer-3f9a1c", read_by={"top-level"}))
        PipelineContext.load(path).save(path)
        entry = parse_entries(path.read_text(encoding="utf-8"))[-1]
        assert entry.writer == "Developer-3f9a1c"
        assert entry.read_by == {"top-level"}

    def test_save_does_not_apply_stale_consumed_marker_to_changed_text(self, tmp_path):
        from context_chat import format_entry, parse_entries
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        PipelineContext(work_item_id="ADR-TEST").save(path)
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n" + format_entry("Reviewer", "2026-01-01T00:00:00+00:00", "review-notes-aaaaaa", "v1"))
        loaded = PipelineContext.load(path)
        loaded.review_notes = ""  # consumes the entry
        text = path.read_text(encoding="utf-8").replace("> v1", "> v1\n>\n> v2")
        path.write_text(text, encoding="utf-8")
        loaded.save(path)
        assert parse_entries(path.read_text(encoding="utf-8"))[-1].consumed is False

    def test_save_then_load_roundtrips_workers_registry(self, tmp_path):
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        ctx = PipelineContext(work_item_id="ADR-TEST",
                              workers=["Developer-3f9a1c|a1|developer|fixing|2", "Reviewer-aaaaaa|a2|reviewer|reviewing|0"])

        ctx.save(path)

        assert PipelineContext.load(path).workers == ctx.workers

    def test_save_then_load_roundtrips_empty_workers_registry_as_empty_list(self, tmp_path):
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        PipelineContext(work_item_id="ADR-TEST").save(path)

        loaded = PipelineContext.load(path)

        assert loaded.workers == []
        assert "workers" not in loaded.extra_frontmatter

    def test_load_file_without_workers_key_has_empty_registry(self, tmp_path):
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        path.write_text("---\nwork_item_id: X\n---\n\n# X\n", encoding="utf-8")

        assert PipelineContext.load(path).workers == []

    def test_save_keeps_workers_a_script_registered_between_load_and_save(self, tmp_path):
        from context_chat import read_workers, split_head, write_workers
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        PipelineContext(work_item_id="ADR-TEST").save(path)
        loaded = PipelineContext.load(path)
        head, body = split_head(path.read_text(encoding="utf-8"))
        path.write_text(write_workers(head, ["Developer-3f9a1c|a1|developer|fixing|0"]) + body,
                        encoding="utf-8")
        loaded.state = "fixing"

        loaded.save(path)

        assert read_workers(path.read_text(encoding="utf-8")) == ["Developer-3f9a1c|a1|developer|fixing|0"]
        assert loaded.workers == ["Developer-3f9a1c|a1|developer|fixing|0"]
        assert PipelineContext.load(path).state == "fixing"

    def test_save_writes_workers_this_run_changed_over_the_disk_list(self, tmp_path):
        from pipeline_context import PipelineContext
        path = tmp_path / "ctx.md"
        ctx = PipelineContext(work_item_id="ADR-TEST", workers=["Developer-3f9a1c|a1|developer|fixing|0"])
        ctx.save(path)
        loaded = PipelineContext.load(path)

        loaded.workers = []
        loaded.save(path)

        assert PipelineContext.load(path).workers == []

    def test_open_question_reflects_entries(self, tmp_path):
        from pipeline_context import PipelineContext
        ctx = PipelineContext(work_item_id="ADR-TEST")
        assert ctx.open_question() is None
        ctx._append("question", "Question for the user:\nwhy?")
        assert ctx.open_question().text.endswith("why?")
