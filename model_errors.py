"""Secret-redacting model error formatter (adapted from n8n-io/nod, Apache-2.0)."""
import json
from urllib.parse import quote


def redact_secrets(text, secrets=()):
    """Replace raw, JSON-escaped, and URL-encoded secret variants with [redacted]."""
    variants = set()
    for secret in secrets:
        if not secret:
            continue
        s = str(secret)
        variants.add(s)
        variants.add(json.dumps(s)[1:-1])
        try:
            variants.add(quote(s, safe=""))
        except Exception:
            pass
    ordered = sorted(variants, key=len, reverse=True)
    result = str(text)
    for token in ordered:
        if token in result:
            result = result.replace(token, "[redacted]")
    return result


def format_api_error(service, status, raw_body, secrets=()):
    """Keep specific HTTP status and upstream reason while redacting any secrets."""
    detail = raw_body.decode("utf-8", errors="replace") if isinstance(raw_body, bytes) else str(raw_body)
    detail = detail[:2000].strip()
    reason = detail
    try:
        parsed = json.loads(detail)
        err = parsed.get("error", parsed) if isinstance(parsed, dict) else parsed
        if isinstance(err, dict):
            bits = []
            for field in ("message", "status", "code", "type"):
                val = err.get(field)
                if isinstance(val, (str, int)):
                    bits.append(f"{field}: {val}")
            if bits:
                reason = "; ".join(bits)
        elif isinstance(err, str):
            reason = err
    except Exception:
        pass
    safe = redact_secrets(reason, secrets)[:600]
    hint = ""
    if status == 429:
        hint = " (rate limit or quota exceeded — retry later or switch model)"
    elif status in (401, 403):
        hint = " (check API key permissions)"
    elif status == 404:
        hint = " (model may be unavailable or retired — pick another model in Settings)"
    return f"{service} returned HTTP {status}{hint}: {safe}"
