"""On-demand SKILL.md loader inspired by Hermes Agent (agentskills.io pattern)."""
from pathlib import Path
import re

SKILLS_DIR = Path(__file__).with_name("skills")


def _parse_frontmatter(text):
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if not match:
        return {}, text
    meta = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    return meta, match.group(2).strip()


def discover_skills(skills_dir=None):
    """Return [{name, description, path}] for all valid SKILL.md folders."""
    base = Path(skills_dir) if skills_dir else SKILLS_DIR
    if not base.exists():
        return []
    found = []
    for skill_md in sorted(base.glob("*/SKILL.md")):
        try:
            raw = skill_md.read_text(encoding="utf-8")
        except OSError:
            continue
        meta, _ = _parse_frontmatter(raw)
        name = meta.get("name") or skill_md.parent.name
        desc = meta.get("description") or "Local skill instructions."
        found.append({"name": name, "description": desc, "path": str(skill_md)})
    return found


def skill_catalog_prompt(skills_dir=None):
    items = discover_skills(skills_dir)
    if not items:
        return ""
    lines = ["Available on-demand skills (call load_skill(name) when relevant):"]
    for s in items:
        lines.append(f"- {s['name']}: {s['description']}")
    return "\n".join(lines)


def load_skill(name, skills_dir=None):
    target = str(name).strip().lower()
    for s in discover_skills(skills_dir):
        if s["name"].lower() == target or Path(s["path"]).parent.name.lower() == target:
            raw = Path(s["path"]).read_text(encoding="utf-8")
            _, body = _parse_frontmatter(raw)
            return body[:6000]
    raise ValueError(f"Skill not found: {name}")
