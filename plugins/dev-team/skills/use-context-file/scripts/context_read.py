#!/usr/bin/env python3
"""Read the discussion of a dev-team context file.

  context_read.py --context-file <path> --reader <identity> [--since-last-read]
                  [--include-frontmatter] [--include-config] [--tag <tag>]

Default: the full discussion with a `--- new entries below ---` line before the first entry this
reader has not read; marks nothing. --since-last-read: only entries not yet read by this reader,
then marks them read (for readers that persist between calls). Frontmatter and the Project
Configuration are left out unless asked for."""

import argparse
import sys

from context_file import ContextFileError, read_discussion


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--context-file", required=True)
    p.add_argument("--reader", required=True)
    p.add_argument("--since-last-read", action="store_true")
    p.add_argument("--include-frontmatter", action="store_true")
    p.add_argument("--include-config", action="store_true")
    p.add_argument("--tag")
    args = p.parse_args(argv)
    try:
        out = read_discussion(args.context_file, args.reader, args.since_last_read,
                              args.include_frontmatter, args.include_config, args.tag)
    except (ContextFileError, TimeoutError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
