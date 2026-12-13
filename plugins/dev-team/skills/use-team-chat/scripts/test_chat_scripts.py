import json
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

from team_chat import (  # noqa: E402
    ContextFileError, ask_question, get_open_question, get_property, read_all, read_new,
    set_property, write_entry,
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
    read_new(ctx, "reader-a")
    assert entries(ctx)[0].read_by == {"Developer-3f9a1c", "reader-a"}

    write_entry(ctx, "Developer-3f9a1c", "work", "two")

    assert entries(ctx)[0].read_by == {"Developer-3f9a1c"}


def test_context_file_write_user_identity_without_suffix(ctx):
    write_entry(ctx, "User", "user-input", "my words")

    [e] = entries(ctx)
    assert (e.name, e.writer) == ("User", "User")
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
    read_new(ctx, "top-level")

    write_entry(ctx, "Developer-3f9a1c", "work", "one")

    assert entries(ctx)[0].read_by == {"Planner-111111", "top-level"}


def test_chat_write_cli_reads_message_from_stdin_prints_id_and_fails_with_exit_2(ctx):
    ok = run("chat_write.py", "--context-file", str(ctx), "--identity", "Developer-3f9a1c",
             "--topic", "work", stdin="from stdin\n")
    bad = run("chat_write.py", "--context-file", str(ctx), "--identity", "Bogus-1", "--topic", "work", stdin="x")

    assert ok.returncode == 0 and ok.stdout.strip() == entries(ctx)[0].id
    assert bad.returncode == 2 and "unknown writer" in bad.stderr


def test_context_file_write_concurrent_writers_lose_no_entries(ctx):
    procs = [
        subprocess.Popen(
            [sys.executable, str(HERE / "chat_write.py"), "--context-file", str(ctx),
             "--identity", f"Developer-{i:06x}", "--topic", "work"],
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

def test_team_chat_read_new_returns_only_unread_then_marks_them(ctx):
    write_entry(ctx, "Planner-aaaaaa", "brief", "plan")
    first = read_new(ctx, "r")
    write_entry(ctx, "Hacker-bbbbbb", "work", "built")
    second = read_new(ctx, "r")
    third = read_new(ctx, "r")

    assert "plan" in first and "built" not in first
    assert "built" in second and "plan" not in second
    assert "--- no new entries ---" in third


def test_team_chat_read_new_leaves_out_properties_and_configuration(ctx):
    write_entry(ctx, "Planner-aaaaaa", "brief", "plan")

    out = read_new(ctx, "r")

    assert "work_item_id" not in out and '{"a": 1}' not in out
    assert "<!-- read:" not in out


def test_team_chat_read_markers_are_independent_per_reader(ctx):
    write_entry(ctx, "Planner-aaaaaa", "brief", "plan")

    read_new(ctx, "a")

    assert "plan" in read_new(ctx, "b")


def test_team_chat_read_all_returns_properties_configuration_and_history_then_marks_all(ctx):
    write_entry(ctx, "Planner-aaaaaa", "brief", "plan")
    read_new(ctx, "r")
    write_entry(ctx, "Hacker-bbbbbb", "work", "built")

    out = read_all(ctx, "r")

    assert "work_item_id: X-1" in out and '{"a": 1}' in out
    assert out.index("plan") < out.index("--- new entries below ---") < out.index("built")
    assert "--- no new entries ---" in read_new(ctx, "r")


def test_team_chat_read_topic_filter_limits_entries_and_marks_only_those(ctx):
    write_entry(ctx, "Planner-aaaaaa", "brief", "plan")
    write_entry(ctx, "Hacker-bbbbbb", "work", "built")

    out = read_new(ctx, "r", tag="work")

    assert "built" in out and "plan" not in out
    assert "plan" in read_new(ctx, "r")


def test_team_chat_read_all_with_topic_returns_every_entry_on_it_even_if_read(ctx):
    write_entry(ctx, "Planner-aaaaaa", "brief", "plan")
    read_new(ctx, "r")

    out = read_all(ctx, "r", tag="brief")

    assert "plan" in out and "work_item_id" not in out


def test_team_chat_read_unknown_topic_is_an_error(ctx):
    with pytest.raises(ContextFileError):
        read_new(ctx, "r", tag="nope")


def test_chat_read_cli_prints_new_messages_and_all_with_flag(ctx):
    write_entry(ctx, "Planner-aaaaaa", "brief", "plan")

    new = run("chat_read.py", "--context-file", str(ctx), "--identity", "r")
    again = run("chat_read.py", "--context-file", str(ctx), "--identity", "r")
    everything = run("chat_read.py", "--context-file", str(ctx), "--identity", "r", "--all")

    assert new.returncode == 0 and "plan" in new.stdout
    assert "--- no new entries ---" in again.stdout
    assert "plan" in everything.stdout and "work_item_id" in everything.stdout


def test_chat_read_cli_missing_file_exits_2(tmp_path):
    r = run("chat_read.py", "--context-file", str(tmp_path / "x.md"), "--identity", "r")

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


def test_chat_question_cli_exit_codes_and_json(ctx):
    none = run("chat_question.py", "--context-file", str(ctx))
    run("chat_ask.py", "--context-file", str(ctx), "--identity", "Researcher-abcdef", stdin="Which one?")
    opened = run("chat_question.py", "--context-file", str(ctx))
    write_entry(ctx, "User", "user-input", "that one")
    answered = run("chat_question.py", "--context-file", str(ctx))

    assert none.returncode == 1 and none.stdout == ""
    assert opened.returncode == 0
    assert json.loads(opened.stdout)["question"] == "Which one?"
    assert answered.returncode == 1


def test_chat_question_cli_missing_file_exits_2(tmp_path):
    assert run("chat_question.py", "--context-file", str(tmp_path / "x.md")).returncode == 2


def test_context_file_write_rejects_writer_with_trailing_newline(ctx):
    with pytest.raises(ContextFileError):
        write_entry(ctx, "Developer-ab12cd\n", "work", "hi")


@pytest.mark.parametrize("bad", ["r\n", "a,b", "a b", ""])
def test_context_file_read_rejects_invalid_reader(ctx, bad):
    with pytest.raises(ContextFileError):
        read_new(ctx, bad)


def test_context_file_consecutive_questions_from_same_writer_are_separate_entries(ctx):
    first = ask_question(ctx, "Researcher-ab12cd", "one?")
    second = ask_question(ctx, "Researcher-ab12cd", "two?")
    assert first.id != second.id
    assert [e.text for e in entries(ctx) if e.tag == "question"] == [
        "Question for the user: one?", "Question for the user: two?"]
    assert get_open_question(ctx).id == second.id


def test_context_cli_write_rejects_invalid_writer_with_exit_2(ctx):
    r = run("chat_write.py", "--context-file", str(ctx), "--identity", "Dev eloper",
            "--topic", "work", stdin="hi")
    assert r.returncode == 2


# --- writer's own read marker follows its write only when it had read everything -------

def test_context_file_write_marks_entry_read_by_writer_when_discussion_was_empty(ctx):
    write_entry(ctx, "Developer-3f9a1c", "work", "one")

    assert entries(ctx)[0].read_by == {"Developer-3f9a1c"}


def test_context_file_write_marks_entry_read_by_writer_when_writer_had_read_everything(ctx):
    write_entry(ctx, "Reviewer-bbbbbb", "review-notes", "r")
    read_new(ctx, "Developer-3f9a1c")

    write_entry(ctx, "Developer-3f9a1c", "work", "one")

    assert entries(ctx)[1].read_by == {"Developer-3f9a1c"}


def test_context_file_write_does_not_mark_entry_when_writer_has_unread_entries(ctx):
    write_entry(ctx, "Reviewer-bbbbbb", "review-notes", "r")

    write_entry(ctx, "Developer-3f9a1c", "work", "one")

    assert entries(ctx)[1].read_by == set()


def test_context_file_write_leaves_other_readers_markers_untouched_when_marking_writer(ctx):
    write_entry(ctx, "Reviewer-bbbbbb", "review-notes", "r")
    read_new(ctx, "Developer-3f9a1c")
    read_new(ctx, "Planner-cccccc")

    write_entry(ctx, "Developer-3f9a1c", "work", "one")

    assert entries(ctx)[0].read_by == {"Reviewer-bbbbbb", "Developer-3f9a1c", "Planner-cccccc"}
    assert entries(ctx)[1].read_by == {"Developer-3f9a1c"}


def test_context_file_write_append_marks_entry_read_by_writer_when_it_had_read_everything(ctx):
    write_entry(ctx, "Developer-3f9a1c", "work", "one")
    read_new(ctx, "Planner-cccccc")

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


# --- chat_workers.py -----------------------------------------------------------------

from team_chat import (  # noqa: E402
    bump_worker, lookup_worker, register_worker, remove_worker, replace_worker,
)
from context_chat import read_workers  # noqa: E402


def workers(path):
    return read_workers(split_head(path.read_text(encoding="utf-8"))[0])


def test_chat_workers_register_adds_entry_to_frontmatter_and_keeps_discussion(ctx):
    write_entry(ctx, "Developer-3f9a1c", "work", "one")

    register_worker(ctx, "Developer-3f9a1c", "agent1", "developer", "fixing")

    assert workers(ctx) == ["Developer-3f9a1c|agent1|developer|fixing|0"]
    assert [e.text for e in entries(ctx)] == ["one"]
    assert "work_item_id: X-1" in ctx.read_text()


def test_chat_workers_register_same_identity_replaces_the_entry(ctx):
    register_worker(ctx, "Developer-3f9a1c", "agent1", "developer", "fixing")
    register_worker(ctx, "Developer-3f9a1c", "agent2", "developer", "fixing_pr")

    assert workers(ctx) == ["Developer-3f9a1c|agent2|developer|fixing_pr|0"]


def test_chat_workers_register_two_workers_keeps_both(ctx):
    register_worker(ctx, "Developer-3f9a1c", "agent1", "developer", "fixing")
    register_worker(ctx, "Reviewer-aaaaaa", "agent2", "reviewer", "reviewing")

    assert len(workers(ctx)) == 2


def test_chat_workers_lookup_returns_latest_entry_for_reuse_key(ctx):
    register_worker(ctx, "Developer-3f9a1c", "agent1", "developer", "fixing")
    register_worker(ctx, "Developer-aaaaaa", "agent2", "developer", "fixing")

    found = lookup_worker(ctx, "developer")

    assert found == {"identity": "Developer-aaaaaa", "agent_id": "agent2",
                     "reuse_key": "developer", "step": "fixing", "resumes": 0}


def test_chat_workers_lookup_unknown_reuse_key_returns_none(ctx):
    assert lookup_worker(ctx, "developer") is None


def test_chat_workers_remove_deletes_entry_and_reports_it(ctx):
    register_worker(ctx, "Developer-3f9a1c", "agent1", "developer", "fixing")

    assert remove_worker(ctx, "Developer-3f9a1c") is True
    assert workers(ctx) == []
    assert remove_worker(ctx, "Developer-3f9a1c") is False


def test_chat_workers_replace_drops_old_entry_and_registers_new(ctx):
    register_worker(ctx, "Developer-3f9a1c", "agent1", "developer", "fixing")

    replace_worker(ctx, "Developer-3f9a1c", "Developer-aaaaaa", "agent2", "developer", "fixing")

    assert workers(ctx) == ["Developer-aaaaaa|agent2|developer|fixing|0"]


def test_chat_workers_replace_unknown_old_identity_still_registers_new(ctx):
    replace_worker(ctx, "Developer-3f9a1c", "Developer-aaaaaa", "agent2", "developer", "fixing")

    assert workers(ctx) == ["Developer-aaaaaa|agent2|developer|fixing|0"]


def test_chat_workers_bump_counts_resumes(ctx):
    register_worker(ctx, "Developer-3f9a1c", "agent1", "developer", "fixing")

    assert bump_worker(ctx, "Developer-3f9a1c") == 1
    assert bump_worker(ctx, "Developer-3f9a1c") == 2
    assert lookup_worker(ctx, "developer")["resumes"] == 2


def test_chat_workers_bump_unknown_identity_is_an_error(ctx):
    with pytest.raises(ContextFileError):
        bump_worker(ctx, "Developer-3f9a1c")


@pytest.mark.parametrize("identity,agent_id,key,step", [
    ("Dev eloper", "a", "developer", "fixing"),
    ("Developer-3f9a1c", "a|b", "developer", "fixing"),
    ("Developer-3f9a1c", "", "developer", "fixing"),
    ("Developer-3f9a1c", "a", "dev\nkey", "fixing"),
    ("Developer-3f9a1c", "a", "developer", "fix ing"),
])
def test_chat_workers_register_rejects_invalid_fields_and_leaves_file_unchanged(ctx, identity, agent_id, key, step):
    before = ctx.read_text()

    with pytest.raises(ContextFileError):
        register_worker(ctx, identity, agent_id, key, step)

    assert ctx.read_text() == before


def test_chat_workers_missing_file_is_an_error(tmp_path):
    with pytest.raises(ContextFileError):
        register_worker(tmp_path / "nope.md", "Developer-3f9a1c", "a", "developer", "fixing")


def test_chat_workers_concurrent_registrations_lose_nothing(ctx):
    import concurrent.futures
    ids = [f"Developer-{i:06x}" for i in range(8)]

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: register_worker(ctx, i, "a" + i[-3:], "key" + i[-1], "fixing"), ids))

    assert len(workers(ctx)) == 8


def test_chat_workers_cli_register_lookup_bump_remove_and_exit_codes(ctx):
    base = ["--context-file", str(ctx)]
    r = run("chat_workers.py", *base, "register", "--identity", "Developer-3f9a1c",
            "--agent-id", "agent1", "--reuse-key", "developer", "--step", "fixing")
    assert r.returncode == 0
    r = run("chat_workers.py", *base, "lookup", "--reuse-key", "developer")
    assert json.loads(r.stdout)["agent_id"] == "agent1"
    assert run("chat_workers.py", *base, "lookup", "--reuse-key", "reviewer").returncode == 1
    r = run("chat_workers.py", *base, "bump", "--identity", "Developer-3f9a1c")
    assert r.stdout.strip() == "1"
    r = run("chat_workers.py", *base, "replace", "--old-identity", "Developer-3f9a1c",
            "--identity", "Developer-aaaaaa", "--agent-id", "agent2", "--reuse-key", "developer",
            "--step", "fixing")
    assert r.returncode == 0
    assert run("chat_workers.py", *base, "remove", "--identity", "Developer-aaaaaa").returncode == 0
    assert run("chat_workers.py", *base, "remove", "--identity", "Developer-aaaaaa").returncode == 1


def test_chat_workers_cli_invalid_identity_exits_2(ctx):
    r = run("chat_workers.py", "--context-file", str(ctx), "register", "--identity", "bad id",
            "--agent-id", "a", "--reuse-key", "developer", "--step", "fixing")
    assert r.returncode == 2
    assert "error:" in r.stderr


def test_chat_workers_register_replaces_earlier_entry_with_same_reuse_key(ctx):
    register_worker(ctx, "Developer-aaaaaa", "a1", "developer", "refactoring")
    register_worker(ctx, "Reviewer-bbbbbb", "a2", "reviewer", "reviewing")

    register_worker(ctx, "Developer-cccccc", "a3", "developer", "fixing")

    assert workers(ctx) == ["Reviewer-bbbbbb|a2|reviewer|reviewing|0",
                            "Developer-cccccc|a3|developer|fixing|0"]


def test_chat_workers_mutations_drop_malformed_entries_instead_of_failing(ctx):
    from context_chat import read_workers, write_workers
    head, body = split_head(ctx.read_text(encoding="utf-8"))
    ctx.write_text(write_workers(head, ["garbage", "Developer-aaaaaa|a1|developer|fixing|0"])
                   + "\n" + body, encoding="utf-8")

    assert remove_worker(ctx, "Developer-aaaaaa") is True
    assert workers(ctx) == []


def test_team_chat_get_property_reads_frontmatter_and_project_configuration(ctx):
    assert get_property(ctx, "work_item_id") == "X-1"
    assert get_property(ctx, "project-configuration") == '{"a": 1}'
    assert get_property(ctx, "missing") is None


def test_team_chat_set_property_replaces_or_adds_and_keeps_entries(ctx):
    write_entry(ctx, "Planner-aaaaaa", "brief", "plan")

    set_property(ctx, "state", "reviewing")
    set_property(ctx, "pr_url", "https://example/pull/1")

    assert get_property(ctx, "state") == "reviewing"
    assert get_property(ctx, "pr_url") == "https://example/pull/1"
    assert [e.text for e in entries(ctx)] == ["plan"]


@pytest.mark.parametrize("name, value", [("Bad Name", "x"), ("state", "two\nlines")])
def test_team_chat_set_property_rejects_bad_input(ctx, name, value):
    with pytest.raises(ContextFileError):
        set_property(ctx, name, value)


def test_chat_property_cli_get_set_and_exit_codes(ctx):
    base = ["--context-file", str(ctx)]
    assert run("chat_property.py", *base, "set", "state", "done").returncode == 0
    got = run("chat_property.py", *base, "get", "state")
    missing = run("chat_property.py", *base, "get", "nothing_here")
    bad = run("chat_property.py", *base, "set", "Bad Name", "x")

    assert (got.returncode, got.stdout.strip()) == (0, "done")
    assert missing.returncode == 1
    assert bad.returncode == 2


# --- gaps: list properties, troubleshooter, refusals --------------------------

LIST_HEAD = HEAD.replace("state: building\n", "workers:\n- a|1|developer|fixing|0\n- b|2|reviewer|reviewing|1\nstate: building\n")


def test_team_chat_get_property_list_value_prints_one_item_per_line(ctx):
    ctx.write_text(LIST_HEAD, encoding="utf-8")

    assert get_property(ctx, "workers") == "a|1|developer|fixing|0\nb|2|reviewer|reviewing|1"
    assert get_property(ctx, "state") == "building"


def test_team_chat_set_property_over_list_value_replaces_all_its_items(ctx):
    ctx.write_text(LIST_HEAD, encoding="utf-8")

    set_property(ctx, "workers", "none")

    assert get_property(ctx, "workers") == "none"
    assert get_property(ctx, "state") == "building"
    assert "- a|1" not in ctx.read_text() and "- b|2" not in ctx.read_text()


def test_team_chat_set_project_configuration_is_refused_and_leaves_file_unchanged(ctx):
    before = ctx.read_text()

    with pytest.raises(ContextFileError):
        set_property(ctx, "project-configuration", "{}")

    assert ctx.read_text() == before


def test_chat_property_cli_set_project_configuration_exits_2(ctx):
    r = run("chat_property.py", "--context-file", str(ctx), "set", "project-configuration", "{}")

    assert r.returncode == 2 and r.stderr


@pytest.mark.parametrize("args", [["get", "state"], ["set", "state", "done"]])
def test_chat_property_cli_missing_file_exits_2(tmp_path, args):
    r = run("chat_property.py", "--context-file", str(tmp_path / "missing.md"), *args)

    assert r.returncode == 2 and r.stderr


def test_team_chat_troubleshooter_identity_can_post_and_ask(ctx):
    write_entry(ctx, "Troubleshooter-a1b2c3", "last-failure", "state was corrupt")
    ask_question(ctx, "Troubleshooter-a1b2c3", "Reset to implementing?")

    posted, asked = entries(ctx)
    assert (posted.name, posted.writer) == ("Troubleshooter", "Troubleshooter-a1b2c3")
    assert (asked.name, asked.tag) == ("Troubleshooter", "question")
    assert "Reset to implementing?" in get_open_question(ctx).text


def test_chat_ask_cli_troubleshooter_question_is_found_by_chat_question(ctx):
    asked = run("chat_ask.py", "--context-file", str(ctx), "--identity", "Troubleshooter-a1b2c3",
                stdin="Reset to implementing?")
    found = run("chat_question.py", "--context-file", str(ctx))

    assert asked.returncode == 0
    assert found.returncode == 0
    assert json.loads(found.stdout)["asked_by"].startswith("Troubleshooter")


@pytest.mark.parametrize("identity", ["Bogus-1", "Dev eloper", ""])
def test_chat_ask_cli_bad_identity_exits_2_and_leaves_file_unchanged(ctx, identity):
    before = ctx.read_text()

    r = run("chat_ask.py", "--context-file", str(ctx), "--identity", identity, stdin="Which one?")

    assert r.returncode == 2 and r.stderr
    assert ctx.read_text() == before
