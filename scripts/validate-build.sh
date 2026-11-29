#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

# Proves the SKILL.md generation pipeline's dependencies are actually available (not
# just assumed) in whichever environment runs this — plain CI runner or devcontainer —
# and that the templates still render cleanly.
pip install --user --break-system-packages --quiet jinja2
python3 "$SCRIPT_DIR/generate_skill_docs.py"
