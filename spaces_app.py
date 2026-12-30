"""Sandboxed interactive mini-apps for Lumen Spaces."""
import os
import re
import webbrowser
from pathlib import Path
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QDialog, QVBoxLayout
from core import LOCAL, infer

CSP = (
    "<meta http-equiv=\"Content-Security-Policy\" "
    "content=\"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:;\">"
)


def _ensure_csp(html):
    html = re.sub(r"^```(?:html)?\s*|\s*```$", "", html.strip(), flags=re.I)
    if "<html" not in html.lower():
        html = f"<!doctype html><html><head><meta charset='utf-8'>{CSP}</head><body>{html}</body></html>"
    elif "content-security-policy" not in html.lower():
        if re.search(r"<head[^>]*>", html, re.I):
            html = re.sub(r"(<head[^>]*>)", r"\1" + CSP, html, count=1, flags=re.I)
        else:
            html = CSP + html
    # Strip external resource URLs to keep Spaces strictly offline/sandboxed.
    html = re.sub(r'\s(?:src|href)=["\']https?://[^"\']*["\']', "", html, flags=re.I)
    return html


def starter_app(title, prompt=""):
    safe_title = (title or "Space App").replace("<", "&lt;").replace(">", "&gt;")
    safe_prompt = (prompt or "Local interactive checklist and notes.").replace("<", "&lt;").replace(">", "&gt;")
    return _ensure_csp(f"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>{safe_title}</title>
<style>
  body {{ font-family: "Segoe UI", sans-serif; background:#191919; color:#f4f4f6; margin:0; padding:28px; }}
  .wrap {{ max-width:680px; margin:0 auto; background:#252629; border:1px solid #3a3b3f; border-radius:16px; padding:22px; }}
  h1 {{ margin:0 0 6px; font-size:24px; }}
  p {{ color:#a7abb2; margin:0 0 18px; font-size:13px; }}
  .row {{ display:flex; gap:8px; margin-bottom:14px; }}
  input, textarea {{ flex:1; background:#323338; color:#fff; border:1px solid #4c4d52; border-radius:10px; padding:9px 12px; }}
  button {{ background:#1892ff; color:#fff; border:0; border-radius:10px; padding:9px 15px; cursor:pointer; font-weight:600; }}
  ul {{ list-style:none; padding:0; margin:0; }}
  li {{ display:flex; align-items:center; justify-content:space-between; background:#2e3035; padding:9px 12px; border-radius:10px; margin-bottom:7px; }}
  li.done span {{ text-decoration:line-through; color:#8d9199; }}
  .del {{ background:#5e2d31; color:#ffd0d3; padding:5px 9px; font-size:12px; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>{safe_title}</h1>
  <p>{safe_prompt} — data stays in this browser's local storage.</p>
  <div class="row">
    <input id="item" placeholder="Add an item..." />
    <button onclick="add()">Add</button>
  </div>
  <ul id="list"></ul>
</div>
<script>
  const key = "lumen_space_" + {title!r};
  let items = JSON.parse(localStorage.getItem(key) || "[]");
  function save() {{ localStorage.setItem(key, JSON.stringify(items)); render(); }}
  function add() {{
    const el = document.getElementById("item");
    if (!el.value.trim()) return;
    items.push({{ text: el.value.trim(), done: false }});
    el.value = "";
    save();
  }}
  function toggle(i) {{ items[i].done = !items[i].done; save(); }}
  function remove(i) {{ items.splice(i, 1); save(); }}
  function render() {{
    const ul = document.getElementById("list");
    ul.innerHTML = items.map((x, i) =>
      `<li class="${{x.done ? 'done' : ''}}"><span onclick="toggle(${{i}})" style="cursor:pointer;flex:1">${{x.text.replace(/</g,'&lt;')}}</span><button class="del" onclick="remove(${{i}})">Delete</button></li>`
    ).join("");
  }}
  document.getElementById("item").addEventListener("keydown", e => {{ if (e.key === "Enter") add(); }});
  render();
</script>
</body>
</html>""")


def generate_space_html(title, description, options):
    """Generate a single-file offline HTML/CSS/JS mini-app via Ollama, with starter fallback."""
    if not options.get("local_ai", True):
        return starter_app(title, description), False
    model = options.get("local_model", LOCAL) or LOCAL
    prompt = (
        "Build a clean, dark-themed single-file HTML/CSS/JS interactive mini-app.\n"
        f"Title: {title}\n"
        f"Purpose: {description}\n"
        "Requirements: No external URLs, CDN links, fonts, or network calls. "
        "Persist user entries with localStorage. Return ONLY valid HTML."
    )
    try:
        raw = infer(model, prompt, False)
        if "<html" in raw.lower() or "<body" in raw.lower() or "<div" in raw.lower():
            return _ensure_csp(raw), True
    except Exception:
        pass
    return starter_app(title, description), False


def save_space_app(store, space_key, title, html):
    existing = next((k for k, v in store.items("space_app") if v.get("space_key") == space_key), None)
    payload = {"space_key": space_key, "title": title, "html": html}
    if existing is not None:
        store.update("space_app", existing, payload)
        return existing
    return store.save("space_app", payload)


def get_space_app(store, space_key):
    return next((v for _, v in store.items("space_app") if v.get("space_key") == space_key), None)


def export_space_html(directory, space_key, html):
    target = Path(directory) / "spaces" / f"space-{space_key}.html"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")
    return target


def open_space_app(parent, directory, space_key, title, html):
    """Open using QtWebEngineView when installed, otherwise launch the sandboxed HTML file."""
    target = export_space_html(directory, space_key, html)
    try:
        from PySide6.QtWebEngineWidgets import QWebEngineView
        dlg = QDialog(parent)
        dlg.setWindowTitle(f"Space · {title}")
        dlg.resize(900, 650)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(0, 0, 0, 0)
        view = QWebEngineView(dlg)
        view.setUrl(QUrl.fromLocalFile(str(target)))
        lay.addWidget(view)
        dlg.exec()
        return str(target)
    except Exception:
        try:
            os.startfile(str(target))
        except OSError:
            webbrowser.open(target.as_uri())
        return str(target)
