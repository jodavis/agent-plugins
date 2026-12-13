#!/usr/bin/env python3
"""Print the question waiting for the user, if any.
  chat_question.py --context-file <path>
Prints JSON `{"id": ..., "asked_by": ..., "question": ...}` and exits 0 when a question is
waiting; prints nothing and exits 1 when none is. Exit 2 on a bad file."""

import argparse
import json
import sys

from team_chat import ContextFileError, get_open_question, question_text


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--context-file", required=True)
    args = p.parse_args(argv)
    try:
        entry = get_open_question(args.context_file)
    except (ContextFileError, OSError, UnicodeDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if entry is None:
        return 1
    print(json.dumps({"id": entry.id, "asked_by": entry.writer, "question": question_text(entry)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
