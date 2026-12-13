#!/usr/bin/env python3
"""Ask the user a question in the team chat. The question comes from stdin.
  chat_ask.py --context-file <path> --identity <identity> <<'Q' ... Q
Prints the entry ID. Exit 2 on bad arguments."""

import argparse
import sys

from team_chat import ContextFileError, ask_question


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--context-file", required=True)
    p.add_argument("--identity", required=True)
    args = p.parse_args(argv)
    try:
        entry = ask_question(args.context_file, args.identity, sys.stdin.read())
    except (ContextFileError, TimeoutError, OSError, UnicodeDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(entry.id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
