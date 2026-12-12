import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from context_chat import (  # noqa: E402
    Entry, format_entry, parse_entries, latest, latest_matching, legacy_tag, new_id,
)

TS = "2026-12-12T04:12:33-08:00"


def make_entries():
    return [
        Entry("Researcher", TS, "spec-research-1", "a"),
        Entry("Hacker", TS, "work-1", "b"),
        Entry("Researcher", TS, "readiness-research-2", "c"),
    ]


def roundtrip(text):
    out = parse_entries(format_entry("Hacker", TS, "work-abc123", text))
    assert len(out) == 1
    return out[0]


# ---------------------------------------------------------------------------
# format_entry / parse_entries round trip
# ---------------------------------------------------------------------------

def test_context_chat_roundtrip_single_line_preserves_header_fields_and_text():
    entry = roundtrip("hello")

    assert (entry.name, entry.timestamp, entry.id, entry.tag, entry.text) == (
        "Hacker", TS, "work-abc123", "work", "hello",
    )


@pytest.mark.parametrize("text", [
    "one\n\ntwo\n\n\nthree",
    "```python\nx = 1\n\n## not a header\n```",
    "## Reviewer (2026-01-01T00:00:00+00:00) - x-1\nbody",
    "> quoted\n>tight\n   indented",
])
def test_context_chat_roundtrip_tricky_text_is_preserved_losslessly(text):
    assert roundtrip(text).text == text


def test_context_chat_roundtrip_consumed_flag_is_preserved():
    out = parse_entries(format_entry("User", TS, "a-1", "hi", consumed=True))

    assert out[0].consumed is True


def test_context_chat_parse_entry_without_consumed_marker_is_not_consumed():
    out = parse_entries(format_entry("User", TS, "a-1", "hi"))

    assert out[0].consumed is False


# ---------------------------------------------------------------------------
# Entry boundaries
# ---------------------------------------------------------------------------

def test_context_chat_parse_empty_body_returns_no_entries():
    assert parse_entries("") == []


def test_context_chat_parse_ignores_non_entry_text_and_splits_entries_by_quote():
    body = (
        "# title\n\nfree text\n\n"
        + format_entry("A", TS, "x-1", "first")
        + "\nstray text\n\n"
        + format_entry("B", TS, "y-2", "second\nline")
        + "<!-- section:Project Configuration -->\n{}\n"
    )

    out = parse_entries(body)

    assert [(e.name, e.text) for e in out] == [("A", "first"), ("B", "second\nline")]


def test_context_chat_parse_header_without_quote_yields_empty_entry():
    out = parse_entries(f"## A ({TS}) - x-1\nplain")

    assert out[0].text == ""


def test_context_chat_entry_with_untagged_id_has_empty_tag():
    assert Entry("A", TS, "abc123", "").tag == ""


# ---------------------------------------------------------------------------
# Lookup and ids
# ---------------------------------------------------------------------------

def test_context_chat_latest_returns_newest_entry_for_member():
    assert latest(make_entries(), "Researcher").text == "c"


def test_context_chat_latest_for_unknown_member_returns_none():
    assert latest(make_entries(), "Nobody") is None


def test_context_chat_latest_matching_applies_predicate_to_member_entries():
    found = latest_matching(make_entries(), "Researcher", lambda e: e.tag == "spec-research")

    assert found.text == "a"


def test_context_chat_new_id_with_tag_is_prefixed_by_tag():
    assert new_id("work").startswith("work-")


@pytest.mark.parametrize("section, tag", [
    ("Fix 3", "work"),
    ("Spec Research", "spec-research"),
    ("Bogus", None),
])
def test_context_chat_legacy_tag_maps_section_names_to_tags(section, tag):
    assert legacy_tag(section) == tag


def test_context_chat_entry_with_hyphenated_unregistered_id_has_empty_tag():
    entry = Entry("User", TS, "my-custom-id", "hi")

    assert entry.tag == ""
