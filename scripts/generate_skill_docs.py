"""
generate_skill_docs.py — regenerates every plugins/*/skills/*/SKILL.md from its
SKILL.jinja template. Run this after editing a SKILL.jinja or the shared
_common.jinja include.

Usage:
    python3 scripts/generate_skill_docs.py
"""

import glob
import os
import sys

from jinja2 import Environment, FileSystemLoader

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def generate_for_skills_dir(skills_dir: str) -> list[str]:
    env = Environment(
        loader=FileSystemLoader(skills_dir),
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )

    generated = []
    for jinja_path in sorted(glob.glob(os.path.join(skills_dir, "*", "SKILL.jinja"))):
        skill_name = os.path.basename(os.path.dirname(jinja_path))
        template = env.get_template(f"{skill_name}/SKILL.jinja")
        output = template.render()

        md_path = jinja_path[: -len("SKILL.jinja")] + "SKILL.md"
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(output)
        generated.append(md_path)

    return generated


def main() -> int:
    skills_dirs = sorted(glob.glob(os.path.join(REPO_ROOT, "plugins", "*", "skills")))
    if not skills_dirs:
        print("No plugins/*/skills directories found.")
        return 0

    total = 0
    for skills_dir in skills_dirs:
        for path in generate_for_skills_dir(skills_dir):
            print(f"Generated {os.path.relpath(path, REPO_ROOT)}")
            total += 1

    print(f"{total} SKILL.md file(s) generated.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
