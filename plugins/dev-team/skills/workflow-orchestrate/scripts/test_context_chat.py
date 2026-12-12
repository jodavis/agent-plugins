import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from context_chat import (  # noqa: E402
    Entry, format_entry, parse_entries, latest, latest_matching, legacy_tag, new_id,
)

TS = "2026-12-12T04:12:33-08:00"


class TestRoundTrip(unittest.TestCase):
    def roundtrip(self, text):
        out = parse_entries(format_entry("Hacker", TS, "work-abc123", text))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].text, text)
        return out[0]

    def test_single_line(self):
        e = self.roundtrip("hello")
        self.assertEqual((e.name, e.timestamp, e.id, e.tag), ("Hacker", TS, "work-abc123", "work"))

    def test_multi_paragraph_with_blank_lines(self):
        self.roundtrip("one\n\ntwo\n\n\nthree")

    def test_code_fence(self):
        self.roundtrip("```python\nx = 1\n\n## not a header\n```")

    def test_heading_inside_quote(self):
        self.roundtrip("## Reviewer (2026-01-01T00:00:00+00:00) - x-1\nbody")

    def test_nested_quote_and_whitespace(self):
        self.roundtrip("> quoted\n>tight\n   indented")

    def test_consumed_marker(self):
        out = parse_entries(format_entry("User", TS, "a-1", "hi", consumed=True))
        self.assertTrue(out[0].consumed)

    def test_not_consumed_by_default(self):
        self.assertFalse(parse_entries(format_entry("User", TS, "a-1", "hi"))[0].consumed)


class TestBoundaries(unittest.TestCase):
    def test_empty_body(self):
        self.assertEqual(parse_entries(""), [])

    def test_ignores_non_entry_text_and_splits_by_quote(self):
        body = (
            "# title\n\nfree text\n\n"
            + format_entry("A", TS, "x-1", "first")
            + "\nstray text\n\n"
            + format_entry("B", TS, "y-2", "second\nline")
            + "<!-- section:Project Configuration -->\n{}\n"
        )
        out = parse_entries(body)
        self.assertEqual([(e.name, e.text) for e in out], [("A", "first"), ("B", "second\nline")])

    def test_header_without_quote_is_empty_entry(self):
        out = parse_entries(f"## A ({TS}) - x-1\nplain")
        self.assertEqual(out[0].text, "")

    def test_untagged_id(self):
        self.assertEqual(Entry("A", TS, "abc123", "").tag, "")


class TestLookup(unittest.TestCase):
    def setUp(self):
        self.entries = [
            Entry("Researcher", TS, "spec-research-1", "a"),
            Entry("Hacker", TS, "work-1", "b"),
            Entry("Researcher", TS, "readiness-research-2", "c"),
        ]

    def test_latest(self):
        self.assertEqual(latest(self.entries, "Researcher").text, "c")

    def test_latest_none(self):
        self.assertIsNone(latest(self.entries, "Nobody"))

    def test_latest_matching(self):
        self.assertEqual(latest_matching(self.entries, "Researcher", lambda e: e.tag == "spec-research").text, "a")

    def test_new_id_and_legacy_tag(self):
        self.assertTrue(new_id("work").startswith("work-"))
        self.assertEqual(legacy_tag("Fix 3"), "work")
        self.assertEqual(legacy_tag("Spec Research"), "spec-research")
        self.assertIsNone(legacy_tag("Bogus"))


if __name__ == "__main__":
    unittest.main()
