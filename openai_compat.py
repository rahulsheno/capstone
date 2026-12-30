"""Shared OpenAI-compatible REST client for cloud providers (NVIDIA NIM, TokenRouter, etc.).

API keys are read from an environment variable or DPAPI-encrypted vault.db record.
Keys are sent via Authorization Bearer header, never in URLs or source code.
"""
import http.client
import json
import os
import re
import time

MODEL_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,160}$")


class OpenAICompatClient:
    def __init__(self, provider, host, default_model, vault_kind, env_var, base_path="/v1"):
        self.provider = provider
        self.host = host
        self.DEFAULT_MODEL = default_model
        self.vault_kind = vault_kind
        self.env_var = env_var
        self.base_path = base_path.rstrip("/")

    def _clean_model(self, model):
        name = (model or self.DEFAULT_MODEL).strip()
        if not MODEL_RE.fullmatch(name):
            raise ValueError(f"Invalid {self.provider} model name.")
        return name

    def save_api_key(self, store, key):
        key = (key or "").strip()
        if not key or any(ch.isspace() for ch in key):
            raise ValueError(f"Enter a valid {self.provider} API key without spaces.")
        existing = [k for k, _ in store.items(self.vault_kind)]
        for old_k in existing[1:]:
            store.remove(old_k)
        if existing:
            store.update(self.vault_kind, existing[0], {"key": key})
            return existing[0]
        return store.save(self.vault_kind, {"key": key})

    def clear_api_key(self, store):
        for k, _ in list(store.items(self.vault_kind)):
            store.remove(k)

    def get_api_key(self, store=None):
        if store is not None:
            rec = next(store.items(self.vault_kind), None)
            if rec and isinstance(rec[1], dict):
                val = str(rec[1].get("key", "")).strip()
                if val:
                    return val
        return os.environ.get(self.env_var, "").strip()

    def key_status(self, store=None):
        if store is not None:
            rec = next(store.items(self.vault_kind), None)
            if rec and isinstance(rec[1], dict) and str(rec[1].get("key", "")).strip():
                return "Configured (encrypted in local vault)"
        if os.environ.get(self.env_var, "").strip():
            return f"Configured via {self.env_var} environment variable"
        return "Not configured"

    def _require_key(self, api_key=None, store=None):
        key = (api_key or "").strip() or self.get_api_key(store)
        if not key:
            raise RuntimeError(f"{self.provider} API key is not configured. Add it in Settings → Connectors.")
        return key

    def _request(self, method, path, body=None, api_key="", timeout=120, retries=5):
        for attempt in range(retries + 1):
            conn = http.client.HTTPSConnection(self.host, 443, timeout=timeout)
            try:
                headers = {"Authorization": f"Bearer {api_key}"}
                payload = None
                if body is not None:
                    payload = json.dumps(body).encode("utf-8")
                    headers["Content-Type"] = "application/json"
                conn.request(method, path, body=payload, headers=headers)
                resp = conn.getresponse()
                raw = resp.read(2_000_000)
                if resp.status in (429, 502, 503, 504) and attempt < retries:
                    retry_after = resp.getheader("Retry-After") or ""
                    try:
                        wait_s = min(20.0, max(2.0, float(retry_after) + 0.5))
                    except ValueError:
                        wait_s = min(15.0, 3.0 * (attempt + 1))
                    time.sleep(wait_s)
                    continue
                if resp.status != 200:
                    from model_errors import format_api_error
                    raise RuntimeError(format_api_error(self.provider, resp.status, raw, secrets=(api_key,)))
                return json.loads(raw.decode("utf-8", errors="replace"))
            finally:
                conn.close()

    def _extract_text(self, data):
        choices = data.get("choices") or []
        if not choices:
            raise ValueError(f"{self.provider} returned no choices.")
        msg = choices[0].get("message") or {}
        text = str(msg.get("content") or "").strip()
        if not text:
            raise ValueError(f"{self.provider} returned an empty response.")
        return text

    def list_models(self, api_key=None, store=None, timeout=15):
        key = self._require_key(api_key, store)
        data = self._request("GET", f"{self.base_path}/models", api_key=key, timeout=timeout)
        return sorted(
            str(item["id"])
            for item in (data.get("data") or [])
            if isinstance(item, dict) and item.get("id")
        )

    @staticmethod
    def _thinking_params(thinking_level):
        lvl = str(thinking_level or "Default").strip().lower()
        if lvl == "off":
            return {"enable_thinking": False}
        if lvl in ("minimal", "low", "medium", "high"):
            return {"reasoning_effort": lvl}
        return {}

    def generate(self, prompt, model=None, api_key=None, store=None, structured=False, timeout=90, thinking_level=None):
        key = self._require_key(api_key, store)
        model = self._clean_model(model)
        body = {
            "model": model,
            "messages": [{"role": "user", "content": str(prompt)}],
            "temperature": 0.1,
            "max_tokens": 4096,
        }
        if structured:
            body["response_format"] = {"type": "json_object"}
        body.update(self._thinking_params(thinking_level))
        data = self._request("POST", f"{self.base_path}/chat/completions", body=body, api_key=key, timeout=timeout)
        return self._extract_text(data)

    def generate_stream(self, prompt, model=None, api_key=None, store=None, on_chunk=None, stop_event=None, timeout=90, thinking_level=None):
        key = self._require_key(api_key, store)
        model = self._clean_model(model)
        body = {
            "model": model,
            "messages": [{"role": "user", "content": str(prompt)}],
            "temperature": 0.1,
            "max_tokens": 4096,
            "stream": True,
            **self._thinking_params(thinking_level),
        }
        conn = http.client.HTTPSConnection(self.host, 443, timeout=timeout)
        parts = []
        try:
            conn.request(
                "POST",
                f"{self.base_path}/chat/completions",
                body=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
            )
            resp = conn.getresponse()
            if resp.status != 200:
                from model_errors import format_api_error
                raw = resp.read(200_000)
                raise RuntimeError(format_api_error(self.provider, resp.status, raw, secrets=(key,)))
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
                choices = event.get("choices") or []
                if not choices:
                    continue
                chunk = (choices[0].get("delta") or {}).get("content") or ""
                if chunk:
                    parts.append(chunk)
                    if on_chunk:
                        on_chunk(chunk)
            result = "".join(parts).strip()
            if not result:
                raise ValueError(f"{self.provider} returned an empty streamed response.")
            return result
        finally:
            conn.close()

    def supports_vision(self, model):
        return self._supports_vision(model)

    @staticmethod
    def _supports_vision(model):
        low = (model or "").lower()
        return any(k in low for k in ("-vl", "vision", "kimi-k2.5", "kimi-k3", "omni", "particle-1", "gemma-4"))

    @staticmethod
    def _to_openai_tools(tools):
        if not tools:
            return None
        out = []
        for t in tools:
            fn = t.get("function") if isinstance(t, dict) else None
            if not fn or not fn.get("name"):
                continue
            out.append({
                "type": "function",
                "function": {
                    "name": fn["name"],
                    "description": fn.get("description", ""),
                    "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
                },
            })
        return out or None

    def chat_tools(self, messages, tools=None, model=None, api_key=None, store=None, timeout=120, thinking_level=None):
        key = self._require_key(api_key, store)
        model = self._clean_model(model)
        formatted = []
        pending_call_ids = []
        pending_images = []
        call_counter = 0

        for msg in messages:
            role = msg.get("role", "user")
            content = str(msg.get("content") or "")
            if role == "system":
                if content:
                    formatted.append({"role": "system", "content": content})
            elif role == "assistant":
                entry = {"role": "assistant", "content": content}
                tcs = []
                pending_call_ids = []
                for call in msg.get("tool_calls") or []:
                    fn = call.get("function") or {}
                    cid = str(call.get("id") or f"call_{call_counter}")
                    call_counter += 1
                    pending_call_ids.append(cid)
                    raw_args = fn.get("arguments")
                    arg_str = raw_args if isinstance(raw_args, str) else json.dumps(raw_args or {}, ensure_ascii=False)
                    tcs.append({"id": cid, "type": "function", "function": {"name": fn.get("name", ""), "arguments": arg_str}})
                if tcs:
                    entry["tool_calls"] = tcs
                formatted.append(entry)
            elif role == "tool":
                cid = str(msg.get("tool_call_id") or (pending_call_ids.pop(0) if pending_call_ids else f"call_{call_counter}"))
                if not cid:
                    cid = f"call_{call_counter}"
                    call_counter += 1
                t_entry = {"role": "tool", "tool_call_id": cid, "content": content}
                if msg.get("name"):
                    t_entry["name"] = msg["name"]
                formatted.append(t_entry)
                img_b64 = msg.get("_gemini_image_b64")
                if img_b64 and self._supports_vision(model):
                    pending_images.append(img_b64)
                if not pending_call_ids and pending_images:
                    img_parts = [{"type": "text", "text": "Attached screenshot from browser_screenshot:"}]
                    for b64 in pending_images:
                        img_parts.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
                    formatted.append({"role": "user", "content": img_parts})
                    pending_images = []
            else:
                formatted.append({"role": "user", "content": content})

        body = {
            "model": model,
            "messages": formatted,
            "temperature": 0.1,
            "max_tokens": 4096,
        }
        body.update(self._thinking_params(thinking_level))
        otools = self._to_openai_tools(tools)
        if otools:
            body["tools"] = otools
            body["tool_choice"] = "auto"

        data = self._request("POST", f"{self.base_path}/chat/completions", body=body, api_key=key, timeout=timeout)
        choices = data.get("choices") or []
        if not choices:
            raise ValueError(f"{self.provider} returned no choices.")
        msg_out = choices[0].get("message") or {}
        text = str(msg_out.get("content") or "").strip()
        tool_calls = []
        for tc in msg_out.get("tool_calls") or []:
            fn = tc.get("function") or {}
            raw_args = fn.get("arguments", "{}")
            if isinstance(raw_args, str):
                try:
                    parsed_args = json.loads(raw_args) if raw_args.strip() else {}
                except json.JSONDecodeError:
                    parsed_args = {}
            elif isinstance(raw_args, dict):
                parsed_args = raw_args
            else:
                parsed_args = {}
            tool_calls.append({
                "id": tc.get("id") or f"call_{len(tool_calls)}",
                "function": {"name": fn.get("name", ""), "arguments": parsed_args},
            })
        out = {"role": "assistant", "content": text}
        if tool_calls:
            out["tool_calls"] = tool_calls
        return out
