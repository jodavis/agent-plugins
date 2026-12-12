import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

from context_file import (  # noqa: E402
    ContextFileError, ask_question, get_open_question, read_discussion, write_entry,
)
from context_chat import parse_entries, split_head  # noqa: E402

HEAD = """---
work_item_id: X-1
state: building
---

# X-1 Dev Team Context

<!-- section:Project Configuration -->

{"a": 1}
"""


@pytest.fixture
def ctx(tmp_path):
    p = tmp_path / "ctx.md"
    p.write_text(HEAD, encoding="utf-8")
    return p


def entries(path):
    return parse_entries(split_head(path.read_text(encoding="utf-8"))[1])


def run(script, *args, stdin=""):
    return subprocess.run([sys.executable, str(HERE / script), *args], input=stdin,
                          capture_output=True, text=True)


# --- write: append vs new -------------------------------------------------

def test_context_file_write_first_entry_creates_entry_with_member_tag_and_writer(ctx):
    write_entry(ctx, "Developer-3f9a1c", "work", "did it")

    [e] = entries(ctx)
    assert (e.name, e.tag, e.writer, e.text) == ("Developer", "work", "Developer-3f9a1c", "did it")
    assert ctx.read_text().startswith(HEAD.rstrip("\n"))


def test_context_file_write_same_writer_and_topic_appends_to_last_entry(ctx):
    write_entry(ctx, "Developer-3f9a1c", "work", "one")
    write_entry(ctx, "Developer-3f9a1c", "work", "two")

    [e] = entries(ctx)
    assert e.text == "one\n\ntwo"


def test_context_file_write_same_writer_different_topic_starts_new_entry(ctx):
    write_entry(ctx, "Developer-3f9a1c", "work", "one")
    write_entry(ctx, "Developer-3f9a1c", "refactor-summary", "two")

    assert [e.tag for e in entries(ctx)] == ["work", "refactor-summary"]


def test_context_file_write_different_writer_same_topic_starts_new_entry(ctx):
    write_entry(ctx, "Developer-3f9a1c", "work", "one")
    write_entry(ctx, "Developer-aaaaaa", "work", "two")

    assert [e.writer for e in entries(ctx)] == ["Developer-3f9a1c", "Developer-aaaaaa"]


def test_context_file_write_same_writer_after_another_writer_starts_new_entry(ctx):
    write_entry(ctx, "Developer-3f9a1c", "work", "one")
    write_entry(ctx, "Reviewer-bbbbbb", "review-notes", "r")
    write_entry(ctx, "Developer-3f9a1c", "work", "two")

    assert len(entries(ctx)) == 3


def test_context_file_write_appending_clears_read_markers(ctx):
    write_entry(ctx, "Developer-3f9a1c", "work", "one")
    read_discussion(ctx, "reader-a", since_last_read=True)
    assert entries(ctx)[0].read_by == {"reader-a"}

    write_entry(ctx, "Developer-3f9a1c", "work", "two")

    assert entries(ctx)[0].read_by == set()


def test_context_file_write_user_identity_without_suffix(ctx):
    write_entry(ctx, "User", "user-input", "my words")

    [e] = entries(ctx)
    assert (e.name, e.writer) == ("User", "")
    assert e.text == "my words"


def test_context_file_write_script_underscore_member_name(ctx):
    write_entry(ctx, "Script_Runner-abcdef", "validate-result", "ok")

    assert entries(ctx)[0].name == "Script Runner"


@pytest.mark.parametrize("writer,topic,message", [
    ("Bogus-abcdef", "work", "x"),
    ("Developer-abcdef", "not-a-tag", "x"),
    ("Developer-abcdef", "work", "  \n"),
])
def test_context_file_write_rejects_invalid_input_and_leaves_file_unchanged(ctx, writer, topic, message):
    with pytest.raises(ContextFileError):
        write_entry(ctx, writer, topic, message)

    assert ctx.read_text() == HEAD


def test_context_file_write_missing_file_is_an_error(tmp_path):
    with pytest.raises(ContextFileError):
        write_entry(tmp_path / "nope.md", "User", "user-input", "x")


def test_context_file_write_preserves_existing_entries_with_other_readers_markers(ctx):
    write_entry(ctx, "Planner-111111", "brief", "plan")
    read_discussion(ctx, "top-level", since_last_read=True)

    write_entry(ctx, "Developer-3f9a1c", "work", "one")

    assert entries(ctx)[0].read_by == {"top-level"}


def test_context_write_cli_reads_message_from_stdin_prints_id_and_fails_with_exit_2(ctx):
    ok = run("context_write.py", "--context-file", str(ctx), "--writer", "Developer-3f9a1c",
             "--topic", "work", stdin="from stdin\n")
    bad = run("context_write.py", "--context-file", str(ctx), "--writer", "Bogus-1", "--topic", "work", stdin="x")

    assert ok.returncode == 0 and ok.stdout.strip() == entries(ctx)[0].id
    assert bad.returncode == 2 and "unknown writer" in bad.stderr


def test_context_file_write_concurrent_writers_lose_no_entries(ctx):
    procs = [
        subprocess.Popen(
            [sys.executable, str(HERE / "context_write.py"), "--context-file", str(ctx),
             "--writer", f"Developer-{i:06x}", "--topic", "work"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        for i in range(12)
    ]
    for i, p in enumerate(procs):
        p.stdin.write(f"message {i}")
        p.stdin.close()
    for p in procs:
        assert p.wait(timeout=60) == 0, p.stderr.read()

    got = entries(ctx)
    assert sorted(e.text for e in got) == sorted(f"message {i}" for i in range(12))
    assert ctx.read_text().startswith(HEAD.rstrip("\n"))
    assert not [p for p in ctx.parent.iterdir() if p.suffix == ".tmp"]


# --- read -----------------------------------------------------------------

def test_context_file_read_default_returns_full_discussion_with_divider_and_marks_nothing(ctx):
    write_entry(ctx, "Planner-111111", "brief", "plan")
    write_entry(ctx, "Developer-3f9a1c", "work", "one")
    before = ctx.read_text()

    out = read_discussion(ctx, "fresh")

    assert out.index("--- new entries below ---") < out.index("## Planner")
    assert "plan" in out and "one" in out
    assert "<!-- read:" not in out
    assert ctx.read_text() == before


def test_context_file_read_default_puts_divider_between_read_and_unread_entries(ctx):
    write_entry(ctx, "Planner-111111", "brief", "plan")
    read_discussion(ctx, "r", since_last_read=True)
    write_entry(ctx, "Developer-3f9a1c", "work", "one")

    out = read_discussion(ctx, "r")

    assert out.index("## Planner") < out.index("--- new entries below ---") < out.index("## Developer")


def test_context_file_read_default_with_everything_read_says_no_new_entries(ctx):
    write_entry(ctx, "Planner-111111", "brief", "plan")
    read_discussion(ctx, "r", since_last_read=True)

    assert "--- no new entries ---" in read_discussion(ctx, "r")


def test_context_file_read_since_last_read_returns_only_unread_then_marks_them(ctx):
    write_entry(ctx, "Planner-111111", "brief", "plan")
    first = read_discussion(ctx, "r", since_last_read=True)
    write_entry(ctx, "Developer-3f9a1c", "work", "one")
    second = read_discussion(ctx, "r", since_last_read=True)
    third = read_discussion(ctx, "r", since_last_read=True)

    assert "plan" in first
    assert "plan" not in second and "one" in second
    assert third.strip() == ""


def test_context_file_read_markers_are_independent_per_reader(ctx):
    write_entry(ctx, "Planner-111111", "brief", "plan")

    read_discussion(ctx, "a", since_last_read=True)

    assert "plan" in read_discussion(ctx, "b", since_last_read=True)
    assert entries(ctx)[0].read_by == {"a", "b"}


def test_context_file_read_excludes_frontmatter_and_config_unless_asked(ctx):
    write_entry(ctx, "Planner-111111", "brief", "plan")

    plain = read_discussion(ctx, "r")
    with_fm = read_discussion(ctx, "r", include_frontmatter=True)
    with_cfg = read_discussion(ctx, "r", include_config=True)

    assert "work_item_id" not in plain and '"a": 1' not in plain
    assert "work_item_id: X-1" in with_fm and '"a": 1' not in with_fm
    assert '"a": 1' in with_cfg and "work_item_id" not in with_cfg


def test_context_file_read_tag_filter_limits_entries_and_marks_only_those(ctx):
    write_entry(ctx, "Planner-111111", "brief", "plan")
    write_entry(ctx, "Developer-3f9a1c", "work", "one")

    out = read_discussion(ctx, "r", since_last_read=True, tag="work")

    assert "one" in out and "plan" not in out
    assert [e.read_by for e in entries(ctx)] == [set(), {"r"}]


def test_context_file_read_unknown_tag_is_an_error(ctx):
    with pytest.raises(ContextFileError):
        read_discussion(ctx, "r", tag="nope")


def test_context_file_read_legacy_consumed_entry_is_read_by_step_machine(ctx):
    ctx.write_text(HEAD + "\n## Hacker (2026-01-01T00:00:00+00:00) - work-abc123\n> old\n<!-- consumed -->\n")

    assert entries(ctx)[0].read_by == {"step-machine"}
    assert "plan" not in read_discussion(ctx, "step-machine", since_last_read=True)
    assert "old" in read_discussion(ctx, "someone-else", since_last_read=True)


def test_context_read_cli_prints_discussion(ctx):
    write_entry(ctx, "Planner-111111", "brief", "plan")

    r = run("context_read.py", "--context-file", str(ctx), "--reader", "r")

    assert r.returncode == 0 and "plan" in r.stdout


def test_context_read_cli_missing_file_exits_2(tmp_path):
    r = run("context_read.py", "--context-file", str(tmp_path / "x.md"), "--reader", "r")

    assert r.returncode == 2


# --- questions ------------------------------------------------------------

def test_context_file_question_none_open_on_empty_discussion(ctx):
    assert get_open_question(ctx) is None


def test_context_file_question_open_after_ask_and_text_has_prefix(ctx):
    ask_question(ctx, "Researcher-abcdef", "What now?")

    q = get_open_question(ctx)
    assert q.tag == "question"
    assert q.text == "Question for the user: What now?"


def test_context_file_question_answered_by_later_user_entry(ctx):
    ask_question(ctx, "Researcher-abcdef", "What now?")
    write_entry(ctx, "User", "user-input", "do X")

    assert get_open_question(ctx) is None


def test_context_file_question_two_sequential_questions_second_is_open(ctx):
    ask_question(ctx, "Researcher-abcdef", "first?")
    write_entry(ctx, "User", "user-input", "a")
    ask_question(ctx, "Researcher-abcdef", "second?")

    assert get_open_question(ctx).text.endswith("second?")


def test_context_file_question_not_found_by_phrase_in_other_entries(ctx):
    write_entry(ctx, "Developer-3f9a1c", "work", "Question for the user: not really")

    assert get_open_question(ctx) is None


def test_context_get_question_cli_exit_codes_and_json(ctx):
    none = run("context_get_question.py", "--context-file", str(ctx))
    run("context_ask.py", "--context-file", str(ctx), "--writer", "Researcher-abcdef", stdin="Which one?")
    opened = run("context_get_question.py", "--context-file", str(ctx))
    write_entry(ctx, "User", "user-input", "that one")
    answered = run("context_get_question.py", "--context-file", str(ctx))

    assert none.returncode == 1 and none.stdout == ""
    assert opened.returncode == 0
    assert json.loads(opened.stdout)["question"] == "Which one?"
    assert answered.returncode == 1


def test_context_get_question_cli_missing_file_exits_2(tmp_path):
    assert run("context_get_question.py", "--context-file", str(tmp_path / "x.md")).returncode == 2


def test_context_file_write_rejects_writer_with_trailing_newline(ctx):
    with pytest.raises(ContextFileError):
        write_entry(ctx, "Developer-ab12cd\n", "work", "hi")


@pytest.mark.parametrize("bad", ["r\n", "a,b", "a b", ""])
def test_context_file_read_rejects_invalid_reader(ctx, bad):
    with pytest.raises(ContextFileError):
        read_discussion(ctx, bad, since_last_read=True)


def test_context_file_consecutive_questions_from_same_writer_are_separate_entries(ctx):
    first = ask_question(ctx, "Researcher-ab12cd", "one?")
    second = ask_question(ctx, "Researcher-ab12cd", "two?")
    assert first.id != second.id
    assert [e.text for e in entries(ctx) if e.tag == "question"] == [
        "Question for the user: one?", "Question for the user: two?"]
    assert get_open_question(ctx).id == second.id


def test_context_cli_write_rejects_invalid_writer_with_exit_2(ctx):
    r = run("context_write.py", "--context-file", str(ctx), "--writer", "Dev eloper",
            "--topic", "work", stdin="hi")
    assert r.returncode == 2
