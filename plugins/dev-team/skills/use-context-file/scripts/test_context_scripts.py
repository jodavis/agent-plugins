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
    assert entries(ctx)[0].read_by == {"Developer-3f9a1c", "reader-a"}

    write_entry(ctx, "Developer-3f9a1c", "work", "two")

    assert entries(ctx)[0].read_by == {"Developer-3f9a1c"}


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

    assert entries(ctx)[0].read_by == {"Planner-111111", "top-level"}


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
    assert entries(ctx)[0].read_by == {"Planner-111111", "a", "b"}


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
    assert [e.read_by for e in entries(ctx)] == [{"Planner-111111"}, {"r"}]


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


# --- writer's own read marker follows its write only when it had read everything -------

def test_context_file_write_marks_entry_read_by_writer_when_discussion_was_empty(ctx):
    write_entry(ctx, "Developer-3f9a1c", "work", "one")

    assert entries(ctx)[0].read_by == {"Developer-3f9a1c"}


def test_context_file_write_marks_entry_read_by_writer_when_writer_had_read_everything(ctx):
    write_entry(ctx, "Reviewer-bbbbbb", "review-notes", "r")
    read_discussion(ctx, "Developer-3f9a1c", since_last_read=True)

    write_entry(ctx, "Developer-3f9a1c", "work", "one")

    assert entries(ctx)[1].read_by == {"Developer-3f9a1c"}


def test_context_file_write_does_not_mark_entry_when_writer_has_unread_entries(ctx):
    write_entry(ctx, "Reviewer-bbbbbb", "review-notes", "r")

    write_entry(ctx, "Developer-3f9a1c", "work", "one")

    assert entries(ctx)[1].read_by == set()


def test_context_file_write_leaves_other_readers_markers_untouched_when_marking_writer(ctx):
    write_entry(ctx, "Reviewer-bbbbbb", "review-notes", "r")
    read_discussion(ctx, "Developer-3f9a1c", since_last_read=True)
    read_discussion(ctx, "Planner-cccccc", since_last_read=True)

    write_entry(ctx, "Developer-3f9a1c", "work", "one")

    assert entries(ctx)[0].read_by == {"Reviewer-bbbbbb", "Developer-3f9a1c", "Planner-cccccc"}
    assert entries(ctx)[1].read_by == {"Developer-3f9a1c"}


def test_context_file_write_append_marks_entry_read_by_writer_when_it_had_read_everything(ctx):
    write_entry(ctx, "Developer-3f9a1c", "work", "one")
    read_discussion(ctx, "Planner-cccccc", since_last_read=True)

    write_entry(ctx, "Developer-3f9a1c", "work", "two")

    assert entries(ctx)[0].text == "one\n\ntwo"
    assert entries(ctx)[0].read_by == {"Developer-3f9a1c"}


def test_context_file_write_append_does_not_mark_writer_when_it_had_unread_entries(ctx):
    write_entry(ctx, "Reviewer-bbbbbb", "review-notes", "r")
    write_entry(ctx, "Developer-3f9a1c", "work", "two")  # unread review before it: not marked
    write_entry(ctx, "Developer-3f9a1c", "work", "three")  # append; writer never read the review

    assert entries(ctx)[1].text == "two\n\nthree"
    assert entries(ctx)[1].read_by == set()


def test_context_file_ask_question_marks_question_read_by_writer_when_it_had_read_everything(ctx):
    ask_question(ctx, "Researcher-ab12cd", "one?")

    assert entries(ctx)[0].read_by == {"Researcher-ab12cd"}


def test_context_file_ask_question_does_not_mark_question_when_writer_has_unread_entries(ctx):
    write_entry(ctx, "User", "user-input", "hi")

    ask_question(ctx, "Researcher-ab12cd", "one?")

    assert entries(ctx)[1].read_by == set()


# --- context_workers.py -----------------------------------------------------------------

from context_file import (  # noqa: E402
    bump_worker, lookup_worker, register_worker, remove_worker, replace_worker,
)
from context_chat import read_workers  # noqa: E402


def workers(path):
    return read_workers(split_head(path.read_text(encoding="utf-8"))[0])


def test_context_workers_register_adds_entry_to_frontmatter_and_keeps_discussion(ctx):
    write_entry(ctx, "Developer-3f9a1c", "work", "one")

    register_worker(ctx, "Developer-3f9a1c", "agent1", "developer", "fixing")

    assert workers(ctx) == ["Developer-3f9a1c|agent1|developer|fixing|0"]
    assert [e.text for e in entries(ctx)] == ["one"]
    assert "work_item_id: X-1" in ctx.read_text()


def test_context_workers_register_same_identity_replaces_the_entry(ctx):
    register_worker(ctx, "Developer-3f9a1c", "agent1", "developer", "fixing")
    register_worker(ctx, "Developer-3f9a1c", "agent2", "developer", "fixing_pr")

    assert workers(ctx) == ["Developer-3f9a1c|agent2|developer|fixing_pr|0"]


def test_context_workers_register_two_workers_keeps_both(ctx):
    register_worker(ctx, "Developer-3f9a1c", "agent1", "developer", "fixing")
    register_worker(ctx, "Reviewer-aaaaaa", "agent2", "reviewer", "reviewing")

    assert len(workers(ctx)) == 2


def test_context_workers_lookup_returns_latest_entry_for_reuse_key(ctx):
    register_worker(ctx, "Developer-3f9a1c", "agent1", "developer", "fixing")
    register_worker(ctx, "Developer-aaaaaa", "agent2", "developer", "fixing")

    found = lookup_worker(ctx, "developer")

    assert found == {"identity": "Developer-aaaaaa", "agent_id": "agent2",
                     "reuse_key": "developer", "step": "fixing", "resumes": 0}


def test_context_workers_lookup_unknown_reuse_key_returns_none(ctx):
    assert lookup_worker(ctx, "developer") is None


def test_context_workers_remove_deletes_entry_and_reports_it(ctx):
    register_worker(ctx, "Developer-3f9a1c", "agent1", "developer", "fixing")

    assert remove_worker(ctx, "Developer-3f9a1c") is True
    assert workers(ctx) == []
    assert remove_worker(ctx, "Developer-3f9a1c") is False


def test_context_workers_replace_drops_old_entry_and_registers_new(ctx):
    register_worker(ctx, "Developer-3f9a1c", "agent1", "developer", "fixing")

    replace_worker(ctx, "Developer-3f9a1c", "Developer-aaaaaa", "agent2", "developer", "fixing")

    assert workers(ctx) == ["Developer-aaaaaa|agent2|developer|fixing|0"]


def test_context_workers_replace_unknown_old_identity_still_registers_new(ctx):
    replace_worker(ctx, "Developer-3f9a1c", "Developer-aaaaaa", "agent2", "developer", "fixing")

    assert workers(ctx) == ["Developer-aaaaaa|agent2|developer|fixing|0"]


def test_context_workers_bump_counts_resumes(ctx):
    register_worker(ctx, "Developer-3f9a1c", "agent1", "developer", "fixing")

    assert bump_worker(ctx, "Developer-3f9a1c") == 1
    assert bump_worker(ctx, "Developer-3f9a1c") == 2
    assert lookup_worker(ctx, "developer")["resumes"] == 2


def test_context_workers_bump_unknown_identity_is_an_error(ctx):
    with pytest.raises(ContextFileError):
        bump_worker(ctx, "Developer-3f9a1c")


@pytest.mark.parametrize("identity,agent_id,key,step", [
    ("Dev eloper", "a", "developer", "fixing"),
    ("Developer-3f9a1c", "a|b", "developer", "fixing"),
    ("Developer-3f9a1c", "", "developer", "fixing"),
    ("Developer-3f9a1c", "a", "dev\nkey", "fixing"),
    ("Developer-3f9a1c", "a", "developer", "fix ing"),
])
def test_context_workers_register_rejects_invalid_fields_and_leaves_file_unchanged(ctx, identity, agent_id, key, step):
    before = ctx.read_text()

    with pytest.raises(ContextFileError):
        register_worker(ctx, identity, agent_id, key, step)

    assert ctx.read_text() == before


def test_context_workers_missing_file_is_an_error(tmp_path):
    with pytest.raises(ContextFileError):
        register_worker(tmp_path / "nope.md", "Developer-3f9a1c", "a", "developer", "fixing")


def test_context_workers_concurrent_registrations_lose_nothing(ctx):
    import concurrent.futures
    ids = [f"Developer-{i:06x}" for i in range(8)]

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: register_worker(ctx, i, "a" + i[-3:], "key" + i[-1], "fixing"), ids))

    assert len(workers(ctx)) == 8


def test_context_workers_cli_register_lookup_bump_remove_and_exit_codes(ctx):
    base = ["--context-file", str(ctx)]
    r = run("context_workers.py", *base, "register", "--identity", "Developer-3f9a1c",
            "--agent-id", "agent1", "--reuse-key", "developer", "--step", "fixing")
    assert r.returncode == 0
    r = run("context_workers.py", *base, "lookup", "--reuse-key", "developer")
    assert json.loads(r.stdout)["agent_id"] == "agent1"
    assert run("context_workers.py", *base, "lookup", "--reuse-key", "reviewer").returncode == 1
    r = run("context_workers.py", *base, "bump", "--identity", "Developer-3f9a1c")
    assert r.stdout.strip() == "1"
    r = run("context_workers.py", *base, "replace", "--old-identity", "Developer-3f9a1c",
            "--identity", "Developer-aaaaaa", "--agent-id", "agent2", "--reuse-key", "developer",
            "--step", "fixing")
    assert r.returncode == 0
    assert run("context_workers.py", *base, "remove", "--identity", "Developer-aaaaaa").returncode == 0
    assert run("context_workers.py", *base, "remove", "--identity", "Developer-aaaaaa").returncode == 1


def test_context_workers_cli_invalid_identity_exits_2(ctx):
    r = run("context_workers.py", "--context-file", str(ctx), "register", "--identity", "bad id",
            "--agent-id", "a", "--reuse-key", "developer", "--step", "fixing")
    assert r.returncode == 2
    assert "error:" in r.stderr


def test_context_workers_register_replaces_earlier_entry_with_same_reuse_key(ctx):
    register_worker(ctx, "Developer-aaaaaa", "a1", "developer", "refactoring")
    register_worker(ctx, "Reviewer-bbbbbb", "a2", "reviewer", "reviewing")

    register_worker(ctx, "Developer-cccccc", "a3", "developer", "fixing")

    assert workers(ctx) == ["Reviewer-bbbbbb|a2|reviewer|reviewing|0",
                            "Developer-cccccc|a3|developer|fixing|0"]


def test_context_workers_mutations_drop_malformed_entries_instead_of_failing(ctx):
    from context_chat import read_workers, write_workers
    head, body = split_head(ctx.read_text(encoding="utf-8"))
    ctx.write_text(write_workers(head, ["garbage", "Developer-aaaaaa|a1|developer|fixing|0"])
                   + "\n" + body, encoding="utf-8")

    assert remove_worker(ctx, "Developer-aaaaaa") is True
    assert workers(ctx) == []
