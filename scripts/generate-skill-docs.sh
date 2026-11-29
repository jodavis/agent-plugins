#!/usr/bin/env bash
# Regenerates every plugins/*/skills/*/SKILL.md from its SKILL.tt template via T4
# (dotnet-t4). Run this after editing a SKILL.tt or the shared _common.ttinclude.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

dotnet tool restore

shopt -s nullglob globstar
templates=(plugins/*/skills/*/SKILL.tt)

if [ ${#templates[@]} -eq 0 ]; then
  echo "No SKILL.tt templates found under plugins/*/skills/."
  exit 0
fi

for tt in "${templates[@]}"; do
  out="${tt%.tt}.md"
  echo "Generating $out"
  dotnet t4 "$tt" -o "$out"
done
