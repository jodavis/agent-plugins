#!/usr/bin/env python3
"""Get or set one property of the team chat.
  chat_property.py --context-file <path> get <name>
  chat_property.py --context-file <path> set <name> <value>
`get` prints the value (a list one item per line) and exits 0, or exits 1 if it is not set.
`get project-configuration` prints the project configuration JSON. Exit 2 on bad arguments."""

import argparse
import sys

from team_chat import ContextFileError, get_property, set_property


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--context-file", required=True)
    sub = p.add_subparsers(dest="command", required=True)
    g = sub.add_parser("get")
    g.add_argument("name")
    s = sub.add_parser("set")
    s.add_argument("name")
    s.add_argument("value")
    args = p.parse_args(argv)
    try:
        if args.command == "get":
            value = get_property(args.context_file, args.name)
            if value is None:
                return 1
            print(value)
        else:
            set_property(args.context_file, args.name, args.value)
    except (ContextFileError, TimeoutError, OSError, UnicodeDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
