#!/usr/bin/env python3
"""Write a message to a dev-team context file. The message comes from stdin.

  context_write.py --context-file <path> --writer <identity> --topic <tag> <<'MSG' ... MSG

If the last entry has the same writer identity and the same topic, the message is appended to
it; otherwise it starts a new `## <Type> (<DateTime>) - <topic>-<id> [<identity>]` entry. Takes
the file lock and replaces the file atomically. Prints the entry ID. Exit 2 on bad arguments."""

import argparse
import sys

from context_file import ContextFileError, write_entry


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--context-file", required=True)
    p.add_argument("--writer", required=True, help="unique writer identity, e.g. Developer-3f9a1c, or User")
    p.add_argument("--topic", required=True, help="activity tag, e.g. work, brief, user-input")
    args = p.parse_args(argv)
    try:
        entry = write_entry(args.context_file, args.writer, args.topic, sys.stdin.read())
    except (ContextFileError, TimeoutError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(entry.id)
    return 0


if __name__ == "__main__":
    sys.exit(main())
