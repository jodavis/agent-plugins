#!/usr/bin/env python3
"""Maintain the worker registry in a dev-team context file's frontmatter (`workers:`).

  context_workers.py --context-file <path> register --identity Developer-3f9a1c --agent-id <id> --reuse-key developer --step fixing
  context_workers.py --context-file <path> lookup   --reuse-key developer     (prints the entry as JSON; exit 1 if none)
  context_workers.py --context-file <path> replace  --old-identity <old> --identity <new> --agent-id <id> --reuse-key <key> --step <step>
  context_workers.py --context-file <path> remove   --identity <identity>      (exit 1 if not registered)
  context_workers.py --context-file <path> bump     --identity <identity>      (counts one successful resume)

Every change takes the file lock and replaces the file atomically. Exit 2 on bad arguments."""

import argparse
import json
import sys

from context_file import (
    ContextFileError, bump_worker, lookup_worker, register_worker, remove_worker, replace_worker,
)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--context-file", required=True)
    sub = p.add_subparsers(dest="command", required=True)
    reg = sub.add_parser("register")
    reg.add_argument("--identity", required=True)
    reg.add_argument("--agent-id", required=True)
    reg.add_argument("--reuse-key", required=True)
    reg.add_argument("--step", required=True)
    look = sub.add_parser("lookup")
    look.add_argument("--reuse-key", required=True)
    rep = sub.add_parser("replace")
    rep.add_argument("--old-identity", required=True)
    rep.add_argument("--identity", required=True)
    rep.add_argument("--agent-id", required=True)
    rep.add_argument("--reuse-key", required=True)
    rep.add_argument("--step", required=True)
    rem = sub.add_parser("remove")
    rem.add_argument("--identity", required=True)
    bump = sub.add_parser("bump")
    bump.add_argument("--identity", required=True)
    return p


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    path = args.context_file
    try:
        if args.command == "register":
            print(register_worker(path, args.identity, args.agent_id, args.reuse_key, args.step))
        elif args.command == "lookup":
            found = lookup_worker(path, args.reuse_key)
            if found is None:
                return 1
            print(json.dumps(found))
        elif args.command == "replace":
            print(replace_worker(path, args.old_identity, args.identity, args.agent_id,
                                 args.reuse_key, args.step))
        elif args.command == "remove":
            return 0 if remove_worker(path, args.identity) else 1
        else:
            print(bump_worker(path, args.identity))
    except (ContextFileError, TimeoutError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
