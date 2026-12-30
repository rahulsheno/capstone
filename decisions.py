"""Per-domain task approval policy (adapted from n8n-io/nod decisions.ts, Apache-2.0).

Allows "Allow on <host> for this task" for routine browsing actions on the same host
while ALWAYS requiring fresh explicit approval for payments, checkout, submits,
logins, passwords, OTPs, deletes, code execution, memory edits, and MCP calls.
"""
import re
from urllib.parse import urlsplit

SENSITIVE_ACTION_RE = re.compile(
    r"\b(?:pay|payment|checkout|purchase|buy now|place order|charge|deposit|refund|"
    r"card|cvv|cvc|otp|one[- ]time|passcode|password|sign[- ]?in|log[- ]?in|"
    r"confirm (?:booking|reservation|order)|submit|send email|send|delete|remove|cancel)\b",
    re.I,
)

SCOPED_OPS = frozenset({"browser_snapshot", "browser_click", "browser_type", "browser_select", "fetch_url"})


def host_of(url):
    try:
        return (urlsplit(str(url)).hostname or "").lower().rstrip(".")
    except Exception:
        return ""


def is_sensitive(text):
    return bool(SENSITIVE_ACTION_RE.search(str(text or "")))


class TaskDecisions:
    """In-memory, single-task grant set. Never persists across tasks."""

    def __init__(self):
        self._allowed_hosts = set()

    def reset(self):
        self._allowed_hosts.clear()

    def allow_host(self, host, op=""):
        host = str(host or "").lower().rstrip(".")
        if host and op in SCOPED_OPS:
            self._allowed_hosts.add((op, host))
            if op in ("browser_click", "browser_type", "browser_select"):
                # Granting interaction on a host covers routine clicks/types/selects on that same host.
                self._allowed_hosts.add(("browser_interact", host))

    def is_allowed(self, op, host):
        host = str(host or "").lower().rstrip(".")
        if not host or op not in SCOPED_OPS:
            return False
        if (op, host) in self._allowed_hosts:
            return True
        if op in ("browser_click", "browser_type", "browser_select") and ("browser_interact", host) in self._allowed_hosts:
            return True
        return False

    def approve_or_prompt(self, gate, op, url, message, action_detail=""):
        """Auto-allow routine actions for an already-approved host; always prompt if sensitive."""
        host = host_of(url)
        sensitive = is_sensitive(action_detail) or is_sensitive(message)
        if not sensitive and host and self.is_allowed(op, host):
            gate.check()
            return "auto"
        if sensitive or not host or op not in SCOPED_OPS:
            gate.approve(message)
            return "once"
        # Offer "Allow once" or "Allow on <host> for this task"
        scope_label = f"Allow on {host} for this task"
        choices = ["Allow once", scope_label]
        gate.check()
        answer = []
        # Reuse Lumen's native multi-button review bar when GUI supports it.
        gate.emit("browser_review", (message, choices, answer, None))
        import time
        while not answer:
            gate.check()
            time.sleep(0.04)
        gate.check()
        picked = answer[0][0] if isinstance(answer[0], tuple) else answer[0]
        if picked == scope_label:
            self.allow_host(host, op)
            return "scoped"
        return "once"
