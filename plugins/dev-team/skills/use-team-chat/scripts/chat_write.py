#!/usr/bin/env python3
"""Post a message to the team chat. The message comes from stdin.
  chat_write.py --context-file <path> --identity <identity> --topic <topic> <<'MSG' ... MSG
Prints the entry ID. Exit 2 on bad arguments."""

import argparse
import sys

from team_chat import ContextFileError, write_entry


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--context-file", required=True)
    p.add_argument("--identity", required=True, help="your unique identity, e.g. Developer-3f9a1c, or User")
    p.add_argument("--topic", required=True, help="the activity, e.g. work, brief, user-input")
    args = p.parse_args(argv)
    try:
        entry = write_entry(args.context_file, args.identity, args.topic, sys.stdin.read())
    except (ContextFileError, TimeoutError, OSError, UnicodeDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(entry.id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
