"""Periodic cleanup and deduplication for Lumen's Markdown memory files.

Adapted from n8n-io/nod memory-curator patterns (Apache-2.0).
Removes exact/near-duplicate bullets and template placeholders safely,
never silently discarding distinct user facts.
"""
import re
import persona_memory

PLACEHOLDER_RE = re.compile(r"^\s*-\s*\([^)]*(?:appear here|preferences here|add your)[^)]*\)\s*$", re.I)
STOP = frozenset({"the", "a", "an", "and", "or", "is", "are", "to", "of", "in", "for", "on", "with", "my", "i"})


def _tokens(text):
    return {t for t in re.findall(r"[a-z0-9]{2,}", text.casefold()) if t not in STOP}


def _jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def curate_text(raw, similarity=0.74):
    """Return (cleaned_text, stats_dict) deduplicating bullets and stripping stale placeholders."""
    lines = raw.splitlines()
    headers = []
    bullets = []
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("-"):
            if PLACEHOLDER_RE.match(stripped):
                bullets.append(("__placeholder__", stripped))
            else:
                bullets.append(("fact", stripped))
        elif stripped:
            headers.append(line)

    real_facts = [text for kind, text in bullets if kind == "fact"]
    kept = []
    kept_tokens = []
    removed_dupes = 0
    removed_placeholders = 0

    for kind, text in bullets:
        if kind == "__placeholder__":
            if real_facts:
                removed_placeholders += 1
            else:
                kept.append(text)
            continue
        body = text.lstrip("-").strip()
        toks = _tokens(body)
        norm = re.sub(r"[^\w]+", " ", body.casefold()).strip()
        duplicate = False
        for i, prev in enumerate(kept):
            prev_body = prev.lstrip("-").strip()
            prev_norm = re.sub(r"[^\w]+", " ", prev_body.casefold()).strip()
            if norm == prev_norm or (len(toks) >= 3 and _jaccard(toks, kept_tokens[i]) >= similarity):
                # Keep whichever version is longer/more informative.
                if len(body) > len(prev_body):
                    kept[i] = text
                    kept_tokens[i] = toks
                removed_dupes += 1
                duplicate = True
                break
        if not duplicate:
            kept.append(text)
            kept_tokens.append(toks)

    out_lines = []
    if headers:
        out_lines.extend(headers)
        out_lines.append("")
    out_lines.extend(kept)
    cleaned = "\n".join(out_lines).rstrip() + "\n"
    return cleaned, {
        "before": len(bullets),
        "after": len(kept),
        "removed_dupes": removed_dupes,
        "removed_placeholders": removed_placeholders,
    }


def curate_file(home, name="MEMORY.md", dry_run=False):
    raw = persona_memory.read_memory_file(home, name)
    cleaned, stats = curate_text(raw)
    if not dry_run and cleaned != raw:
        persona_memory.write_memory_file(home, name, cleaned)
    return cleaned, stats


def curate_all(home, dry_run=False):
    summary = {}
    for fname in sorted(persona_memory.AGENT_WRITABLE):
        _, stats = curate_file(home, fname, dry_run=dry_run)
        summary[fname] = stats
    return summary
