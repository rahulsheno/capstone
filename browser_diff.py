"""Line-based DOM/page snapshot differ (adapted from n8n-io/nod, Apache-2.0).

Sends only +added / -removed lines on repeated snapshots of the same document
when the diff is smaller than 65% of the full page, dramatically cutting tokens
and making multi-step browser bookings faster and more reliable.
"""
from difflib import SequenceMatcher
from urllib.parse import urlsplit

DIFF_BUDGET_RATIO = 0.65


def _same_document(a, b):
    if a == b:
        return True
    try:
        ua, ub = urlsplit(a), urlsplit(b)
        return (ua.scheme, ua.netloc, ua.path, ua.query) == (ub.scheme, ub.netloc, ub.path, ub.query)
    except Exception:
        return False


class PageDiffer:
    def __init__(self):
        self._last = None

    def reset(self):
        self._last = None

    def format(self, url, text, full=False):
        lines = text.splitlines()
        prev = self._last
        self._last = (url, lines)
        if full or prev is None or not _same_document(prev[0], url):
            return text
        old_lines = prev[1]
        if old_lines == lines:
            return f"URL: {url}\n(No change since previous snapshot.)"
        sm = SequenceMatcher(a=old_lines, b=lines, autojunk=False)
        removed, added = [], []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag in ("delete", "replace"):
                removed.extend(old_lines[i1:i2])
            if tag in ("insert", "replace"):
                added.extend(lines[j1:j2])
        if not removed and not added:
            return f"URL: {url}\n(No change since previous snapshot.)"
        if lines and (len(removed) + len(added)) > len(lines) * DIFF_BUDGET_RATIO:
            return text
        parts = [f"URL: {url} (diff from previous snapshot)"]
        if removed:
            parts.append(f"Removed ({len(removed)} lines):")
            parts.extend(f"- {ln}" for ln in removed)
        if added:
            parts.append(f"Added ({len(added)} lines):")
            parts.extend(f"+ {ln}" for ln in added)
        diff_text = "\n".join(parts)
        return text if len(diff_text) > len(text) else diff_text
