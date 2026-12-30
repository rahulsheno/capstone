"""Lumen control of a single visible window in the user's existing Chrome process."""
from pathlib import Path
from urllib.parse import urlsplit
import os
import subprocess
import time
import re
_re_bidi = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069]")
import win32api
import win32gui
import win32process
from browser_access import starting_url,same_endpoint,classify
from preferences import enforce,check_app

LIVE="Existing Chrome"

class ChromeError(RuntimeError):
    pass

def _managed_chrome_pids(pids):
    """Identify any Chrome PIDs launched by Playwright or pointing at LumenDesk's browser_profile."""
    if not pids:
        return set()
    try:
        filt = " OR ".join(f"ProcessId={int(p)}" for p in pids)
        ps = f"Get-CimInstance Win32_Process -Filter '{filt}' | Where-Object {{ $_.CommandLine -match '--remote-debugging-pipe|LumenDesk[\\\\/]browser_profile' }} | ForEach-Object {{ $_.ProcessId }}"
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps],
            text=True, timeout=4, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return {int(tok.strip()) for tok in out.splitlines() if tok.strip().isdigit()}
    except Exception:
        return set()


def _same_host(a, b):
    try:
        ua, ub = urlsplit(str(a)), urlsplit(str(b))
        return ua.scheme == "https" and ub.scheme == "https" and ua.netloc.lower() == ub.netloc.lower() and bool(ua.netloc)
    except Exception:
        return False


def _send_unicode_text(text):
    """Send Unicode keystrokes (including newlines) into the focused Windows control via SendInput."""
    import ctypes
    from ctypes import wintypes
    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        ]
    class _INPUTUNION(ctypes.Union):
        _fields_ = [("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 24)]
    class INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004
    events = []
    for ch in str(text):
        if ch == "\n":
            for flags in (0, KEYEVENTF_KEYUP):
                events.append(INPUT(type=1, u=_INPUTUNION(ki=KEYBDINPUT(wVk=0x0D, wScan=0, dwFlags=flags, time=0, dwExtraInfo=0))))
        else:
            code = ord(ch)
            for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
                events.append(INPUT(type=1, u=_INPUTUNION(ki=KEYBDINPUT(wVk=0, wScan=code, dwFlags=flags, time=0, dwExtraInfo=0))))
    if events:
        arr = (INPUT * len(events))(*events)
        ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))


def chrome_windows():
    result={}
    def collect(hwnd,_):
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd)=="Chrome_WidgetWin_1":
            try:
                pid=win32process.GetWindowThreadProcessId(hwnd)[1]
                proc=win32api.OpenProcess(0x410,False,pid)
                try:
                    path=Path(win32process.GetModuleFileNameEx(proc,0))
                finally:
                    proc.Close()
                if path.name.lower()=="chrome.exe":
                    result[hwnd]=(pid,path)
            except Exception:
                pass
    win32gui.EnumWindows(collect,None)
    return result

class LiveChrome:
    def __init__(self,gate,options,emit):
        from comtypes import COMError
        self.com_error=COMError
        from comtypes.client import CreateObject,GetModule
        self.lib=GetModule("UIAutomationCore.dll")
        self.api=CreateObject(self.lib.CUIAutomation,interface=self.lib.IUIAutomation)
        self.gate,self.options,self.emit=gate,options,emit
        self.hwnd=0
        self.url=""
        self.pid=0

    def check(self):
        self.gate.check()
        if self.hwnd and (not win32gui.IsWindow(self.hwnd) or
                win32process.GetWindowThreadProcessId(self.hwnd)[1]!=self.pid):
            raise ChromeError("The Chrome window closed. Control returned.")

    def status(self,title,detail="Browsing the web"):
        self.emit("chrome_live",(self.hwnd,title,detail))

    def first(self,root,prop,value):
        return root.FindFirst(4,self.api.CreatePropertyCondition(prop,value))

    def pattern(self,el,number,kind):
        return el.GetCurrentPattern(number).QueryInterface(kind)

    def document(self):
        self.check()
        root=self.api.ElementFromHandle(self.hwnd)
        doc=self.first(root,30003,50030)
        if doc and not doc.GetCurrentPattern(10002):
            docs=root.FindAll(4,self.api.CreatePropertyCondition(30003,50030))
            doc=next((docs.GetElement(i) for i in range(docs.Length)
                      if docs.GetElement(i).GetCurrentPattern(10002)),None)
        if doc:
            return doc,self.pattern(doc,10002,self.lib.IUIAutomationValuePattern).CurrentValue
        return None,""

    def wait_url(self,url):
        deadline=time.monotonic()+18
        while time.monotonic()<deadline:
            self.check()
            try:
                doc,current=self.document()
                if doc and current.startswith("https://") and (same_endpoint(current,url) or _same_host(current,url)):
                    self.url=current
                    return doc
                if doc and "accounts.google." in current and "accounts.google." not in url and time.monotonic() > (deadline - 12):
                    raise ChromeError(f"Your running Chrome profile is not signed in (redirected to {urlsplit(current).netloc}). Sign in there first.")
            except (OSError,ValueError,AttributeError,self.com_error):
                pass
            time.sleep(.2)
        raise ChromeError("Chrome did not show the approved address. Check the selected profile and tab.")

    def start(self,url):
        from comtypes import COMError
        self.com_error=COMError
        check_app(self.options,"chrome.exe")
        if not self.options["computer"]:
            raise PermissionError("Enable Computer use before connecting to Chrome.")
        starting_url(url,self.options)
        before=chrome_windows()
        installed={Path(os.environ[key])/"Google/Chrome/Application/chrome.exe"
                   for key in ("ProgramFiles","ProgramFiles(x86)","LOCALAPPDATA") if key in os.environ}
        processes={(pid,path) for pid,path in before.values() if path in installed}
        if len(processes)>1:
            managed=_managed_chrome_pids({pid for pid,_ in processes})
            if managed:
                processes={(pid,path) for pid,path in processes if pid not in managed}
        if len(processes)!=1:
            raise ChromeError("Open one regular Google Chrome profile first, then try again.")
        self.pid,path=next(iter(processes))
        self.check()
        subprocess.Popen([str(path),"--new-window",url])
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            self.gate.check()
            matches=[w for w,info in chrome_windows().items() if w not in before and info==(self.pid,path)]
            if len(matches)==1:
                self.hwnd=matches[0]
                break
            time.sleep(.15)
        if not self.hwnd:
            raise ChromeError("Could not identify a new window in the running Chrome process.")
        self.status("Connecting to Chrome")
        self.wait_url(url)
        if win32gui.GetForegroundWindow()!=self.hwnd:
            try:
                win32gui.SetForegroundWindow(self.hwnd)
            except Exception:
                pass
        self.status(urlsplit(url).hostname)

    def verified(self):
        doc,current=self.document()
        if not doc or not current:
            raise ChromeError("The selected tab or address changed. Lumen stopped.")
        if current != self.url:
            if _same_host(current, self.url):
                starting_url(current, self.options)
                self.url = current
            else:
                raise ChromeError("The selected tab or address changed. Lumen stopped.")
        return doc

    def read(self):
        doc=self.verified()
        name=doc.CurrentName
        text=self.pattern(doc,10014,self.lib.IUIAutomationTextPattern).DocumentRange.GetText(60000)
        self.verified()
        return name,text


    def scroll(self,text):
        doc=self.verified()
        region=self.pattern(doc,10014,self.lib.IUIAutomationTextPattern).DocumentRange.FindText(text,False,True)
        if not region:
            raise ChromeError("The requested text was not found on the current page.")
        self.check()
        region.ScrollIntoView(True)
        self.verified()
        time.sleep(.3)
        boxes=region.GetBoundingRectangles()
        if not boxes:
            raise ChromeError("Could not verify the selected text on screen.")
        return boxes[:4]

    def controls(self, limit=50):
        """Return concise UIA buttons, links, and safe editable field names for Existing Chrome."""
        from dom_agent import SENSITIVE
        doc = self.verified()
        cond = self.api.CreateOrCondition(
            self.api.CreateOrCondition(
                self.api.CreatePropertyCondition(30003, 50000),
                self.api.CreatePropertyCondition(30003, 50005),
            ),
            self.api.CreateOrCondition(
                self.api.CreatePropertyCondition(30003, 50004),
                self.api.CreatePropertyCondition(30003, 50003),
            ),
        )
        els = doc.FindAll(4, cond)
        out = []
        seen = set()
        for i in range(min(els.Length, 500)):
            el = els.GetElement(i)
            name = _re_bidi.sub("", (el.CurrentName or "")).replace("\n", " ").strip()
            if not name or SENSITIVE.search(name):
                continue
            ctype = el.CurrentControlType
            kind = "BTN" if ctype == 50000 else "LNK" if ctype == 50005 else "EDT"
            key = (kind, name)
            if key in seen:
                continue
            seen.add(key)
            out.append(f"[{kind}] {name[:100]}")
            if len(out) >= limit:
                break
        return out

    def type_text(self, field, text):
        """Focus an editable UIA field/textbox matching `field` in Existing Chrome and type text safely."""
        from dom_agent import SENSITIVE
        needle = str(field).strip().casefold()
        if not needle:
            raise ChromeError("Specify the target field name to type into.")
        if SENSITIVE.search(str(field)):
            raise PermissionError("Cannot type into sensitive password, OTP, or payment fields.")
        doc = self.verified()
        self.check()
        cond = self.api.CreateOrCondition(
            self.api.CreateOrCondition(
                self.api.CreatePropertyCondition(30003, 50004),
                self.api.CreatePropertyCondition(30003, 50003),
            ),
            self.api.CreatePropertyCondition(30003, 50030),
        )
        els = doc.FindAll(4, cond)
        best = None
        for i in range(min(els.Length, 500)):
            el = els.GetElement(i)
            name = (el.CurrentName or "").strip()
            if not name or SENSITIVE.search(name):
                continue
            low = name.casefold()
            if low == needle:
                mrank = 0
            elif needle in low:
                mrank = 1
            else:
                continue
            ctype = el.CurrentControlType
            trank = 0 if ctype in (50004, 50003) else 1
            score = (mrank, trank, len(name))
            if best is None or score < best[0]:
                best = (score, el, name)
        if not best:
            raise ChromeError(f"Editable field matching '{field}' not found in Existing Chrome.")
        el, matched_name = best[1], best[2]
        if win32gui.GetForegroundWindow() != self.hwnd:
            try:
                win32gui.SetForegroundWindow(self.hwnd)
            except Exception:
                pass
            time.sleep(0.15)
        r = el.CurrentBoundingRectangle
        cx, cy = int((r.left + r.right) / 2), int((r.top + r.bottom) / 2)
        if cx > 0 and cy > 0:
            win32api.SetCursorPos((cx, cy))
            win32api.mouse_event(0x0002, cx, cy, 0, 0)
            win32api.mouse_event(0x0004, cx, cy, 0, 0)
            time.sleep(0.12)
        try:
            el.SetFocus()
        except self.com_error:
            pass
        _send_unicode_text(str(text))
        time.sleep(0.35)
        return matched_name, self.url

    def click(self,text):
        """Click a matching link, button, or text item via Windows UI Automation."""
        needle=str(text).strip().casefold()
        if not needle:
            raise ChromeError("Specify text to click.")
        doc=self.verified()
        self.check()
        # Walk hyperlinks (50005), buttons (50000), tabs (50019), list items (50007), and text (50020)
        cond=self.api.CreateOrCondition(
            self.api.CreateOrCondition(
                self.api.CreatePropertyCondition(30003,50005),
                self.api.CreatePropertyCondition(30003,50000),
            ),
            self.api.CreateOrCondition(
                self.api.CreatePropertyCondition(30003,50019),
                self.api.CreatePropertyCondition(30003,50020),
            ),
        )
        els=doc.FindAll(4,cond)
        # Rank matches: exact Button > exact Link/Tab > exact Text > partial Button > partial Link/Text
        # (prevents clicking background page links instead of modal format buttons like "2D" / "Book tickets").
        best=None
        for i in range(min(els.Length,600)):
            el=els.GetElement(i)
            name=_re_bidi.sub("", (el.CurrentName or "")).strip()
            if not name:
                continue
            low=name.casefold()
            if low==needle:
                match_rank=0
            elif needle in low:
                match_rank=1
            else:
                continue
            ctype=el.CurrentControlType
            type_rank=0 if ctype==50000 else 1 if ctype in (50005,50019) else 2
            score=(match_rank,type_rank,len(name))
            if best is None or score<best[0]:
                best=(score,el,name)
        hit=(best[1],best[2]) if best else None
        if hit:
            el,matched_name=hit
            # Prefer InvokePattern (no cursor hijack needed).
            inv=el.GetCurrentPattern(10000)
            if inv:
                inv.QueryInterface(self.lib.IUIAutomationInvokePattern).Invoke()
            else:
                # Fallback: scroll into view and click its bounding rect center via Win32.
                if win32gui.GetForegroundWindow()!=self.hwnd:
                    try:
                        win32gui.SetForegroundWindow(self.hwnd)
                    except Exception:
                        pass
                    time.sleep(.15)
                try:
                    el.SetFocus()
                except self.com_error:
                    pass
                r=el.CurrentBoundingRectangle
                cx,cy=int((r.left+r.right)/2),int((r.top+r.bottom)/2)
                if cx<=0 and cy<=0:
                    raise ChromeError(f"Element '{matched_name}' is not visible on screen.")
                win32api.SetCursorPos((cx,cy))
                win32api.mouse_event(0x0002,cx,cy,0,0)
                win32api.mouse_event(0x0004,cx,cy,0,0)
        else:
            # Fallback to TextPattern bounding box
            boxes=self.scroll(text)
            if win32gui.GetForegroundWindow()!=self.hwnd:
                try:
                    win32gui.SetForegroundWindow(self.hwnd)
                except Exception:
                    pass
                time.sleep(.15)
            cx,cy=int(boxes[0]+boxes[2]/2),int(boxes[1]+boxes[3]/2)
            win32api.SetCursorPos((cx,cy))
            win32api.mouse_event(0x0002,cx,cy,0,0)
            win32api.mouse_event(0x0004,cx,cy,0,0)
            matched_name=str(text).strip()
        time.sleep(1.2)
        self.check()
        try:
            _,new_url=self.document()
            if new_url and new_url.startswith("https://"):
                starting_url(new_url,self.options)
                self.url=new_url
        except (OSError,ValueError,self.com_error):
            pass
        return matched_name,self.url

    def go(self,url):
        starting_url(url,self.options)
        self.verified()
        if url==self.url:
            return
        if win32gui.GetForegroundWindow()!=self.hwnd:
            raise ChromeError("Chrome lost focus. Control returned to you.")
        self.status("Opening the next listing")
        root=self.api.ElementFromHandle(self.hwnd)
        bar=self.first(root,30012,"OmniboxViewViews")
        if not bar or bar.CurrentFrameworkId!="Chrome" or bar.CurrentControlType!=50004:
            raise ChromeError("Could not verify the Chrome address bar.")
        val=self.pattern(bar,10002,self.lib.IUIAutomationValuePattern)
        self.check()
        bar.SetFocus()
        time.sleep(.12)
        self.check()
        if not bar.CurrentHasKeyboardFocus or win32gui.GetForegroundWindow()!=self.hwnd:
            raise ChromeError("The Chrome address bar lost focus.")
        val.SetValue(url)
        time.sleep(.15)
        self.verified()
        self.check()
        if val.CurrentValue!=url or not bar.CurrentHasKeyboardFocus or win32gui.GetForegroundWindow()!=self.hwnd:
            raise ChromeError("The browser address changed before navigation. Lumen stopped.")
        win32gui.PostMessage(self.hwnd,0x100,13,0x001C0001)
        win32gui.PostMessage(self.hwnd,0x101,13,0xC01C0001)
        self.wait_url(url)
    def map_point(self):
        from movies import coordinates
        from urllib.parse import parse_qs
        doc=self.verified()
        links=doc.FindAll(4,self.api.CreatePropertyCondition(30003,50005))
        for i in range(min(links.Length,60)):
            self.check()
            item=links.GetElement(i)
            if not item.GetCurrentPattern(10002):
                continue
            u=urlsplit(self.pattern(item,10002,self.lib.IUIAutomationValuePattern).CurrentValue or "")
            if u.hostname in ("maps.google.co.in","maps.google.com"):
                self.verified()
                return coordinates(parse_qs(u.query).get("q",[""])[0].rstrip(")"))

    def content(self,needle=""):
        end=time.monotonic()+7
        while True:
            self.check()
            title,text=self.read()
            text=text.replace("\ufffc","").strip()
            issue=classify(200,title,text)
            if issue:
                raise ChromeError(str(issue))
            if text and (not needle or needle.casefold() in text.casefold()):
                return title,text
            if time.monotonic()>end:
                if not text:
                    raise ChromeError("Chrome returned no readable content.")
                return title,text
            time.sleep(.25)


def plans(job):
    from movies import VENUES,city_slug,BMS
    if job.kind=="Movie":
        f=job.fields
        city=city_slug(f["City"])
        day=f["Date"].replace("-","")
        venues=VENUES.get(city,{})
        if venues:
            return [f"{BMS}/cinemas/{city}/{slug}/buytickets/{code}/{day}" for code,slug in venues.items()]
    return [job.validate()]


def run_existing(job,options,gate,review,log,engine):
    from movies import venue_times,coordinates,distance,Cinema
    from comtypes import COMError
    enforce(options,"read")
    enforce(options,"find") if job.kind=="Movie" else None
    urls=plans(job)
    for url in urls:
        starting_url(url,options)
    scope=("Compare live schedules in the limited five-cinema directory. Read listing text and public map links. " if len(urls)>1 else
           "Read the visible page and locate the requested text. ")
    if review("Use a new window in your running Chrome profile? It may be signed in. "+scope+
              "Lumen will navigate only these addresses. No form submissions or seat selection.\n\n"+"\n".join(urls),
              ["Start in Chrome"])!="Start in Chrome":
        raise ChromeError("Chrome request canceled.")
    c=LiveChrome(gate,options,engine.emit)
    try:
        c.start(urls[0])
        f=job.fields
        if len(urls)==1:
            needle=f.get("Find","") or f.get("Movie","")
            c.status("Lumen · "+urlsplit(urls[0]).hostname,"Reading the page")
            title,text=c.content(needle)
            if needle:
                c.scroll(needle)
                return "In view","Verified in Chrome · "+needle
            return "Page verified","Opened in Chrome · "+title[:150]+"\n"+text[:650]
        origin=coordinates(f["Origin"])
        found=[]
        for i,url in enumerate(urls,1):
            gate.check()
            if i!=1:
                c.go(url)
            c.status(f"BookMyShow  ·  Cinema {i} of {len(urls)}","Checking showtimes")
            title,text=c.content(f["Movie"])
            times=venue_times(text,f)
            name=title.split(" | ")[0][:110]
            if not times or name not in text:
                log("No matching show verified at cinema "+str(i))
                continue
            point=c.map_point() if origin else None
            km=distance(origin,point) if point else None
            found.append(Cinema(name,url,times,km))
            log("Matched · "+name+" · "+", ".join(times))
        if not found:
            raise ChromeError("No matching showtimes verified for this format and date.")
        found.sort(key=lambda item:item.km if item.km is not None else float("inf"))
        result="\n\n".join((f"{item.km:.1f} km · " if item.km is not None else "")+item.name+
                         "\n"+"   ·   ".join(item.times) for item in found)
        log(f"{f['Movie']} · {f['Date']} · {f['Language']} {f['Format']}\nLimited directory · straight-line estimates\n\n"+result)
        best=found[0]
        c.go(best.url)
        c.status(best.name,"Rechecking the listing")
        title,text=c.content(f["Movie"])
        if best.name not in title or venue_times(text,f)!=best.times:
            raise ChromeError("The listing changed. No seats selected.")
        c.scroll(best.times[0])
        return "Showtimes ready","Rechecked in Chrome · "+best.name+"\n"+", ".join(best.times)+"\nNo seats selected."
    except (COMError,AttributeError,OSError) as exc:
        raise ChromeError("Chrome’s accessibility controls changed. Stopped without booking.") from exc
    finally:
        engine.emit("chrome_end",None)
