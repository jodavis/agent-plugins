import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from context_chat import Entry, format_entry, parse_entries  # noqa: E402

TS = "2026-12-12T04:12:33-08:00"


def test_context_chat_roundtrip_writer_identity_in_header():
    out = parse_entries(format_entry("Developer", TS, "work-abc123", "hi", writer="Developer-3f9a1c"))

    assert (out[0].name, out[0].writer, out[0].id) == ("Developer", "Developer-3f9a1c", "work-abc123")


def test_context_chat_header_is_the_writer_identity_and_member_comes_from_it():
    out = parse_entries(f"## Script_Runner-3f9a1c ({TS}) - logs-abc123\n> hi\n")

    assert (out[0].name, out[0].writer) == ("Script Runner", "Script_Runner-3f9a1c")


def test_context_chat_entry_without_unique_writer_is_headed_by_its_type():
    text = format_entry("Script Runner", TS, "logs-abc123", "hi")

    assert text.startswith(f"## Script_Runner ({TS}) - logs-abc123\n")
    assert parse_entries(text)[0].name == "Script Runner"


def test_context_chat_roundtrip_read_markers_are_per_reader():
    out = parse_entries(format_entry("User", TS, "a-1", "hi", read_by={"top-level", "step-machine"}))

    assert out[0].read_by == {"top-level", "step-machine"}
    assert out[0].consumed is True


def test_context_chat_consumed_setter_toggles_only_step_machine():
    e = Entry("User", TS, "a-1", "x", read_by={"other"})
    e.consumed = True
    assert e.read_by == {"other", "step-machine"}
    e.consumed = False
    assert e.read_by == {"other"}


def test_context_chat_writer_member_strips_hex_suffix_and_underscores():
    from context_chat import writer_member
    assert writer_member("Developer-3f9a1c") == "Developer"
    assert writer_member("Script_Runner-3f9a1c") == "Script Runner"
    assert writer_member("User") == "User"


def test_context_chat_open_question_none_open_answered_and_sequential():
    from context_chat import open_question
    q1 = Entry("Orchestrator", TS, "question-1", "Question for the user: a")
    q2 = Entry("Orchestrator", TS, "question-2", "Question for the user: b")
    u = Entry("User", TS, "user-input-1", "ans")

    assert open_question([]) is None
    assert open_question([Entry("Hacker", TS, "work-1", "x")]) is None
    assert open_question([q1]) is q1
    assert open_question([q1, u]) is None
    assert open_question([q1, u, q2]) is q2


def test_context_chat_file_lock_times_out_when_held(tmp_path):
    from context_chat import file_lock
    f = tmp_path / "c.md"
    with file_lock(f):
        with pytest.raises(TimeoutError):
            with file_lock(f, timeout=0.2):
                pass


def test_context_chat_atomic_write_replaces_content_and_leaves_no_temp_files(tmp_path):
    from context_chat import atomic_write
    f = tmp_path / "c.md"
    f.write_text("old")
    atomic_write(f, "new")
    assert f.read_text() == "new"
    assert [p.name for p in tmp_path.iterdir()] == ["c.md"]


@pytest.mark.parametrize("bad", ["Developer\n", "Dev eloper", "a,b", "-x", "x]y"])
def test_context_chat_format_entry_rejects_invalid_writer_or_reader(bad):
    with pytest.raises(ValueError):
        format_entry("Developer", "t", "work-abc123", "x", writer=bad)
    with pytest.raises(ValueError):
        format_entry("Developer", "t", "work-abc123", "x", read_by={bad})


def test_context_chat_writer_member_rejects_trailing_newline():
    from context_chat import writer_member
    with pytest.raises(ValueError):
        writer_member("Developer\n")


def test_context_chat_atomic_write_keeps_existing_file_mode(tmp_path):
    import os
    from context_chat import atomic_write
    p = tmp_path / "ctx.md"
    p.write_text("old", encoding="utf-8")
    os.chmod(p, 0o644)
    atomic_write(p, "new")
    assert oct(os.stat(p).st_mode & 0o777) == oct(0o644)


def test_context_chat_atomic_write_new_file_uses_umask_default(tmp_path):
    import os
    from context_chat import atomic_write
    old = os.umask(0o022)
    try:
        atomic_write(tmp_path / "new.md", "x")
    finally:
        os.umask(old)
    assert oct(os.stat(tmp_path / "new.md").st_mode & 0o777) == oct(0o644)
