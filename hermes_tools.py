"""Hermes-inspired modular agent tools for Lumen.

Every side-effecting tool is gated by Lumen's explicit approval gate in agent.py.
Pure Python stdlib + already-installed packages (no Linux-only dependencies).
"""
from html.parser import HTMLParser
import http.client
import json
import re
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import quote_plus, unquote, urlparse, parse_qs

from core import checked_url
import preferences as prefs


class _TextExtractor(HTMLParser):
    SKIP_TAGS = {"script", "style", "noscript", "svg", "head"}

    def __init__(self):
        super().__init__()
        self._skip = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() in self.SKIP_TAGS:
            self._skip += 1
        elif tag.lower() in ("p", "div", "br", "li", "h1", "h2", "h3", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag.lower() in self.SKIP_TAGS and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            t = data.strip()
            if t:
                self.parts.append(t + " ")


def html_to_text(html, max_chars=8000):
    parser = _TextExtractor()
    parser.feed(html)
    text = "".join(parser.parts)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:max_chars]


class _DDGParser(HTMLParser):
    """Parse DuckDuckGo HTML search results without external scraping packages."""

    def __init__(self):
        super().__init__()
        self.results = []
        self._cur = None
        self._in_title = False
        self._in_snippet = False

    def handle_starttag(self, tag, attrs):
        ad = dict(attrs)
        cls = ad.get("class", "")
        if tag == "a" and ("result__a" in cls or "result-link" in cls):
            href = ad.get("href", "")
            if "uddg=" in href:
                q = parse_qs(urlparse(href).query).get("uddg", [""])[0]
                href = unquote(q) if q else href
            self._cur = {"title": "", "url": href, "snippet": ""}
            self._in_title = True
        elif self._cur and tag in ("a", "div", "td") and ("result__snippet" in cls or "result-snippet" in cls):
            self._in_snippet = True

    def handle_endtag(self, tag):
        if tag == "a" and self._in_title:
            self._in_title = False
        elif tag in ("a", "div", "td") and self._in_snippet:
            self._in_snippet = False
            if self._cur and self._cur["title"].strip():
                self.results.append(self._cur)
            self._cur = None

    def handle_data(self, data):
        if not self._cur:
            return
        if self._in_title:
            self._cur["title"] += data
        elif self._in_snippet:
            self._cur["snippet"] += data


def parse_ddg_html(html, limit=6):
    parser = _DDGParser()
    parser.feed(html)
    cleaned = []
    for item in parser.results:
        title = re.sub(r"\s+", " ", item["title"]).strip()
        snippet = re.sub(r"\s+", " ", item["snippet"]).strip()
        url = item["url"].strip()
        if title and url.startswith("http"):
            cleaned.append({"title": title, "url": url, "snippet": snippet})
        if len(cleaned) >= limit:
            break
    return cleaned


def parse_rss_search(xml_text, limit=5):
    """Parse public RSS search feeds (e.g. Bing Search RSS or Google News RSS) cleanly."""
    import html
    import xml.etree.ElementTree as ET
    root = ET.fromstring(str(xml_text or ""))
    results = []
    for item in root.findall(".//item"):
        title = " ".join((item.findtext("title") or "").split())
        url = (item.findtext("link") or "").strip()
        pub = " ".join((item.findtext("pubDate") or "").split())
        desc_raw = item.findtext("description") or ""
        desc = " ".join(re.sub(r"<[^>]+>", " ", html.unescape(desc_raw)).split())
        src = " ".join((item.findtext("source") or "").split())
        if not title or not url.startswith(("https://", "http://")):
            continue
        meta = " · ".join(p for p in (src, pub) if p)
        snippet = (f"[{meta}] " if meta else "") + desc
        results.append({"title": title, "url": url, "snippet": snippet[:280]})
        if len(results) >= limit:
            break
    return results


def _fetch_rss(host, path, limit=5, timeout=8):
    conn = http.client.HTTPSConnection(host, 443, timeout=timeout)
    try:
        conn.request("GET", path, headers={"User-Agent": "LumenDesktop/0.3 (local-assistant)"})
        resp = conn.getresponse()
        if resp.status != 200:
            return []
        raw = resp.read(600_000).decode("utf-8", errors="replace")
        return parse_rss_search(raw, limit=limit)
    except Exception:
        return []
    finally:
        conn.close()


def web_search(query, limit=6, timeout=15):
    """Fast CAPTCHA-free web search via DuckDuckGo HTML endpoint."""
    query = str(query).strip()
    if not query:
        raise ValueError("Search query cannot be empty.")
    conn = http.client.HTTPSConnection("html.duckduckgo.com", 443, timeout=timeout)
    try:
        path = "/html/?q=" + quote_plus(query)
        conn.request("GET", path, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Lumen/0.3",
            "Accept": "text/html",
        })
        resp = conn.getresponse()
        body = resp.read(1_000_000).decode("utf-8", errors="replace")
        if resp.status != 200:
            # Fallback to CAPTCHA-free public RSS feeds (Google News RSS for live/news queries, Bing Search RSS for general web, then Wikipedia).
            combined = []
            if re.search(r"\b(news|today|latest|recent|stock|earnings|price|headline|update)\b", query, re.I):
                combined.extend(_fetch_rss("news.google.com", f"/rss/search?q={quote_plus(query)}&hl=en-US&gl=US&ceid=US:en", limit=limit, timeout=timeout))
            if len(combined) < limit:
                combined.extend(_fetch_rss("www.bing.com", f"/search?q={quote_plus(query)}&format=rss", limit=max(1, limit - len(combined)), timeout=timeout))
            if combined:
                out = [f"{i}. {r['title']}\n   {r['url']}\n   {r['snippet']}" for i, r in enumerate(combined[:limit], 1)]
                return "\n".join(out)
            wconn = http.client.HTTPSConnection("en.wikipedia.org", 443, timeout=timeout)
            try:
                wconn.request("GET", f"/w/api.php?action=opensearch&search={quote_plus(query)}&limit={limit}&format=json",
                              headers={"User-Agent": "LumenDesktop/0.3 (local-assistant)"})
                wr = wconn.getresponse()
                if wr.status == 200:
                    wdata = json.loads(wr.read(300_000).decode("utf-8", errors="replace"))
                    if len(wdata) >= 4 and wdata[1]:
                        out = [f"{i}. {t}\n   {u}\n   {d}" for i, (t, d, u) in enumerate(zip(wdata[1], wdata[2], wdata[3]), 1)]
                        return "(Wikipedia results)\n" + "\n".join(out)
            except Exception:
                pass
            finally:
                wconn.close()
            raise RuntimeError(f"Search service returned HTTP {resp.status} (bot check). Do NOT retry web_search or fetch search engines; solve from the open page or use search_places for local places.")
    finally:
        conn.close()
    items = parse_ddg_html(body, limit=limit)
    if not items:
        return "No search results parsed. Try a more specific query or use the browser search tool."
    lines = []
    for i, r in enumerate(items, 1):
        lines.append(f"{i}. {r['title']}\n   {r['url']}\n   {r['snippet']}")
    return "\n".join(lines)


def fetch_url(url, options=None, max_chars=8000, timeout=15):
    """Fetch a public HTTPS webpage and return readable plain text."""
    checked_url(url)
    if options is not None:
        prefs.check_url(options, url)
    parsed = urlparse(url)
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    conn = http.client.HTTPSConnection(parsed.hostname, parsed.port or 443, timeout=timeout)
    try:
        conn.request("GET", path, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Lumen/0.3",
            "Accept": "text/html,text/plain,application/json",
        })
        resp = conn.getresponse()
        if resp.status >= 400:
            raise RuntimeError(f"HTTP {resp.status} fetching {url}")
        raw = resp.read(1_500_000)
        ctype = resp.getheader("Content-Type", "")
    finally:
        conn.close()
    text = raw.decode("utf-8", errors="replace")
    if "html" in ctype.lower() or "<html" in text[:400].lower():
        return html_to_text(text, max_chars=max_chars)
    return text.strip()[:max_chars]


def reverse_geocode(lat, lon, timeout=8):
    """Convert coordinates to a human-readable locality via OpenStreetMap Nominatim."""
    conn = http.client.HTTPSConnection("nominatim.openstreetmap.org", 443, timeout=timeout)
    try:
        conn.request(
            "GET",
            f"/reverse?format=jsonv2&lat={lat:.5f}&lon={lon:.5f}&zoom=14",
            headers={"User-Agent": "LumenDesktop/0.3 (local-assistant)"},
        )
        resp = conn.getresponse()
        if resp.status != 200:
            return ""
        data = json.loads(resp.read(200_000).decode("utf-8", errors="replace"))
        return str(data.get("display_name", "")).strip()
    except Exception:
        return ""
    finally:
        conn.close()


def get_location(options=None, use_winrt=True):
    """Return saved location or request Windows geolocation once."""
    if options and options.get("cinema_origin"):
        city, coords = options["cinema_origin"]
        if coords and "," in coords:
            lat, lon = [float(x.strip()) for x in coords.split(",", 1)]
            return f"Saved location: {city} ({lat:.4f}, {lon:.4f})"
    if not use_winrt:
        return "Location unavailable. Ask the user for their city or neighborhood."
    results = []
    try:
        import winrt_location
        winrt_location.locate(results)
        done = threading.Event()
        def wait_fix():
            import time
            deadline = time.monotonic() + 12
            while not results and time.monotonic() < deadline:
                time.sleep(0.1)
            done.set()
        threading.Thread(target=wait_fix, daemon=True).start()
        done.wait(13)
    except Exception:
        return "Windows location unavailable. Ask the user for their city or neighborhood."
    if not results or results[0] is None:
        return "Windows location permission denied or unavailable. Ask the user for their city."
    lat, lon, acc = results[0]
    place = reverse_geocode(lat, lon)
    if place:
        return f"Location: {place} ({lat:.4f}, {lon:.4f}, ±{acc:.0f}m)"
    return f"Coordinates: {lat:.4f}, {lon:.4f} (±{acc:.0f}m)"


def python_exec(code, timeout=10):
    """Execute Python code in an isolated subprocess (-I) with strict timeout."""
    code = str(code or "").strip()
    if not code:
        raise ValueError("Python code cannot be empty.")
    if len(code) > 8000:
        raise ValueError("Python snippet is too large (max 8,000 characters).")
    if re.search(r"\b(?:urllib|requests|httpx|http\.client|socket|aiohttp|playwright|selenium)\b", code):
        raise PermissionError("Network/browser imports are blocked inside python_exec. Use browser tools or fetch_url instead.")
    with tempfile.TemporaryDirectory() as td:
        script = Path(td) / "snippet.py"
        script.write_text(code, encoding="utf-8")
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            [sys.executable, "-I", str(script)],
            cwd=td,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=creationflags,
        )
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    parts = []
    if out:
        parts.append(out[:6000])
    if err:
        parts.append("[stderr]\n" + err[:2000])
    if not parts:
        return f"(exit {proc.returncode}, no output)"
    return "\n".join(parts)


def browser_open(engine, url, gate):
    """Open a real HTTPS site in Lumen's visible Playwright browser, allowing normal redirects."""
    from browser_access import launch_managed
    checked_url(url)
    prefs.check_url(engine.options, url)
    launch_managed(engine, engine.options, gate)
    from playwright.sync_api import Error as BrowserError
    if not engine.page or engine.page.is_closed():
        try:
            if getattr(engine, "persistent_context", None):
                engine.page = engine.persistent_context.new_page()
            else:
                engine.page = engine.browser.new_page(accept_downloads=False, service_workers="block", no_viewport=True)
        except BrowserError:
            engine.persistent_context = None
            engine.browser = None
            engine.page = None
            launch_managed(engine, engine.options, gate)
            if getattr(engine, "persistent_context", None):
                engine.page = engine.persistent_context.new_page()
            else:
                engine.page = engine.browser.new_page(accept_downloads=False, service_workers="block", no_viewport=True)
        engine.page.set_default_timeout(5000)
    page = engine.page
    page.unroute("**/*")
    def allow_https_only(route):
        try:
            rurl = route.request.url
            if not rurl.startswith(("https://", "data:", "blob:", "about:")):
                return route.abort()
            try:
                prefs.check_url(engine.options, rurl)
            except PermissionError:
                return route.abort()
            is_top_nav = route.request.is_navigation_request() and route.request.frame == page.main_frame
            if not is_top_nav and engine.options.get("block_ads", False) and prefs.is_ad_url(rurl):
                return route.abort()
            route.continue_()
        except Exception:
            pass
    page.route("**/*", allow_https_only)
    resp = page.goto(url, wait_until="domcontentloaded", timeout=20000)
    page.wait_for_timeout(500)
    status = resp.status if resp else "unknown"
    return f"Opened (HTTP {status}): {page.title()}\nURL: {page.url}\nUse browser_snapshot to inspect interactive controls."


def browser_press(page, key):
    if not page or page.is_closed():
        raise ValueError("No browser page is open.")
    allowed = {"Enter", "Escape", "Tab", "ArrowDown", "ArrowUp", "Backspace", "Space"}
    key = str(key).strip()
    if key not in allowed:
        raise ValueError(f"Unsupported key '{key}'. Allowed: {', '.join(sorted(allowed))}")
    page.keyboard.press(key)
    page.wait_for_timeout(350)
    return f"Pressed {key} → {page.url}"


def browser_wait(page, ms=1000):
    if not page or page.is_closed():
        raise ValueError("No browser page is open.")
    ms = max(100, min(5000, int(ms)))
    page.wait_for_timeout(ms)
    return f"Waited {ms}ms on {page.url}"


def browser_select(page, idx, value):
    if not page or page.is_closed():
        raise ValueError("No browser page is open.")
    item, loc = _resolve_control(page, idx)
    if not item or item.get("tag") != "select":
        raise ValueError(f"Dropdown [{idx}] not found. Take a fresh browser_snapshot.")
    if not loc:
        raise ValueError(f"Dropdown [{idx}] is no longer visible.")
    loc.select_option(label=str(value))
    return f"Selected '{value}' in [{idx}]"


_LAST_CONTROLS = {}


def _resolve_control(page, idx):
    from dom_agent import snapshot_page, _locate_control
    cached = _LAST_CONTROLS.get(page.url) or []
    item = next((c for c in cached if c["idx"] == int(idx)), None)
    if not item:
        fresh = snapshot_page(page, limit=100)
        _LAST_CONTROLS[page.url] = fresh
        item = next((c for c in fresh if c["idx"] == int(idx)), None)
    if not item:
        return None, None
    return item, _locate_control(page, item)


def browser_screenshot_b64(page):
    """Capture the visible viewport as a base64 PNG for Gemini Vision inspection."""
    import base64
    if not page or page.is_closed():
        raise ValueError("No browser page is open.")
    dims = page.evaluate("() => ({w: window.innerWidth, h: window.innerHeight})")
    raw = page.screenshot(type="png", full_page=False, timeout=8000)
    return base64.b64encode(raw).decode("ascii"), page.url, f"{page.title()} [viewport {dims['w']}x{dims['h']} px]" 


def browser_snapshot(page):
    if not page or page.is_closed():
        return "No browser page is open. Use `browser_open` first."
    from dom_agent import snapshot_page, format_snapshot
    controls = snapshot_page(page, limit=100)
    _LAST_CONTROLS[page.url] = controls
    main_loc = page.locator("main, article, [role='main']").first
    if main_loc.count() > 0:
        digest = main_loc.inner_text(timeout=4000).strip()[:6000]
    else:
        digest = page.locator("body").inner_text(timeout=4000).strip()[:6000]
    return (
        f"URL: {page.url}\n"
        f"Title: {page.title()}\n\n"
        f"Interactive controls:\n{format_snapshot(controls) or '(none)'}\n\n"
        f"Visible text preview:\n{digest}"
    )


def _covering_element_info(loc):
    """Detect if a modal, banner, or sticky header covers a control's center (Nod interceptedClick pattern)."""
    try:
        return loc.evaluate(r"""el => {
            const r = el.getBoundingClientRect();
            if (r.width === 0 || r.height === 0) return null;
            const cx = r.left + r.width / 2;
            const cy = r.top + r.height / 2;
            const top = document.elementFromPoint(cx, cy);
            if (!top || top === el || el.contains(top) || top.contains(el)) return null;
            const tag = top.tagName.toLowerCase();
            const id = top.id ? '#' + top.id : '';
            const cls = (top.className && typeof top.className === 'string')
                ? '.' + top.className.trim().split(/\s+/).slice(0, 2).join('.')
                : '';
            const txt = (top.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 50);
            return `<${tag}${id}${cls}>` + (txt ? ` ("${txt}")` : '');
        }""")
    except Exception:
        return None


def browser_click_xy(page, x, y):
    """Click exact viewport coordinates (for custom map pins, overlays, or canvas buttons)."""
    if not page or page.is_closed():
        raise ValueError("No browser page is open.")
    dims = page.evaluate("() => ({width: window.innerWidth, height: window.innerHeight})")
    x = max(0, min(int(dims["width"]), int(x)))
    y = max(0, min(int(dims["height"]), int(y)))
    page.mouse.click(x, y)
    page.wait_for_timeout(500)
    return f"Clicked viewport ({x}, {y}) → {page.url}"


def _norm_label(text):
    """Normalize whitespace, NFKC math italics/superscripts, and KaTeX asterisk/minus symbols for reliable comparison."""
    import unicodedata
    s = unicodedata.normalize("NFKC", str(text or "")).lower()
    s = s.replace("\u2217", "*").replace("\u2212", "-").replace("\u200b", "")
    # Strip optional snapshot prefixes like "li:" or "button:" if an LLM copies them.
    s = re.sub(r"^(?:click|edit)?\s*(?:li|button|link|a|input|span|div):\s*", "", s.strip())
    return " ".join(s.split())


def _labels_match(want_raw, got_raw):
    w = _norm_label(want_raw)
    g = _norm_label(got_raw)
    if not w or not g:
        return False
    if w in g or g in w:
        return True
    # Ignore spaces inside mathematical expressions (e.g. KaTeX renders "0 ∗ +(1)" vs "0*+(1)").
    wc = re.sub(r"\s+", "", w)
    gc = re.sub(r"\s+", "", g)
    if wc in gc or gc in wc:
        return True
    # Also handle same card tag + core stripped of card tag (in case spaces/punctuation differ around KaTeX math).
    m_w = re.search(r"\[[^\]]+\]", w)
    w_core = re.sub(r"\s+", "", w.replace(m_w.group(0), "")) if m_w else ""
    if m_w and m_w.group(0) in g:
        g_core = re.sub(r"\s+", "", g.replace(m_w.group(0), ""))
        if w_core and (w_core in g_core or g_core in w_core):
            return True
    elif m_w and len(str(got_raw or "")) >= 100:
        # Handle snapshots truncated mid-expression before [Qx] was appended.
        g_core = re.sub(r"\s+", "", g)
        if len(w_core) >= 8 and (w_core in g_core or (len(g_core) >= 12 and g_core[:16] in w_core)):
            return True
    return False


def _match_control_by_label(controls, label):
    """Find the best matching control in controls using math/whitespace-normalized label matching."""
    want = _norm_label(label)
    if not want:
        return None
    for c in controls:
        name = _norm_label(c.get("name") or c.get("placeholder") or c.get("label") or "")
        if name == want:
            return c
    m_tag = re.search(r"\[[^\]]+\]", want)
    tag_hint = m_tag.group(0) if m_tag else ""
    candidates = []
    for c in controls:
        raw_name = c.get("name") or c.get("placeholder") or c.get("label") or ""
        name = _norm_label(raw_name)
        if tag_hint and tag_hint not in name:
            continue
        if _labels_match(want, raw_name):
            candidates.append((0 if want in name else 1, len(name), c))
    if candidates:
        candidates.sort(key=lambda x: (x[0], x[1]))
        return candidates[0][2]
    return None


def browser_click(page, idx, label=None):
    if not page or page.is_closed():
        raise ValueError("No browser page is open.")
    from dom_agent import snapshot_page, _locate_control
    item, loc = _resolve_control(page, idx)
    if label:
        got_name = (item or {}).get("name") or ""
        if not item or not loc or not _labels_match(label, got_name):
            fresh = snapshot_page(page, limit=100)
            _LAST_CONTROLS[page.url] = fresh
            matched = _match_control_by_label(fresh, label)
            if matched:
                item, loc = matched, _locate_control(page, matched)
                idx = matched["idx"]
            elif item and loc:
                raise ValueError(
                    f"Control [{idx}] is '{(item.get('name') or '')[:80]}', which does not match label '{str(label)[:80]}'. "
                    "Take a fresh browser_snapshot and retry with the updated index and exact label."
                )
    if not item:
        raise ValueError(f"Control [{idx}] not found. Take a fresh browser_snapshot.")
    if not loc:
        raise ValueError(f"Control [{idx}] is no longer visible.")
    prev_url = page.url
    fallback_href = ""
    try:
        if item.get("tag") == "a":
            href = loc.get_attribute("href", timeout=1000) or ""
            if href and not href.startswith(("javascript:", "mailto:", "tel:", "#")):
                from urllib.parse import urljoin, urlsplit
                resolved = urljoin(prev_url, href)
                if resolved.startswith("https://") and urlsplit(resolved).netloc == urlsplit(prev_url).netloc:
                    fallback_href = resolved
    except Exception:
        fallback_href = ""
    blocker = None
    try:
        loc.click(timeout=4000)
    except Exception:
        blocker = _covering_element_info(loc)
        if blocker:
            # Generic recovery: fixed headers/bottom ad drawers rarely cover the vertical center.
            try:
                loc.evaluate("el => el.scrollIntoView({block: 'center', inline: 'nearest'})")
                page.wait_for_timeout(150)
                loc.click(timeout=3500)
                blocker = None
            except Exception:
                blocker = _covering_element_info(loc) or blocker
                raise RuntimeError(
                    f"Control [{idx}] is covered by {blocker} at its click point. "
                    "Dismiss or interact with that covering element (or press Escape / scroll), then retry."
                )
        else:
            raise
    page.wait_for_timeout(250)
    if page.url != prev_url:
        try:
            page.wait_for_load_state("domcontentloaded", timeout=3000)
        except Exception:
            pass
    extra = ""
    if page.url.startswith("chrome-error://") and fallback_href:
        try:
            page.goto(fallback_href, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(600)
            extra = " (recovered via link href)"
        except Exception as exc:
            extra = f" (link recovery failed: {str(exc)[:100]}; try browser_open('{fallback_href}'))"
    elif "#google_vignette" in page.url and fallback_href:
        extra = f" (interstitial ad intercepted link — call browser_open('{fallback_href}') to open the destination page directly)"
    note = f" (note: {blocker} overlapped it)" if blocker else ""
    return f"Clicked [{idx}] {item.get('name') or item.get('tag')}{note}{extra} → now at {page.url}"


def browser_type(page, idx, text):
    if not page or page.is_closed():
        raise ValueError("No browser page is open.")
    item, loc = _resolve_control(page, idx)
    if not item or not item.get("editable"):
        raise ValueError(f"Editable control [{idx}] not found. Take a fresh browser_snapshot.")
    if not loc:
        raise ValueError(f"Control [{idx}] is no longer visible.")
    value = str(text)
    role = (item.get("role") or "").lower()
    if len(value) <= 80 and role in ("combobox", "searchbox", "textbox", "input"):
        # Real keystrokes trigger React/Google Places autocomplete dropdowns (where fill() stays silent).
        loc.click(timeout=5000)
        loc.fill("", timeout=5000)
        page.keyboard.type(value, delay=35)
        page.wait_for_timeout(1200)
    else:
        loc.fill(value, timeout=5000)
        page.wait_for_timeout(450)
    return f"Filled [{idx}] {item.get('name') or item.get('placeholder')} → {page.url}"


def browser_scroll(page, direction="down"):
    if not page or page.is_closed():
        raise ValueError("No browser page is open.")
    before = page.evaluate("window.scrollY")
    delta = -700 if str(direction).lower() == "up" else 700
    page.evaluate(f"window.scrollBy(0, {delta})")
    page.wait_for_timeout(300)
    after = page.evaluate("window.scrollY")
    moved = "moved" if after != before else "at page edge"
    return f"Scrolled {direction} ({before:.0f} -> {after:.0f}px, {moved}) on {page.url}"


def browser_find_and_focus(page, query):
    """Scroll directly to matching text on the page (case-insensitive) and return centered controls."""
    if not page or page.is_closed():
        raise ValueError("No browser page is open.")
    hit = page.get_by_text(str(query), exact=False).first
    hit.scroll_into_view_if_needed(timeout=4000)
    page.wait_for_timeout(350)
    return f"Scrolled '{query}' into view on {page.url}"


def recent_thread_context(store, thread_id, limit=6):
    """Return recent Q&A pairs for the active chat thread (Hermes-style continuity)."""
    turns = []
    for _, item in store.items("history"):
        if item.get("thread") != thread_id:
            continue
        task = str(item.get("task", "")).strip()
        logs = item.get("log") or []
        reply = ""
        for entry in reversed(logs):
            s = str(entry)
            if s.startswith("Model output ·"):
                reply = s.split("\n", 1)[-1].strip()
                break
        if task and reply:
            turns.append((task[:400], reply[:800]))
        if len(turns) >= limit:
            break
    turns.reverse()
    return turns


def _haversine_km(lat1, lon1, lat2, lon2):
    from math import radians, sin, cos, asin, sqrt
    a = sin(radians(lat2 - lat1) / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(radians(lon2 - lon1) / 2) ** 2
    return 12742 * asin(sqrt(min(1.0, a)))


def search_places(query, lat=None, lon=None, limit=5, timeout=10):
    """Search real nearby places using OpenStreetMap Nominatim (free, zero CAPTCHA)."""
    query = str(query).strip()
    if not query:
        raise ValueError("Place query cannot be empty.")
    params = f"/search?format=jsonv2&limit={max(1, min(15, int(limit) * 2))}&q={quote_plus(query)}"
    if lat is not None and lon is not None:
        d = 0.25  # ~28 km local viewbox
        params += f"&viewbox={lon-d:.4f},{lat+d:.4f},{lon+d:.4f},{lat-d:.4f}&bounded=0"
    conn = http.client.HTTPSConnection("nominatim.openstreetmap.org", 443, timeout=timeout)
    try:
        conn.request("GET", params, headers={"User-Agent": "LumenDesktop/0.3 (local-assistant)"})
        resp = conn.getresponse()
        if resp.status != 200:
            raise RuntimeError(f"Places lookup returned HTTP {resp.status}.")
        rows = json.loads(resp.read(500_000).decode("utf-8", errors="replace"))
    finally:
        conn.close()
    if not rows:
        return f"No places found for '{query}'. Try adding a city or neighborhood name."
    ranked = []
    for r in rows:
        try:
            rlat, rlon = float(r["lat"]), float(r["lon"])
        except (KeyError, ValueError):
            continue
        km = _haversine_km(float(lat), float(lon), rlat, rlon) if (lat is not None and lon is not None) else None
        ranked.append((km, r.get("name") or query, r.get("display_name", ""), rlat, rlon))
    if lat is not None and lon is not None:
        ranked.sort(key=lambda x: x[0] if x[0] is not None else float("inf"))
    lines = []
    for i, (km, name, addr, rlat, rlon) in enumerate(ranked[:limit], 1):
        dist = f" ({km:.1f} km)" if km is not None else ""
        gmap = f"https://www.google.com/maps/search/?api=1&query={rlat:.5f},{rlon:.5f}"
        lines.append(f"{i}. {name}{dist}\n   {addr}\n   {gmap}")
    return "\n".join(lines)
