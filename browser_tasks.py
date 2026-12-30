"""User-directed browser jobs. Never entered from the AI planner or a saved routine."""
from dataclasses import dataclass,field
from datetime import date
from urllib.parse import urlsplit,urlencode
import re
import time
from playwright.sync_api import sync_playwright, Error as BrowserError
from core import checked_url
from preferences import enforce,check_url,load
from chrome_live import LIVE,ChromeError,run_existing
from browser_access import (NORMAL,MANAGED,AccessIssue,ManualHandoff,can_handoff,
    open_regular,inspect_page,resolve_access,launch_managed)

GMAIL="https://mail.google.com/mail/u/0/"
KINDS={
    "Hotel":("Destination","Check-in","Check-out","Guests"),
    "Restaurant":("Restaurant or city","Date","Time","Party size"),
    "Train":("From","To","Departure date","Passengers"),
    "Flight":("From","To","Departure date","Return date","Passengers"),
    "Appointment":("Service","Location","Date","Time"),
}
FIELD_NAMES={
    "From":["From","Origin","Departure city","Departure station"],
    "To":["To","Destination","Arrival city","Arrival station"],
    "Destination":["Destination","Where are you going?","City"],
    "Check-in":["Check-in","Check in","Check-in date","Arrival date"],
    "Check-out":["Check-out","Check out","Check-out date","Departure date"],
    "Departure date":["Departure date","Travel date","Date","Depart"],
    "Return date":["Return date","Return"],
    "Party size":["Party size","People","Guests","Number of guests"],
    "Guests":["Guests","Number of guests","Adults"],
    "Passengers":["Passengers","Adults","Number of passengers"],
    "Restaurant or city":["Restaurant or city","Restaurant","Location","City"],
    "Name":["Full name","Name","Guest name","Your name"],
    "Email":["Email","Email address","Your email"],
    "Phone":["Phone","Phone number","Mobile number"],
    "Date":["Date","Appointment date","Reservation date"],
    "Time":["Time","Appointment time","Reservation time"],
}
ADDRESS=re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
UNSAFE=re.compile(r"[\x00-\x09\x0b-\x1f\u202a-\u202e\u2066-\u2069]")
CONFIRM=re.compile(r"^(?:Confirm (?:my |your )?(?:booking|reservation|appointment)|Reserve table|Book appointment|Book a table)$",re.I)
SEARCH=re.compile(r"^(?:Check availability|Show availability|Find (?:flights|trains|a table|rooms|appointments)|Search (?:flights|trains|hotels|rooms|appointments))$",re.I)
PAYMENT=re.compile(r"pay|charge|deposit|fee|prepaid|purchase|checkout|credit card|debit card|\b(?:USD|EUR|GBP|INR|CAD|AUD|JPY)\b|[$€£₹¥]",re.I)
RECEIPT=re.compile(r"^(?:Your )?(?:booking|reservation|appointment) (?:is |has been )?(?:confirmed|scheduled)[.!]?$",re.I)


class StopJob(Exception):
    """Expected end without a verified submission."""


@dataclass
class BrowserJob:
    kind:str
    fields:dict=field(default_factory=dict)
    url:str=""
    send:bool=False

    def validate(self):
        if self.kind not in (*KINDS,"Gmail","Movie","Chrome"):
            raise ValueError("Unknown browser task.")
        for key,val in self.fields.items():
            if not isinstance(val,str) or UNSAFE.search(val) or len(val)>(6000 if key=="Message" else 250):
                raise ValueError(f"Invalid or overlong {key}.")
            if key!="Message" and "\n" in val:
                raise ValueError("Use one line per field.")
        if self.kind=="Chrome":
            if set(self.fields)!={"Find"} or self.send:
                raise ValueError("Use the Chrome browser form.")
            return checked_url(self.url)
        if self.kind=="Movie":
            from movies import validate_movie
            return validate_movie(self)
        if self.kind=="Gmail":
            if "From" in self.fields and not ADDRESS.fullmatch(self.fields["From"]):
                raise ValueError("Check the sending account.")
            if set(self.fields)-{"From"}!={"To","Subject","Message"} or not ADDRESS.fullmatch(self.fields["To"]):
                raise ValueError("Enter one recipient email address.")
            if not all(v.strip() for v in self.fields.values()):
                raise ValueError("Enter a subject and message.")
            return GMAIL
        names=KINDS[self.kind]
        if set(self.fields)-set(names)-{"Name","Email","Phone"}:
            raise ValueError("Unknown booking field.")
        if self.fields.get("Email") and not ADDRESS.fullmatch(self.fields["Email"]):
            raise ValueError("Check your contact email.")
        for k in names:
            v=self.fields.get(k,"")
            if not v and k=="Return date":
                continue
            if not v.strip():
                raise ValueError(f"Enter {k}.")
            if k.lower().endswith("date") or k in ("Check-in","Check-out"):
                if not re.fullmatch(r"\d{4}-\d\d-\d\d",v) or date.fromisoformat(v)<date.today():
                    raise ValueError("Use a current or future date in YYYY-MM-DD format.")
            if k=="Time" and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",v):
                raise ValueError("Use 24-hour time, HH:MM.")
            if k in ("Guests","Passengers","Party size") and not re.fullmatch(r"[1-9]\d?",v):
                raise ValueError("Choose 1–99 people.")
        if self.kind=="Hotel" and self.fields["Check-out"]<=self.fields["Check-in"]:
            raise ValueError("Check-out must follow check-in.")
        if self.fields.get("Return date") and self.fields["Return date"]<self.fields["Departure date"]:
            raise ValueError("Return cannot precede departure.")
        if self.url:
            return checked_url(self.url)
        # Only public search fields ever go into a search URL.
        f=self.fields
        if self.kind=="Hotel":
            return "https://www.booking.com/searchresults.html?"+urlencode(dict(
                ss=f["Destination"],checkin=f["Check-in"],checkout=f["Check-out"],
                group_adults=f["Guests"],no_rooms=1,group_children=0))
        if self.kind=="Flight":
            trip="returning "+f["Return date"] if f.get("Return date") else "one way"
            query=f"Flights from {f['From']} to {f['To']} on {f['Departure date']} {trip} for {f['Passengers']} adults"
            return "https://www.google.com/travel/flights?"+urlencode({"q":query})
        if self.kind=="Train":
            return "https://www.ixigo.com/trains"
        query=(f"{f['Service']} appointment {f['Location']}" if self.kind=="Appointment"
               else f"restaurant table reservation {f['Restaurant or city']}")
        return "https://www.bing.com/search?"+urlencode({"q":query})

    def preview(self):
        return "\n".join(f"{k}   {v}" for k,v in self.fields.items() if v)


def page_origin(page,options):
    url=checked_url(page.url)
    check_url(options,url)
    return "https://"+urlsplit(url).netloc.lower()


def field_match(page,key):
    """Only exact labels on visible standard controls. Never interpret site instructions."""
    choices=FIELD_NAMES.get(key,[key])
    pattern=re.compile(r"^\s*(?:"+"|".join(map(re.escape,choices))+r")\s*[:*]?\s*$",re.I)
    controls=page.get_by_label(pattern).or_(page.get_by_placeholder(pattern))
    if controls.count()!=1:
        return None
    loc=controls.first
    if not loc.is_visible() or not loc.is_editable():
        return None
    kind=loc.evaluate("""el => {
        if(!['INPUT','SELECT'].includes(el.tagName)) return '';
        if(!['text','email','tel','date','time','number','search','select-one'].includes(el.type)) return '';
        if(/password|passwd|passcode|card|cc-|otp|one.time|cvc|cvv|bank|token|payment/i.test(
          [el.name,el.id,el.autocomplete].join(' '))) return '';
        return el.type;
    }""")
    if not kind:
        return None
    return loc,kind


def matching(page,job):
    return {k:v for k,v in job.fields.items() if v and field_match(page,k)}


def fill_fields(page,job,values,gate,origin,options):
    if page_origin(page,options)!=origin or matching(page,job)!=values:
        raise StopJob("The form changed. Review it in the browser.")
    for key,value in values.items():
        gate.check()
        if page_origin(page,options)!=origin:
            raise StopJob("The site changed during entry.")
        match=field_match(page,key)
        if not match:
            raise StopJob("A field changed. Check the browser.")
        loc,kind=match
        if kind=="select-one":
            loc.select_option(label=value)
        else:
            loc.fill(value)
        verify_field(page,key,value)
    for k,v in values.items():
        verify_field(page,k,v)


def verify_field(page,key,value):
    match=field_match(page,key)
    if not match:
        raise StopJob(f"Could not confirm {key}.")
    loc,kind=match
    actual=loc.locator("option:checked").inner_text() if kind=="select-one" else loc.input_value()
    if actual!=value:
        raise StopJob(f"{key} did not match the requested value.")


def gmail_origin(page,options,job=None):
    if page_origin(page,options)!="https://mail.google.com":
        raise StopJob("Open Gmail and finish signing in before continuing.")
    if job and job.fields.get("From"):
        account=page.locator('[aria-label^="Google Account:"]:visible')
        if account.count()!=1 or [a.lower() for a in ADDRESS.findall(account.get_attribute("aria-label"))]!=[job.fields["From"].lower()]:
            raise StopJob("Could not verify the requested Gmail account. Check which account is signed in.")


def draft_dialog(page):
    dialog=page.locator('[role="dialog"]:visible').filter(has=page.locator('input[name="subjectbox"]'))
    if dialog.count()!=1:
        raise StopJob("Keep exactly one Gmail compose window open.")
    return dialog


def verify_draft(page,job,options):
    gmail_origin(page,options,job)
    dialog=draft_dialog(page)
    emails=dialog.locator('[data-hovercard-id*="@"],[email*="@"]').evaluate_all(
        """els=>els.map(el=>el.getAttribute('email')||el.getAttribute('data-hovercard-id'))""")
    addr=job.fields["To"]
    if emails!=[addr] or dialog.locator('input[role="combobox"],textarea[name=to],textarea[name=cc],textarea[name=bcc]').evaluate_all("els=>els.some(e=>e.value.trim())"):
        raise StopJob("Recipient could not be verified. Inspect the Gmail draft.")
    if dialog.locator('input[name="subjectbox"]').input_value()!=job.fields["Subject"]:
        raise StopJob("Subject changed. Nothing sent by Lumen.")
    body=dialog.locator('[contenteditable="true"][role="textbox"]:visible')
    if body.inner_text().strip()!=job.fields["Message"].strip() or body.locator("img,iframe,object").count():
        raise StopJob("Message changed. Inspect the Gmail draft.")
    if dialog.locator('[aria-label*="attachment" i][role="listitem"],[download]').count():
        raise StopJob("Attachments require manual review.")
    return dialog


def gmail_task(page,job,options,gate,review,log):
    review("Sign in yourself if needed. In English Gmail, close any open compose windows and choose Continue. "
           "Lumen will check Gmail and open a blank draft. Never enter passwords in Lumen.",["Continue"])
    resolve_access(page,200,GMAIL,options,gate,review)
    gmail_origin(page,options,job)
    if page.locator('input[name="subjectbox"]:visible').count():
        raise StopJob("Close the existing compose window first.")
    gate.check()
    page.get_by_role("button",name="Compose",exact=True).click()
    page.locator('input[name="subjectbox"]:visible').wait_for()
    review("Enter this message in Gmail? Gmail may save a copy on its servers.\n\n"+job.preview(),["Fill draft"])
    gmail_origin(page,options,job)
    draft=draft_dialog(page)
    body=draft.locator('[contenteditable="true"][role="textbox"]:visible')
    subject=draft.locator('input[name="subjectbox"]')
    recipient=draft.locator('input[role="combobox"]:visible,textarea[name="to"]:visible')
    if subject.input_value() or body.inner_text().strip() or recipient.input_value() or draft.locator('[email*="@"],[data-hovercard-id*="@"]').count():
        raise StopJob("The new draft is not blank. Check signatures or recipients.")
    gate.check()
    recipient.fill(job.fields["To"])
    gate.check()
    recipient.press("Enter")
    gate.check()
    subject.fill(job.fields["Subject"])
    gate.check()
    body.fill(job.fields["Message"])
    verify_draft(page,job,options)
    log("Recipient, subject and message verified in the open draft.")
    if not job.send:
        return "Draft ready","Draft filled. Nothing sent."
    review("Send this email now? Check the sending account and the complete draft in Gmail.\n\n"+job.preview(),
           ["Send email"])
    submit_email(page,job,options,gate)
    return "Sent","Gmail displayed “Message sent”. Delivery is not guaranteed."


def submit_email(page,job,options,gate):
    gate.check()
    draft=verify_draft(page,job,options)

    # Ignore any existing success toast instead of accepting it for this job.
    sent=page.get_by_text("Message sent",exact=True).filter(visible=True)
    if sent.count():
        raise StopJob("A previous send notification is still visible. Inspect Gmail.")
    send=draft.get_by_role("button",name=re.compile(r"^Send(?: [\u202a-\u202e]*\(Ctrl[+-]Enter\)[\u202a-\u202e]*)?$"))
    if send.count()!=1:
        raise StopJob("Could not uniquely identify Send. Inspect the draft.")
    gate.check()
    send.click(timeout=2500)
    sent.first.wait_for(state="visible",timeout=10000)
    gmail_origin(page,options)
    if page.locator('input[name="subjectbox"]:visible').count():
        raise StopJob("Send status uncertain. Check Sent before retrying.")


def receipt(page):
    return page.get_by_text(RECEIPT).filter(visible=True)


def final_snapshot(page,job,options,pattern=CONFIRM):
    """Only handle a single conventional, non-payment form with verifiable request fields."""
    origin=page_origin(page,options)
    submit=page.get_by_role("button",name=pattern)
    if submit.count()!=1 or not submit.is_enabled() or receipt(page).count():
        return None
    form=submit.locator("xpath=ancestor::form[1]")
    if form.count()!=1:
        return None
    target=form.evaluate("f=>new URL(f.action||location.href).origin")
    if target!=origin or submit.get_attribute("formaction") is not None or form.locator(
        "input[type=password],input[type=file],iframe,[autocomplete^='cc-']").count():
        return None
    text=form.inner_text()
    if PAYMENT.search(page.locator("body").inner_text()):
        return None
    if form.locator("input:visible:not([type=submit]):not([type=button]),select:visible,textarea:visible").count()!=sum(
            1 for v in job.fields.values() if v):
        return None
    for k,v in job.fields.items():
        if v:
            if not field_match(form,k):
                return None
            verify_field(form,k,v)
    return origin,page.url,text,form.evaluate("f=>f.action"),submit.inner_text(),form.evaluate(
        "f=>Array.from(f.elements).filter(e=>e.type!='hidden').map(e=>[e.name,e.type,e.value,e.checked])")


def try_search(page,job,options,gate,review,log):
    snapshot=final_snapshot(page,job,options,SEARCH)
    if not snapshot:
        return False
    if review(f"Search availability at {snapshot[0]} using “{snapshot[4]}”?\n\n"+job.preview(),
              ["Search availability","Skip"])=="Skip":
        return True
    gate.check()
    if final_snapshot(page,job,options,SEARCH)!=snapshot:
        raise StopJob("Search changed. Inspect the page before continuing.")
    old=page.locator("body").inner_text()
    gate.check()
    page.get_by_role("button",name=SEARCH).click(timeout=2500)
    for _ in range(30):
        gate.check()
        page.wait_for_timeout(150)
        if page.url!=snapshot[1] or page.locator("body").inner_text()!=old:
            log("Page changed after search. Check availability in the browser and choose an option.")
            return True
    raise StopJob("Search result not verified. Check the browser before repeating the search.")


SUGGESTIONS={
    ("www.ixigo.com","Train"):[("From","Enter Origin"),("To","Enter Destination")],
    ("www.practo.com","Appointment"):[("Location","Search location"),("Service","Search doctors, clinics, hospitals, etc.")],
    ("www.zomato.com","Restaurant"):[("Restaurant or city","Search for restaurant, cuisine or a dish")],
    ("www.opentable.com","Restaurant"):[("Restaurant or city","Location, Restaurant, or Cuisine")],
}


def blocked_page(page):
    return inspect_page(page) is not None


def guide_suggestions(page,job,options,gate,review,log):
    origin=page_origin(page,options)
    for key,hint in SUGGESTIONS.get((urlsplit(origin).hostname,job.kind),[]):
        loc=page.get_by_placeholder(hint,exact=True).and_(page.locator('input:is([type=text],[type=search],:not([type])):visible'))
        if loc.count()!=1 or not loc.is_editable():
            continue
        value=job.fields[key]
        url=page.url
        if review(f"Enter {key} at {origin}?\n\n{value}\n\nChoose the matching suggestion yourself before continuing.",
                  ["Enter text","Skip"])=="Skip":
            continue
        gate.check()
        if page.url!=url or page_origin(page,options)!=origin:
            raise StopJob("The page changed. Inspect the new page first.")
        loc.fill(value)
        page.wait_for_timeout(450)
        if loc.input_value()!=value:
            log(f"The site reset {key}. Enter it manually and select a suggestion.")
        else:
            log(f"Checked the text for {key}. Selection still requires your review.")
        if review(f"Select the matching {key} suggestion in the browser. Verify the selection on the site.",
                  ["Continue","Finish manually"])=="Finish manually":
            break
        if page.url!=url:
            break


def booking_task(page,job,options,gate,review,log):
    original=page
    while True:
        gate.check()
        choice=review("Check dates, counts and selections on the site. Choose Inspect form for help entering fields. Lumen inspects the newest open tab, "
                      "so close unrelated tabs first. Handle sign-in, payment and verification yourself.",
                      ["Inspect form","Check confirmation","Finish manually"])
        if choice=="Finish manually":
            return "Manual handoff","Browser left open. No reservation verified."
        pages=[p for p in original.context.pages if not p.is_closed() and p not in getattr(original,"_previous_tabs",())]
        if not pages:
            raise StopJob("The booking tab was closed.")
        page=pages[-1]
        origin=page_origin(page,options)
        issue=inspect_page(page)
        if issue:
            if not issue.can_resume:
                raise StopJob(str(issue)+" Complete verification manually or choose another provider.")
            resolve_access(page,200,job.validate(),options,gate,review)
            origin=page_origin(page,options)
        if choice=="Check confirmation":
            if receipt(page).count()==1:
                return "Confirmation seen",f"{origin} displays a booking confirmation. Check the reference with the provider."
            log("No clear confirmation found on the newest tab.")
            continue
        if (urlsplit(origin).hostname,job.kind) in SUGGESTIONS:
            guide_suggestions(page,job,options,gate,review,log)
            return "Manual handoff","Check the selections, dates and availability in the browser. No reservation verified."
        values=matching(page,job)
        ai_matches={}
        if not values and options.get("local_ai", True):
            from dom_agent import find_field_with_ai
            from core import LOCAL, infer
            model = options.get("local_model", LOCAL) or LOCAL
            for k, v in job.fields.items():
                if not v:
                    continue
                try:
                    hit = find_field_with_ai(page, k, job.kind, model, infer)
                except Exception:
                    hit = None
                if hit:
                    ai_matches[k] = (v, hit)
        if not values and not ai_matches:
            log("No supported fields on this page. Select an option or complete custom controls manually.")
            continue
        if not values and ai_matches:
            preview_ai = "\n".join(f"{k}   {val}  →  {hit[1].get('name') or hit[1].get('placeholder')}" for k, (val, hit) in ai_matches.items())
            if review(f"AI matched these controls on {origin}. Approve filling them?\n\n" + preview_ai,
                      ["Fill fields", "Skip"]) == "Skip":
                continue
            for k, (val, (loc, item)) in ai_matches.items():
                gate.check()
                if page_origin(page, options) != origin:
                    raise StopJob("The site changed during entry.")
                if item.get("tag") == "select":
                    loc.select_option(label=val)
                else:
                    loc.fill(val)
            log(f"AI-matched and filled {len(ai_matches)} fields at {origin}.")
            if try_search(page, job, options, gate, review, log):
                continue
            continue
        summary="\n".join(f"{k}   {v}" for k,v in values.items())
        if review(f"Share these fields with {origin}? The site may save them immediately.\n\n"+summary,
                  ["Fill fields","Skip"])=="Skip":
            continue
        fill_fields(page,job,values,gate,origin,options)
        log(f"Verified {len(values)} fields at {origin}.")
        if try_search(page,job,options,gate,review,log):
            continue
        snapshot=final_snapshot(page,job,options)
        if not snapshot:
            log("Review remaining fields and complete checkout yourself. Lumen will not submit this form.")
            continue
        if review(f"Submit a reservation at {origin}? Check the provider, availability and terms in the browser. "
                  "Approve only if there is no payment or fee.\n\n"+job.preview()+"\n\nPage text (untrusted)\n"+snapshot[2],
                  ["Confirm booking","Skip"])=="Skip":
            continue
        gate.check()
        if final_snapshot(page,job,options)!=snapshot:
            raise StopJob("Reservation changed during review. Inspect it manually.")
        gate.check()
        page.get_by_role("button",name=CONFIRM).click(timeout=2500)
        receipt(page).first.wait_for(state="visible",timeout=10000)
        if page_origin(page,options)!=origin:
            raise StopJob("Provider changed. Check your booking before retrying.")
        return "Confirmation seen",f"{origin} displayed a confirmation. Check the provider’s receipt."


class Review:
    def __init__(self,gate,pump):
        self.gate,self.pump=gate,pump

    def __call__(self,message,choices,items=None):
        self.gate.check()
        answer=[]
        self.gate.emit("browser_review",(message,choices,answer,items))
        while not answer:
            self.gate.check()
            self.pump()
        self.gate.check()
        return answer[0]


def pump(engine):
    """Dispatch Playwright events while the human uses a guided browser tab."""
    if engine.browser and engine.browser.is_connected():
        for context in engine.browser.contexts:
            for page in context.pages:
                if not page.is_closed():
                    try:
                        page.wait_for_timeout(45)
                        return
                    except BrowserError:
                        pass
    time.sleep(.04)


def new_tab(engine,options,gate,session=None):
    launch_managed(engine,options,gate)
    if getattr(engine, "persistent_context", None):
        context = engine.persistent_context
        previous = tuple(context.pages)
        gate.check()
        page = context.new_page()
        page._previous_tabs = previous
        context.set_default_timeout(3500)
        return page
    contexts=engine.guided_contexts
    if session and session in contexts:
        context=contexts[session]
        previous=tuple(context.pages)
        gate.check()
        page=context.new_page()
        page._previous_tabs=previous
        return page
    context=engine.browser.new_context(no_viewport=True,service_workers="block",accept_downloads=False)
    def route(r):
        try:
            url=r.request.url
            if urlsplit(url).scheme!="https":
                return r.abort()
            check_url(options,url)
            r.continue_()
        except PermissionError:
            r.abort()
        except BrowserError:
            pass
    context.route("**/*",route)
    page=context.new_page()
    context.set_default_timeout(3500)
    if session:
        contexts[session]=context
        context.on("close",lambda _:contexts.pop(session,None))
    return page


def run_job(engine,job,gate,thread):
    from engine import Cancelled
    options=load(engine.store)
    status="Unverified"
    label=job.kind if job.kind in ("Gmail","Chrome") else job.kind+" booking"
    def log(message):
        engine.emit("log",message)
    try:
        url=job.validate()
        if job.kind!="Chrome" and not options["gmail" if job.kind=="Gmail" else "bookings"]:
            raise PermissionError("This workflow is disabled in Settings → Browser.")
        enforce(options,"open")
        if not job.url and job.kind!="Gmail":
            enforce(options,"search")
        check_url(options,url)
        review=Review(gate,lambda:pump(engine))
        if job.kind=="Chrome":
            if job.fields.get("Find"):
                enforce(options,"find")
            status,result=run_existing(job,options,gate,review,log,engine)
            log(result)
            return
        session=(thread,job.kind,urlsplit(url).netloc.lower()) if options["reuse_guided"] else None
        preview=("Lumen uses a temporary session for this site, chat and workflow until exit." if session else
                 "Lumen uses a fresh temporary profile.")+"\nThe site will receive this request.\n"+url
        if job.kind=="Movie":
            preview+="\n\nRead the BookMyShow city catalogue, open the matching movie and check the selected format and date. Retry a failed schedule once. No seat selection or payment. Your starting point stays local.\n\n"+"\n".join(f"{k}   {v}" for k,v in job.fields.items() if k!="Origin")
        elif job.kind!="Gmail" and not job.url:
            preview+="\n\nThe URL above shows what will be shared on opening. Check these details on the site.\n"+"\n".join(
                f"{k}   {job.fields[k]}" for k in KINDS[job.kind] if job.fields.get(k))
        choices=[MANAGED]
        if can_handoff(options):
            preview+="\n\nMy browser opens this address in your default profile. You continue manually. Lumen cannot read or control that tab."
            choices.append(NORMAL)
            if options["regular_first"]:
                choices.reverse()
        if job.kind!="Gmail" and options["computer"] and "read" not in options["muted"]:
            choices.insert(0,LIVE)
            preview="Existing Chrome uses a dedicated window in your running profile. Review the listing addresses next.\n\n"+preview
        choice=review(preview,choices)
        if choice==LIVE:
            status,result=run_existing(job,options,gate,review,log,engine)
            log(result)
            return
        if choice==NORMAL:
            open_regular(url,options,gate)
        page=new_tab(engine,options,gate,session)
        gate.check()
        try:
            response=page.goto(url,wait_until="domcontentloaded",timeout=25000)
        except BrowserError:
            if can_handoff(options) and review("Page loading failed. Open the initial URL manually in your default browser?\n"+url,["Stop",NORMAL])==NORMAL:
                open_regular(url,options,gate)
            raise StopJob("The initial page did not load. No form was submitted.")
        if not response:
            raise StopJob("No website response was verified.")
        resolve_access(page,response.status,url,options,gate,review)
        log("Opened "+page_origin(page,options))
        if job.kind=="Movie":
            from movies import run_movie
            status,result=run_movie(page,job,options,gate,review,log,engine)
        else:
            fn=gmail_task if job.kind=="Gmail" else booking_task
            status,result=fn(page,job,options,gate,review,log)
        log(result)
    except Cancelled:
        status="Stopped"
        log("Control returned. Check drafts, Sent or the provider before repeating an action.")
    except ManualHandoff as e:
        status="Manual handoff"
        log(str(e))
        if job.kind=="Gmail":
            try:
                review("Your local draft is below. Copy it into Gmail only after checking the sending account. Lumen will not send it.\n\n"+job.preview(),["Done"])
            except Cancelled:
                pass
    except (ValueError,PermissionError,StopJob,AccessIssue,ChromeError) as e:
        log(str(e))
    except BrowserError:
        log("BookMyShow did not finish loading a verified step. Check the open tab. No seats selected." if job.kind=="Movie" else "Could not verify the browser step. Check the open page and your Sent or booking history before retrying.")
    finally:
        if options["history"]:
            engine.store.save("history",dict(task=label,plan=None,status=status,thread=thread,
                log=[status+" · Details omitted for privacy."],date=time.strftime("%d %b %Y  %H:%M")))
        engine.emit("done",(status,None))

