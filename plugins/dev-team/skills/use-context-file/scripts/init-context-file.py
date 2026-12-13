#!/usr/bin/env python3
"""Initialise the dev-team context file at a given path.

Usage: init-context-file.py <work-item-id> <context-file> [--invocation-prompt <text>]
           [--untracked] [--plan-file <path>] [--source-checkout <path>]

Creates the file with default frontmatter if it does not already exist, with the merged
project configuration embedded right after it, followed by the verbatim invocation prompt
(if given) as the discussion's first entry, from `User` — the configuration computed once here so
callers never need to invoke get-project-configuration themselves for a context file
that already has one. Creates parent directories as needed. Exits non-zero on error.

`--invocation-prompt` is optional and a no-op when the file already exists (it is only
ever recorded the one time the file is created). Omit it for a context file created by
a skill that isn't itself the top-level entry point for a user-invoked command — e.g. a
skill resolving the context file mid-pipeline, where the invocation prompt was already
recorded (or deliberately not available) at creation time.

`--untracked`, `--plan-file` and `--source-checkout` record what `/implement` was given, for the
Researcher's `research-spec` skill: `--untracked` marks `<work-item-id>` as a locally-generated
slug rather than a tracker key, and the rest say where the input lives. Like
`--invocation-prompt`, they only take effect when the file is created.

The Project Configuration section uses the same `<!-- section:Project Configuration -->`
sentinel and plain-JSON body that dev_team.py's PipelineContext reads and writes, so a
context file is interchangeable regardless of which of the two ever creates it first.
"""

import argparse
import datetime
import json
import sys
from pathlib import Path

_TEMPLATE_PATH = Path(__file__).parent.parent / "assets" / "context_template.md"
_MERGE_CONFIG_SCRIPTS_DIR = (
    Path(__file__).resolve().parent.parent.parent / "get-project-configuration" / "scripts"
)

_CHAT_SCRIPTS_DIR = Path(__file__).resolve().parent.parent.parent / "workflow-orchestrate" / "scripts"

sys.path.insert(0, str(_MERGE_CONFIG_SCRIPTS_DIR))
sys.path.insert(0, str(_CHAT_SCRIPTS_DIR))
from context_chat import format_entry, new_id, now_timestamp  # noqa: E402
from merge_config import YamlParseError, build_merged_config  # noqa: E402


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="init-context-file.py")
    parser.add_argument("work_item_id", metavar="work-item-id")
    parser.add_argument("context_file", metavar="context-file")
    parser.add_argument("--invocation-prompt", default="")
    parser.add_argument(
        "--untracked", action="store_true",
        help="work-item-id is a locally-generated slug, not a tracker key",
    )
    parser.add_argument("--plan-file", default="")
    parser.add_argument("--source-checkout", default="")
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args(sys.argv[1:])
    context_path = Path(args.context_file).expanduser()

    if context_path.exists():
        return

    try:
        config = build_merged_config()
    except (YamlParseError, RuntimeError) as e:
        print(f"Error: could not compute project configuration: {e}", file=sys.stderr)
        sys.exit(1)

    context_path.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.datetime.now().isoformat()
    template = _TEMPLATE_PATH.read_text(encoding="utf-8")
    content = template.format(
        work_item_id=args.work_item_id,
        timestamp=timestamp,
        tracked_work_item="false" if args.untracked else "true",
        plan_file=args.plan_file,
        source_checkout=args.source_checkout,
    )
    content += (
        "\n<!-- section:Project Configuration -->\n\n"
        f"{json.dumps(config, indent=2)}\n"
    )
    if args.invocation_prompt:
        content += "\n" + format_entry(
            "User", now_timestamp(), new_id("invocation"), args.invocation_prompt
        )
    context_path.write_text(content, encoding="utf-8")


if __name__ == "__main__":
    main()
