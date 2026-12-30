"""Browser choices and recovery. Never transfer cookies or credentials across profiles."""
from urllib.parse import urlsplit
import os
import re
from playwright.sync_api import Error as BrowserError
from core import checked_url
from preferences import enforce,check_url

NORMAL="My browser"
MANAGED="Open browser"

class ManualHandoff(Exception):
    """A human has taken responsibility. No dependent automation may continue."""

class AccessIssue(RuntimeError):
    def __init__(self,reason,can_resume=False,can_open=True):
        super().__init__(reason)
        self.can_resume=can_resume
        self.can_open=can_open


def starting_url(url,options):
    enforce(options,"open")
    check_url(options,checked_url(url))
    return url


def can_handoff(options):
    # Windows chooses the associated browser. Do not override application restrictions.
    return not options["blocked_apps"] and options["browser"] and "open" not in options["muted"]


def open_regular(url,options,gate):
    starting_url(url,options)
    if not can_handoff(options):
        raise PermissionError("Default browser unavailable with application restrictions.")
    gate.check()
    try:
        os.startfile(url)
    except OSError:
        raise ValueError("Windows could not launch your default browser. Check Default apps in Windows Settings.") from None
    raise ManualHandoff("Requested the page in your default browser. Lumen cannot see or control that tab. Finish there yourself.")


def classify(status,title,body):
    title=title.strip()
    body=body.strip()[:1200]
    if status==429:
        return AccessIssue("This site is limiting requests (HTTP 429). Wait before trying again.",can_open=False)
    if re.search(r"this browser or app may not be secure|couldn[’']t sign you in",title+"\n"+body,re.I):
        return AccessIssue("The provider rejected this sign-in. Use a supported browser.")
    if re.search(r"^(?:just a moment|security check|verify (?:that )?you are human|checking your browser|one more step)",title,re.I) or re.search(
            r"our systems have detected unusual traffic|verify (?:that )?you are (?:a )?human|complete the security check|checking your browser before accessing",body,re.I):
        return AccessIssue("The site needs human verification. Complete the check yourself in the open tab.",True)
    if status==401:
        return AccessIssue("This page needs sign-in (HTTP 401). Sign in directly on the site.")
    if status==403 or re.match(r"^(?:403\b|access denied\b|forbidden\b|request blocked\b)",title,re.I) or re.match(
            r"^(?:access denied|403 forbidden|request blocked|sorry, you have been blocked)(?:[.!\n]|$)",body,re.I):
        return AccessIssue("The site refused access"+(" (HTTP 403)." if status==403 else "."))
    if status>=400:
        return AccessIssue(f"The website returned HTTP {status}. Check the address or try later.",can_open=status!=404)
    return None


def inspect_page(page,status=200):
    return classify(status,page.title(),page.locator("body").inner_text(timeout=4500))


def resolve_access(page,status,url,options,gate,review):
    """Recheck a human-completed challenge in place. Never replay a form or reload a denial."""
    while True:
        gate.check()
        check_url(options,checked_url(page.url))
        problem=inspect_page(page,status)
        if not problem:
            return
        choices=["Check again"] if problem.can_resume else []
        if problem.can_open and can_handoff(options):
            choices.append(NORMAL)
        if not choices:
            raise problem
        text=str(problem)
        if problem.can_resume:
            text+="\nCheck again reads the page without reloading it."
        if NORMAL in choices:
            text+="\nMy browser opens the original address for manual use in your default profile.\n"+url
        answer=review(text,choices+["Stop"])
        if answer==NORMAL:
            open_regular(url,options,gate)
        if answer!="Check again":
            raise problem
        status=200


def persistent_profile_dir(engine):
    return engine.home / "browser_profile"


def clear_persistent_profile(directory):
    import shutil
    target = directory / "browser_profile"
    if target.exists():
        shutil.rmtree(target, ignore_errors=False)


def launch_managed(engine,options,gate):
    from playwright.sync_api import sync_playwright
    if engine.browser and engine.browser.is_connected():
        return
    ctx = getattr(engine, "persistent_context", None)
    if ctx is not None:
        try:
            alive = bool(ctx.pages) and any(not p.is_closed() for p in ctx.pages)
            if alive:
                return
        except BrowserError:
            pass
        engine.persistent_context = None
        engine.browser = None
        engine.page = None
    gate.check()
    engine.driver=engine.driver or sync_playwright().start()
    params=dict(headless=False,args=["--window-size=1100,820"])
    want_chrome = options.get("managed_browser") == "Google Chrome"
    if want_chrome:
        params["channel"] = "chrome"
    if options.get("persistent_profile") and hasattr(engine, "home"):
        profile = persistent_profile_dir(engine)
        profile.mkdir(parents=True, exist_ok=True)
        for attempt_params in ([params, {k: v for k, v in params.items() if k != "channel"}] if want_chrome else [params]):
            try:
                ctx = engine.driver.chromium.launch_persistent_context(
                    str(profile), accept_downloads=False, service_workers="allow",
                    no_viewport=True, **attempt_params,
                )
                engine.persistent_context = ctx
                engine.browser = ctx.browser
                engine.guided_contexts = {}
                def _on_close(_=None):
                    if getattr(engine, "persistent_context", None) is ctx:
                        engine.persistent_context = None
                        engine.browser = None
                        engine.page = None
                try:
                    ctx.on("close", _on_close)
                except Exception:
                    pass
                return
            except BrowserError:
                continue
        raise AccessIssue("Could not open persistent browser profile. Close any conflicting Lumen browser window or wipe the profile in Settings → Browser.")
    try:
        engine.browser=engine.driver.chromium.launch(**params)
    except BrowserError:
        raise AccessIssue("Could not launch the selected browser. Choose Chromium in Settings → Browser.") from None
    engine.guided_contexts={}


def same_endpoint(first,final):
    """Accept a canonical trailing slash, never a different host, path or query."""
    a,b=urlsplit(checked_url(first)),urlsplit(checked_url(final))
    def key(x):
        path=x.path or "/"
        return (x.hostname,x.port or 443,path.removesuffix("/"),x.query)
    return key(a)==key(b)
