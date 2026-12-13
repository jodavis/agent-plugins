#!/usr/bin/env python3
"""Read the team chat.
  chat_read.py --context-file <path> --identity <identity> [--all] [--topic <topic>]
Default: the messages this identity has not read yet, which are then marked read.
--all: everything, to orient yourself: the properties, the project configuration and the whole
discussion, with a divider before the first message you had not read; all are marked read.
--topic: only messages on that topic (with --all, every message on it)."""

import argparse
import sys

from team_chat import ContextFileError, read_all, read_new


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--context-file", required=True)
    p.add_argument("--identity", required=True)
    p.add_argument("--all", action="store_true")
    p.add_argument("--topic")
    args = p.parse_args(argv)
    read = read_all if args.all else read_new
    try:
        out = read(args.context_file, args.identity, args.topic)
    except (ContextFileError, TimeoutError, OSError, UnicodeDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
