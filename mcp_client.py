"""Lightweight stdlib stdio MCP (Model Context Protocol) client for Lumen."""
import json
import os
import shlex
import subprocess
import threading

PROTOCOL = "2024-11-05"


def list_servers(store):
    return [(k, v) for k, v in store.items("mcp_server") if isinstance(v, dict) and v.get("name")]


def save_server(store, name, command, args=None, env=None, key=None):
    name = name.strip()
    command = command.strip()
    if not name or not command:
        raise ValueError("Enter a server name and command.")
    if args is None:
        args = []
    elif isinstance(args, str):
        args = shlex.split(args, posix=False)
    record = {
        "name": name,
        "command": command,
        "args": [str(a) for a in args],
        "env": dict(env or {}),
        "enabled": True,
    }
    if key is not None:
        store.update("mcp_server", key, record)
        return key
    return store.save("mcp_server", record)


def find_server(store, name):
    target = name.strip().casefold()
    for key, cfg in list_servers(store):
        if cfg.get("name", "").casefold() == target and cfg.get("enabled", True):
            return key, cfg
    return None, None


class MCPClient:
    """Minimal JSON-RPC 2.0 stdio transport compatible with standard MCP servers."""

    def __init__(self, config, timeout=15):
        self.config = config
        self.timeout = timeout
        self.proc = None
        self._id = 0
        self._lock = threading.Lock()

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_):
        self.close()

    def start(self):
        cmd = [self.config["command"], *self.config.get("args", [])]
        env = dict(os.environ)
        for k, v in (self.config.get("env") or {}).items():
            env[str(k)] = str(v)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
            env=env,
            creationflags=creationflags,
        )
        self.request("initialize", {
            "protocolVersion": PROTOCOL,
            "capabilities": {},
            "clientInfo": {"name": "Lumen", "version": "0.3"},
        })
        self.notify("notifications/initialized", {})

    def _send(self, payload):
        if not self.proc or not self.proc.stdin:
            raise RuntimeError("MCP server is not running.")
        self.proc.stdin.write(json.dumps(payload) + "\n")
        self.proc.stdin.flush()

    def notify(self, method, params=None):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self._send(msg)

    def _read_line(self):
        result = []
        def reader():
            try:
                result.append(self.proc.stdout.readline())
            except Exception:
                result.append("")
        t = threading.Thread(target=reader, daemon=True)
        t.start()
        t.join(self.timeout)
        if t.is_alive():
            raise TimeoutError("MCP server timed out.")
        return result[0] if result else ""

    def request(self, method, params=None):
        with self._lock:
            self._id += 1
            req_id = self._id
            msg = {"jsonrpc": "2.0", "id": req_id, "method": method}
            if params is not None:
                msg["params"] = params
            self._send(msg)
            while True:
                raw = self._read_line()
                if not raw:
                    raise RuntimeError("MCP server closed the connection.")
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if data.get("id") != req_id:
                    continue
                if "error" in data:
                    err = data["error"]
                    raise RuntimeError(err.get("message") if isinstance(err, dict) else str(err))
                return data.get("result", {})

    def list_tools(self):
        res = self.request("tools/list", {})
        return res.get("tools", []) if isinstance(res, dict) else []

    def call_tool(self, name, arguments=None):
        res = self.request("tools/call", {"name": name, "arguments": arguments or {}})
        if isinstance(res, dict) and isinstance(res.get("content"), list):
            parts = []
            for block in res["content"]:
                if isinstance(block, dict):
                    parts.append(str(block.get("text") or block.get("data") or block))
                else:
                    parts.append(str(block))
            text = "\n".join(parts).strip()
            if res.get("isError"):
                raise RuntimeError(text or "MCP tool returned an error.")
            return text or "OK"
        return json.dumps(res, ensure_ascii=False)

    def close(self):
        if self.proc:
            try:
                if self.proc.poll() is None:
                    self.proc.terminate()
                    self.proc.wait(timeout=2)
            except Exception:
                try:
                    self.proc.kill()
                except Exception:
                    pass
            for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
                if stream:
                    try:
                        stream.close()
                    except Exception:
                        pass
            self.proc = None


def probe_tools(config, timeout=12):
    with MCPClient(config, timeout=timeout) as client:
        return client.list_tools()


def call_server_tool(store, server_name, tool_name, arguments=None, timeout=20):
    _, cfg = find_server(store, server_name)
    if not cfg:
        raise ValueError(f"MCP server not found or disabled: {server_name}")
    with MCPClient(cfg, timeout=timeout) as client:
        return client.call_tool(tool_name, arguments or {})
