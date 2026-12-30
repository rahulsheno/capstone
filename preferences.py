"""Local settings shared by the GUI and the worker. None can grant unattended actions."""
import json
from pathlib import Path
from urllib.parse import urlsplit
from core import ACTIONS

DEFAULTS = dict(pin_chat=True, mode="Dark", accent="#1892ff", language="Automatic", awake="Off",
                managed_browser="Google Chrome", reuse_guided=False, regular_first=False, persistent_profile=True, block_ads=True,
                floating=False, notifications=False, quick="Off", cloud=False,
                local_model="qwen3.5:2b", cloud_provider="Gemini API", cloud_model="gemini-3.5-flash-lite", embed_model="nomic-embed-text",
                streaming=True, thinking_level="Default", agent_mode=False, mcp_enabled=True,
                browser=True, gmail=True, bookings=True, computer=True, files=True, local_ai=True, history=True,
                muted=[], blocked_apps=[], blocked_folders=[], blocked_sites=[],
                mic="System default", cues=True, voice_send=False, dictation=False,
                voice_engine="Auto", whisper_model="base",
                voice_shortcut="Ctrl+Shift+D", push="Off", whatsapp=False)
WEB = {"open","search","read","summarize","link","find"}
APPS = {"folder":"explorer.exe","note":"notepad.exe","calculator":"calc.exe"}
DESKTOP = set(APPS) | {"focus","minimize","ui_inspect","ui_click","ui_type"}
DATA = ("history","goal","routine","space","space_app","schedule","memory","feedback")


CLOUD_PROVIDERS = ("Gemini API", "NVIDIA NIM", "TokenRouter", "OpenRouter", "AMD Token Lab", "Freepi")


def cloud_client_for(provider):
    """Return (canonical_provider_name, client_module) for a configured cloud provider."""
    if provider == "NVIDIA NIM":
        import nvidia_client
        return "NVIDIA NIM", nvidia_client
    if provider == "TokenRouter":
        import tokenrouter_client
        return "TokenRouter", tokenrouter_client
    if provider == "OpenRouter":
        import openrouter_client
        return "OpenRouter", openrouter_client
    if provider == "AMD Token Lab":
        import amd_client
        return "AMD Token Lab", amd_client
    if provider == "Freepi":
        import freepi_client
        return "Freepi", freepi_client
    import gemini_client
    return "Gemini API", gemini_client


def load(store):
    saved=next(store.items("settings"),(None,{}))[1]
    return {**DEFAULTS,**saved}


def persist(store,prefs):
    record=next(store.items("settings"),None)
    if record:
        store.update("settings",record[0],prefs)
    else:
        store.save("settings",prefs)


def allowed_path(prefs,path):
    path=Path(path).resolve()
    return prefs["files"] and not any(path.is_relative_to(Path(root).resolve())
                                       for root in prefs["blocked_folders"])


AD_HOSTS = frozenset({
    "googlesyndication.com", "doubleclick.net", "googleadservices.com",
    "adservice.google.com", "googletagservices.com", "fundingchoicesmessages.google.com",
    "adnxs.com", "amazon-adsystem.com", "taboola.com", "outbrain.com",
    "criteo.com", "criteo.net", "pubmatic.com", "rubiconproject.com",
    "openx.net", "casalemedia.com", "media.net", "adsafeprotected.com",
    "moatads.com", "popads.net", "propellerads.com", "adsterra.com",
    "quantserve.com", "scorecardresearch.com", "mgid.com", "revcontent.com",
    "adpub.com", "adtrafficquality.google",
})
UBLOCK_LITE_STORE_URL = "https://chromewebstore.google.com/detail/ublock-origin-lite/ddkjiahejlhfcafbddmgiahcphecmpfh"


def is_ad_url(url):
    """Return True when url belongs to a known ad/interstitial host."""
    try:
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    return bool(host) and any(host == d or host.endswith("." + d) for d in AD_HOSTS)


def check_url(prefs,url):
    site=(urlsplit(url).hostname or "").lower().rstrip(".")
    if not prefs["browser"] or any(site==s or site.endswith("."+s) for s in prefs["blocked_sites"]):
        raise PermissionError("Website blocked in Browser settings.")


def check_app(prefs,exe):
    if Path(exe).name.casefold() in prefs["blocked_apps"]:
        raise PermissionError("Application blocked in Computer use settings.")


def enforce(prefs,op):
    if (op not in ACTIONS or op in prefs["muted"] or
        (op in WEB and not prefs["browser"]) or
        (op in DESKTOP and not prefs["computer"]) or
        (op in ("folder","note") and not prefs["files"]) or
        (op in ("summarize","ask","personal") and not prefs["local_ai"] and not (prefs.get("cloud") and prefs.get("cloud_provider", "Gemini API") in CLOUD_PROVIDERS)) or
        (op == "mcp_call" and not prefs.get("mcp_enabled", True))):
        raise PermissionError(f"{op} is disabled in Settings.")
    if op in APPS:
        check_app(prefs,APPS[op])
    if op in WEB:
        check_app(prefs,"chrome.exe")


def export_data(store,path):
    # Never include vault records, settings or private payment labels.
    data={kind:[v for _,v in store.items(kind)] for kind in DATA}
    with Path(path).open("x",encoding="utf-8") as out:
        json.dump(data,out,ensure_ascii=False,indent=2)


def import_memory(store,path):
    path=Path(path)
    if path.stat().st_size>1024*1024:
        raise ValueError("Choose a file smaller than 1 MB.")
    text=path.read_text(encoding="utf-8-sig")
    values=json.loads(text) if path.suffix.lower()==".json" else text.splitlines()
    if isinstance(values,dict):
        values=values.get("memory")
    if not isinstance(values,list) or len(values)>500 or any(
        not isinstance(x,str) or len(x)>6000 for x in values):
        raise ValueError("Use up to 500 short lines or a JSON list of strings.")
    existing={v for _,v in store.items("memory")}
    new=[v for v in dict.fromkeys(x.strip() for x in values) if v and v not in existing]
    for value in new:
        store.save("memory",value)
    return len(new)
