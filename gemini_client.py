"""Gemini REST API client for Lumen (replaces Ollama Cloud).

API keys are read from GEMINI_API_KEY or DPAPI-encrypted vault.db (kind='gemini_key').
Keys are sent via the x-goog-api-key header, never in URLs or source code.
"""
import http.client
import json
import os
import re
import time

HOST = "generativelanguage.googleapis.com"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
MODEL_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}$")


def _clean_model(model):
    name = (model or DEFAULT_MODEL).strip()
    if name.startswith("models/"):
        name = name[len("models/"):]
    if not MODEL_RE.fullmatch(name):
        raise ValueError("Invalid Gemini model name.")
    return name


def save_api_key(store, key):
    key = (key or "").strip()
    if not key or any(ch.isspace() for ch in key):
        raise ValueError("Enter a valid Gemini API key without spaces.")
    existing = [k for k, _ in store.items("gemini_key")]
    for old_k in existing[1:]:
        store.remove(old_k)
    if existing:
        store.update("gemini_key", existing[0], {"key": key})
        return existing[0]
    return store.save("gemini_key", {"key": key})


def clear_api_key(store):
    for k, _ in list(store.items("gemini_key")):
        store.remove(k)


def get_api_key(store=None):
    if store is not None:
        rec = next(store.items("gemini_key"), None)
        if rec and isinstance(rec[1], dict):
            val = str(rec[1].get("key", "")).strip()
            if val:
                return val
    return os.environ.get("GEMINI_API_KEY", "").strip()


def key_status(store=None):
    if store is not None:
        rec = next(store.items("gemini_key"), None)
        if rec and isinstance(rec[1], dict) and str(rec[1].get("key", "")).strip():
            return "Configured (encrypted in local vault)"
    if os.environ.get("GEMINI_API_KEY", "").strip():
        return "Configured via GEMINI_API_KEY environment variable"
    return "Not configured"


def _require_key(api_key=None, store=None):
    key = (api_key or "").strip() or get_api_key(store)
    if not key:
        raise RuntimeError("Gemini API key is not configured. Add it in Settings → Connectors.")
    return key


def _request(method, path, body=None, api_key="", timeout=60, retries=4):
    for attempt in range(retries + 1):
        conn = http.client.HTTPSConnection(HOST, 443, timeout=timeout)
        try:
            headers = {"x-goog-api-key": api_key}
            payload = None
            if body is not None:
                payload = json.dumps(body).encode("utf-8")
                headers["Content-Type"] = "application/json"
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            raw = resp.read(2_000_000)
            if resp.status in (429, 502, 503, 504) and attempt < retries:
                text = raw.decode("utf-8", errors="replace")
                m = re.search(r"retry in (\d+(?:\.\d+)?)s", text, re.I)
                wait_s = min(20.0, max(2.0, float(m.group(1)) + 0.5)) if m else min(15.0, 3.0 * (attempt + 1))
                time.sleep(wait_s)
                continue
            if resp.status != 200:
                from model_errors import format_api_error
                raise RuntimeError(format_api_error("Gemini API", resp.status, raw, secrets=(api_key,)))
            return json.loads(raw.decode("utf-8", errors="replace"))
        finally:
            conn.close()


def _extract_text(data):
    candidates = data.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini returned no candidates.")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "".join(str(p.get("text", "")) for p in parts if isinstance(p, dict) and "text" in p).strip()
    if not text:
        raise ValueError("Gemini returned an empty response.")
    return text


def list_models(api_key=None, store=None, timeout=10):
    key = _require_key(api_key, store)
    data = _request("GET", "/v1beta/models", api_key=key, timeout=timeout)
    models = []
    for item in data.get("models", []):
        methods = item.get("supportedGenerationMethods") or []
        name = str(item.get("name", ""))
        if "generateContent" in methods and name.startswith("models/gemini-"):
            models.append(name[len("models/"):])
    return models


def _thinking_cfg(thinking_level):
    lvl = str(thinking_level or "Default").strip().lower()
    budgets = {"off": 0, "low": 1024, "medium": 4096, "high": 8192}
    if lvl in budgets:
        return {"thinkingConfig": {"thinkingBudget": budgets[lvl]}}
    return {}


def generate(prompt, model=DEFAULT_MODEL, api_key=None, store=None, structured=False, timeout=60, thinking_level=None):
    key = _require_key(api_key, store)
    model = _clean_model(model)
    cfg = {"temperature": 0.1, "maxOutputTokens": 2048, **_thinking_cfg(thinking_level)}
    if structured:
        cfg["responseMimeType"] = "application/json"
    body = {
        "contents": [{"role": "user", "parts": [{"text": str(prompt)}]}],
        "generationConfig": cfg,
    }
    data = _request("POST", f"/v1beta/models/{model}:generateContent", body=body, api_key=key, timeout=timeout)
    return _extract_text(data)


def generate_stream(prompt, model=DEFAULT_MODEL, api_key=None, store=None, on_chunk=None, stop_event=None, timeout=60, thinking_level=None):
    """Stream text chunks from Gemini :streamGenerateContent?alt=sse."""
    key = _require_key(api_key, store)
    model = _clean_model(model)
    body = {
        "contents": [{"role": "user", "parts": [{"text": str(prompt)}]}],
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 2048, **_thinking_cfg(thinking_level)},
    }
    conn = http.client.HTTPSConnection(HOST, 443, timeout=timeout)
    parts = []
    try:
        conn.request(
            "POST",
            f"/v1beta/models/{model}:streamGenerateContent?alt=sse",
            body=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
        )
        resp = conn.getresponse()
        if resp.status != 200:
            from model_errors import format_api_error
            raw = resp.read(200_000)
            raise RuntimeError(format_api_error("Gemini API", resp.status, raw, secrets=(key,)))
        while True:
            if stop_event is not None and stop_event.is_set():
                break
            line = resp.readline(65536)
            if not line:
                break
            decoded = line.decode("utf-8", errors="replace").strip()
            if not decoded.startswith("data:"):
                continue
            payload = decoded[5:].strip()
            if not payload or payload == "[DONE]":
                break
            try:
                event = json.loads(payload)
            except json.JSONDecodeError:
                continue
            candidates = event.get("candidates") or []
            if not candidates:
                continue
            for p in (candidates[0].get("content") or {}).get("parts") or []:
                chunk = p.get("text", "")
                if chunk:
                    parts.append(chunk)
                    if on_chunk:
                        on_chunk(chunk)
        result = "".join(parts).strip()
        if not result:
            raise ValueError("Gemini returned an empty streamed response.")
        return result
    finally:
        conn.close()


def _to_gemini_tools(tools):
    if not tools:
        return None
    decls = []
    for t in tools:
        fn = t.get("function") if isinstance(t, dict) else None
        if not fn or not fn.get("name"):
            continue
        params = fn.get("parameters") or {"type": "object", "properties": {}}
        decls.append({
            "name": fn["name"],
            "description": fn.get("description", ""),
            "parameters": params,
        })
    return [{"functionDeclarations": decls}] if decls else None


def chat_tools(messages, tools=None, model=DEFAULT_MODEL, api_key=None, store=None, timeout=60, thinking_level=None):
    """Call Gemini with Ollama/OpenAI-style message & tool schemas."""
    key = _require_key(api_key, store)
    model = _clean_model(model)
    system_parts = []
    contents = []
    for msg in messages:
        role = msg.get("role", "user")
        content = str(msg.get("content") or "")
        if role == "system":
            if content:
                system_parts.append({"text": content})
        elif role == "assistant":
            raw_parts = msg.get("_gemini_parts")
            if isinstance(raw_parts, list) and raw_parts:
                contents.append({"role": "model", "parts": raw_parts})
                continue
            parts = []
            if content:
                parts.append({"text": content})
            for call in msg.get("tool_calls") or []:
                fn = call.get("function") or {}
                part = {"functionCall": {"name": fn.get("name", ""), "args": fn.get("arguments") or {}}}
                sig = call.get("thoughtSignature") or call.get("thought_signature")
                if sig:
                    part["thoughtSignature"] = sig
                parts.append(part)
            if parts:
                contents.append({"role": "model", "parts": parts})
        elif role == "tool":
            # Map back to the most recent function call name when available.
            fn_name = msg.get("name") or "tool"
            if fn_name == "tool":
                for prev in reversed(contents):
                    if prev["role"] == "model":
                        calls = [p["functionCall"]["name"] for p in prev["parts"] if "functionCall" in p]
                        if calls:
                            fn_name = calls[-1]
                            break
            fr_part = {"functionResponse": {"name": fn_name, "response": {"result": content}}}
            img_b64 = msg.get("_gemini_image_b64")
            if contents and contents[-1]["role"] == "user" and any("functionResponse" in p for p in contents[-1]["parts"]):
                contents[-1]["parts"].append(fr_part)
                if img_b64:
                    contents[-1]["parts"].append({"inlineData": {"mimeType": "image/png", "data": img_b64}})
            else:
                parts_u = [fr_part]
                if img_b64:
                    parts_u.append({"inlineData": {"mimeType": "image/png", "data": img_b64}})
                contents.append({"role": "user", "parts": parts_u})
        else:
            contents.append({"role": "user", "parts": [{"text": content}]})

    body = {
        "contents": contents,
        "generationConfig": {"temperature": 0.1, "maxOutputTokens": 2048, **_thinking_cfg(thinking_level)},
    }
    if system_parts:
        body["systemInstruction"] = {"parts": system_parts}
    gtools = _to_gemini_tools(tools)
    if gtools:
        body["tools"] = gtools

    data = _request("POST", f"/v1beta/models/{model}:generateContent", body=body, api_key=key, timeout=timeout)
    candidates = data.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini returned no candidates.")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    texts = []
    tool_calls = []
    for p in parts:
        if "text" in p and not p.get("thought"):
            texts.append(str(p["text"]))
        elif "functionCall" in p:
            fc = p["functionCall"]
            tc = {"function": {"name": fc.get("name", ""), "arguments": fc.get("args") or {}}}
            sig = p.get("thoughtSignature") or p.get("thought_signature")
            if sig:
                tc["thoughtSignature"] = sig
            tool_calls.append(tc)
    out = {"role": "assistant", "content": "".join(texts).strip()}
    if tool_calls:
        out["tool_calls"] = tool_calls
    if parts:
        out["_gemini_parts"] = parts
    return out
