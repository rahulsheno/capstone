"""Lumen's local store, closed command language and inference boundary."""
from datetime import datetime
import json
import re
import sqlite3
import http.client
from urllib.parse import urlsplit
import win32crypt

LOCAL = "qwen3.5:2b"
CLOUD = "gemini-3.5-flash-lite"
ACTIONS = ("open", "search", "link", "find", "read", "summarize", "ask", "personal",
           "note", "folder", "calculator", "remember", "recall", "focus", "minimize",
           "ui_inspect", "ui_click", "ui_type", "mcp_call")
FOLDERS = ("downloads", "documents", "desktop", "pictures")
LIMIT = 8


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY, kind TEXT, data BLOB)")

    def save(self, kind, item):
        blob = win32crypt.CryptProtectData(json.dumps(item).encode(), "Lumen", None, None, None, 1)
        with self.db:
            return self.db.execute("INSERT INTO items(kind,data) VALUES (?,?)", (kind, blob)).lastrowid

    def update(self, kind, key, item):
        blob = win32crypt.CryptProtectData(json.dumps(item).encode(), "Lumen", None, None, None, 1)
        with self.db:
            self.db.execute("UPDATE items SET data=? WHERE id=? AND kind=?", (blob,key,kind))

    def items(self, kind):
        for key, blob in self.db.execute("SELECT id,data FROM items WHERE kind=? ORDER BY id DESC", (kind,)):
            yield key, json.loads(win32crypt.CryptUnprotectData(blob, None, None, None, 1)[1])

    def remove(self, key):
        with self.db:
            self.db.execute("DELETE FROM items WHERE id=?", (key,))


def checked_url(value):
    if not re.fullmatch(r"https://[!-~]+", value) or "\\" in value:
        raise ValueError("Use a full HTTPS address without spaces.")
    url = urlsplit(value)
    if not url.hostname or url.username is not None or url.port not in (None, 443):
        raise ValueError("Use a standard HTTPS address without credentials.")
    if not re.fullmatch(r"[a-zA-Z0-9.-]+", url.netloc.removesuffix(":443")):
        raise ValueError("Unsupported website address.")
    return value


def validate(plan):
    if not isinstance(plan, list) or not 1 <= len(plan) <= LIMIT:
        raise ValueError("Use 1–8 steps per task.")
    for pair in plan:
        if not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(v, str) for v in pair):
            raise ValueError("Malformed step.")
        op, arg = pair
        if op not in ACTIONS or len(arg) > 6000 or re.search(r"[\x00-\x08\x0b-\x1f\u202a-\u202e\u2066-\u2069]", arg):
            raise ValueError("Unsupported action or unsafe text.")
        if op == "open":
            checked_url(arg)
        if op == "folder" and arg not in FOLDERS:
            raise ValueError("Choose Downloads, Documents, Desktop or Pictures.")
        if op in ("read", "summarize", "calculator", "recall"):
            if arg:
                raise ValueError(f"{op} takes no argument.")
        elif not arg.strip():
            raise ValueError(f"{op} needs an argument.")
    return plan


def parse(task):
    # Keep the dependency between the web result and the note explicit.
    brief=re.fullmatch(r"(?:please\s+)?(?:open|visit|summari[sz]e)\s+(https://\S+?)\s+(.*)",task.strip(),re.I)
    if brief and "\n" not in task and re.search(r"\bsummari[sz]e\b",task,re.I) and re.fullmatch(
            r"(?:and |then |, |summari[sz]e |it |the page |save |write |put |in |to |the |summary |a |as |note |open )+notepad[.!]?",brief[2],re.I):
        return validate([["open",brief[1].rstrip(",")],["summarize",""],["note","$result"]])
    plan = []
    for line in task.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        op, _, arg = line.partition(" ")
        op, arg = op.lower(), arg.strip()
        if op == "open" and arg.lower() in FOLDERS + ("calculator",):
            op, arg = ("folder", arg.lower()) if arg.lower() in FOLDERS else ("calculator", "")
        if op == "open" and " " in arg and ("://" not in arg or arg.lower().startswith(("https://", "http://"))):
            return None
        if op not in ACTIONS:
            return None
        if op == "folder":
            arg = arg.lower()
        plan.append([op, arg])
    return validate(plan)


def clock_context():
    now = datetime.now().astimezone()
    return f"Current local date and time: {now.strftime('%A, %d %B %Y, %I:%M %p %Z')} ({now.isoformat(timespec='minutes')})."


def _check_model_name(model):
    if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9._:/-]{1,120}", model.strip()):
        raise ValueError("Invalid model name.")
    return model.strip()


def list_models(timeout=3):
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=timeout)
    try:
        conn.request("GET", "/api/tags")
        response = conn.getresponse()
        if response.status != 200:
            return []
        data = json.loads(response.read(512000))
        return [m["name"] for m in data.get("models", []) if isinstance(m, dict) and m.get("name")]
    except Exception:
        return []
    finally:
        conn.close()


def infer(model, prompt, structured=False):
    model = _check_model_name(model)
    body = {"model": model, "prompt": prompt, "stream": False, "think": False,
            "options": {"temperature": 0.1, "num_predict": 1100}}
    if structured:
        body["format"] = "json"
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=120)
    try:
        conn.request("POST", "/api/generate", json.dumps(body), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Ollama returned {response.status}. Check model availability and sign-in.")
        result = json.loads(response.read(256000))["response"].strip()
        if not result:
            raise ValueError("Model returned an empty response.")
        return result
    finally:
        conn.close()


def infer_stream(model, prompt, on_chunk=None, stop_event=None):
    """Stream tokens from local Ollama /api/generate with cooperative cancellation."""
    model = _check_model_name(model)
    body = {"model": model, "prompt": prompt, "stream": True, "think": False,
            "options": {"temperature": 0.1, "num_predict": 1100}}
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=120)
    parts = []
    try:
        conn.request("POST", "/api/generate", json.dumps(body), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Ollama returned {response.status}. Check model availability and sign-in.")
        while True:
            if stop_event is not None and stop_event.is_set():
                break
            line = response.readline(65536)
            if not line:
                break
            data = json.loads(line.decode("utf-8", errors="replace"))
            chunk = data.get("response", "")
            if chunk:
                parts.append(chunk)
                if on_chunk:
                    on_chunk(chunk)
            if data.get("done"):
                break
        result = "".join(parts).strip()
        if not result:
            raise ValueError("Model returned an empty response.")
        return result
    finally:
        conn.close()


def chat_tools(model, messages, tools=None):
    """Call Ollama /api/chat with optional native tool-calling definitions."""
    model = _check_model_name(model)
    body = {"model": model, "messages": messages, "stream": False,
            "options": {"temperature": 0.1, "num_predict": 1100}}
    if tools:
        body["tools"] = tools
    conn = http.client.HTTPConnection("127.0.0.1", 11434, timeout=120)
    try:
        conn.request("POST", "/api/chat", json.dumps(body), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"Ollama returned {response.status}. Check model availability and tool support.")
        data = json.loads(response.read(512000))
        msg = data.get("message")
        if not isinstance(msg, dict):
            raise ValueError("Model returned an invalid chat response.")
        return msg
    finally:
        conn.close()


def propose(task, model=LOCAL, infer_fn=None):
    prompt = clock_context() + """\nConvert the user's task into JSON {"steps":[["action","argument"]]}.
Only allowed actions: open (literal https URL), search (query), link (exact visible link text), find (page text),
read (browser text), summarize (browser), ask (answer locally), note (text or $result for
previous output, opens Notepad), folder (downloads, documents, desktop or pictures),
calculator, focus or minimize (exact window title), remember (exact text), recall. Use empty string for no argument.
Never invent addresses or actions. Unsupported tasks return empty steps. User task:\n"""
    call = infer_fn or infer
    answer=json.loads(call(model, prompt + task, True))
    if not isinstance(answer,dict) or not isinstance(answer.get("steps"),list):
        raise ValueError("No valid plan. Try a more specific request.")
    steps=answer["steps"]
    for step in steps:
        if isinstance(step, list) and len(step) == 1:
            step.append("")
    return validate(steps)


def check_dependencies(plan,has_page=False):
    for i,(op,arg) in enumerate(plan):
        if op in ("read","summarize","find","link") and not has_page:
            raise ValueError("Open a website before using its content.")
        if op=="note" and arg=="$result" and not i:
            raise ValueError("The note needs a preceding result.")
        if op in ("open","search"):
            has_page=True
    return plan


def abstract_prompt(plan):
    validate(plan)
    names = [op for op, _ in plan]
    return ('Order these steps for a Windows workflow. Read or summarize after opening a page. '
            'Put notes after information gathering. Return JSON {"order":[0,1,...]} using every '
            'zero-based index exactly once. Steps ' + json.dumps(names))


def reorder(plan, response):
    order = json.loads(response)["order"]
    if not isinstance(order, list) or any(type(i) is not int for i in order) or sorted(order) != list(range(len(plan))):
        raise ValueError("Invalid cloud sequence.")
    return validate([plan[i] for i in order])
