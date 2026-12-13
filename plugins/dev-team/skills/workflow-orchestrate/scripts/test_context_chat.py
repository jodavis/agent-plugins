import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))

from context_chat import (  # noqa: E402
    Entry, format_entry, parse_entries, latest, latest_matching, new_id,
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




def test_context_chat_entry_with_hyphenated_unregistered_id_has_empty_tag():
    entry = Entry("User", TS, "my-custom-id", "hi")

    assert entry.tag == ""
