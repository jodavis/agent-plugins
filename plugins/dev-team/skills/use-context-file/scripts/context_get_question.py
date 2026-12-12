#!/usr/bin/env python3
"""Print the open question of a dev-team context file, if any.

  context_get_question.py --context-file <path>

Prints JSON `{"id": ..., "question": ...}` and exits 0 when a `question` entry has no `User`
entry after it. Prints nothing and exits 1 when no question is open. Exit 2 on a bad file."""

import argparse
import json
import sys

from context_file import ContextFileError, get_open_question, question_text


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--context-file", required=True)
    args = p.parse_args(argv)
    try:
        entry = get_open_question(args.context_file)
    except ContextFileError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if entry is None:
        return 1
    print(json.dumps({"id": entry.id, "question": question_text(entry)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
