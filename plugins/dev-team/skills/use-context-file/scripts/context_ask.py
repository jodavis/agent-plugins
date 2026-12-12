#!/usr/bin/env python3
"""Ask the user a question by writing a `question`-tagged entry. The question comes from stdin.

  context_ask.py --context-file <path> --writer <identity> <<'Q' ... Q

The entry text starts with `Question for the user:`. The question stays open until a `User`
entry comes after it. Prints the entry ID."""

import argparse
import sys

from context_file import ContextFileError, ask_question


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--context-file", required=True)
    p.add_argument("--writer", required=True)
    args = p.parse_args(argv)
    try:
        entry = ask_question(args.context_file, args.writer, sys.stdin.read())
    except (ContextFileError, TimeoutError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(entry.id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
