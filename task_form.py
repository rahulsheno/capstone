"""Structured browser task editor. Only a local user can start these jobs."""
import re
import threading
import json
from datetime import date
from urllib.parse import urlencode,quote
from PySide6.QtCore import QTimer,QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication,QDialog,QLineEdit,QPlainTextEdit,QComboBox,QFormLayout,QCheckBox,QScrollArea,QWidget,QMessageBox
from preferences import enforce,check_url,DEFAULTS
from workspace import box
from visuals import button,label
from browser_tasks import BrowserJob,KINDS,ADDRESS
from core import LOCAL,infer
import movies


def intent(text):
    text=re.sub(r"^\s*(?:i want you to|could you|would you)\s+","",text,flags=re.I)
    if re.match(r"^(?:chrome|(?:open|browse) in (?:my |existing )?chrome)\s+https://",text,re.I):
        return "Chrome"
    if re.match(r"^(?:note|remember|ask|personal|open https://|link|focus|minimize)\b",text,re.I):
        return None
    if re.match(r"^(?:please |can you )?(?:(?:send|write|compose|draft)\s+(?:me\s+)?(?:a[n]?\s+)?)?(?:e-?mail|gmail)\b",text,re.I):
        return "Gmail"
    if re.search(r"\bbook\s*my\s*show\b|\b(?:cinemas?|theat(?:er|re)s?|showtimes?|movie tickets?)\b",text,re.I) or re.search(r"\b(?:book|watch|see|tickets? for)\b.*\b(?:movie|film|avengers)\b",text,re.I):
        return "Movie"
    if not re.match(r"^(?:please |can you )?(?:book|booking|reserve|schedule|find|search for)\b",text,re.I):
        return None
    for name,pattern in [
        ("Train",r"train|rail|irctc"),("Flight",r"flight|plane|airline"),
        ("Restaurant",r"restaurant|table|lunch|dinner"),("Hotel",r"hotel|stay|room|accommodation"),
        ("Appointment",r"appointment|meeting|slot")]:
        if re.search(r"\b(?:"+pattern+r")s?\b",text,re.I):
            return name
    return "Appointment" if re.match(r"^(?:book|booking|reserve|schedule)\b",text,re.I) else None


def plain_addresses(text):
    return re.sub(r"\[("+ADDRESS.pattern+r")\]\(mailto:\1\)",r"\1",text,flags=re.I)


def status_note(request):
    request=re.sub(r"\b(?:to|from)\s*:?\s*(?:"+ADDRESS.pattern+r")","",request,flags=re.I).strip()
    if re.fullmatch(r"(?:.*?\be-?mail\s+)?(?:regarding|about|saying|to say|that)\s+"
                    r"i(?: am|'m|’m) (?:sick|unwell|not feeling well)[.!]?",request,re.I):
        return {"Subject":"Feeling unwell","Message":"Hello,\n\nI wanted to let you know that I’m not feeling well."}


def compose_url(job):
    if job.kind!="Gmail" or job.send:
        raise ValueError("Only unsent Gmail drafts can be opened here.")
    job.validate()
    f=job.fields
    params=dict(view="cm",fs="1",to=f["To"],su=f["Subject"],body=f["Message"])
    if f.get("From"):
        params["authuser"]=f["From"]
    url="https://mail.google.com/mail/?"+urlencode(params,quote_via=quote)
    if len(url)>2000:
        raise ValueError("This draft is too long for a browser link. Open Gmail and copy each field.")
    return url


def classify_intent(text, options=None):
    """Fast regex intent router with optional local LLM fallback for natural phrasing."""
    hit = intent(text)
    if hit:
        return hit
    if not options or not options.get("local_ai", True):
        return None
    if re.match(r"^(?:note|remember|ask|personal|open https://|search|link|find|read|summarize|folder|calculator|focus|minimize|recall|ui_inspect|ui_click|ui_type|mcp_call)\b", text.strip(), re.I):
        return None
    if len(text.strip()) < 8 or "http://" in text or "https://" in text:
        return None
    model = options.get("local_model", LOCAL) or LOCAL
    prompt = (
        "Classify if this user message is a guided browser task. "
        'Return JSON {"intent": one of ["Gmail","Movie","Hotel","Restaurant","Train","Flight","Appointment",null]}. '
        "Return null for general questions, commands, desktop tasks, or notes. Message:\n" + text
    )
    try:
        data = json.loads(infer(model, prompt, True))
        choice = data.get("intent") if isinstance(data, dict) else None
        if choice in ("Gmail", "Movie", *KINDS):
            return choice
    except Exception:
        pass
    return None


def suggest(kind,request,model=LOCAL):
    """Generate editable text only. Never accept addresses, URLs or actions from a model."""
    keys=("Subject","Message") if kind=="Gmail" else KINDS[kind]
    if kind=="Gmail":
        request=plain_addresses(request)
        note=status_note(request)
        if note:
            return note
        request=re.sub(r"\b(?:to|from)\s*:?\s*(?:"+ADDRESS.pattern+r")","",request,flags=re.I).strip()
    instruction=("Draft a concise plain text email in the requested language. Use only facts stated. "
                 "Do not invent names, events, absences, leave requests, promises, dates or reasons. "
                 "Start the message with Hello, then a short first-person note. No signature or placeholders."
                 if kind=="Gmail" else
                 "Extract only explicitly provided booking details. Use YYYY-MM-DD dates and HH:MM time. "
                 "Leave unknown values empty. Use strings for numbers.")
    context="" if kind=="Gmail" else f"Today is {date.today().isoformat()}. "
    prompt=(f"{context}{instruction} Return a single JSON object with only "
            f"the following exact keys: {json.dumps(keys)}. No tool use. User request:\n"+request)
    result=json.loads(infer(model,prompt,True))
    if not isinstance(result,dict):
        raise ValueError("Invalid model response")
    return {key: str(result[key]).strip() for key in keys
            if isinstance(result.get(key),(str,int)) and str(result[key]).strip()}


class JobForm(QDialog):
    def __init__(self,owner,kind,source=""):
        super().__init__(owner)
        self.source=plain_addresses(source)
        self.setWindowTitle("Browser task")
        self.resize(530,570)
        layout=box(self,margin=20,gap=12)
        top=box(horizontal=True,gap=8)
        self.heading=label("Browser task","section")
        top.addWidget(self.heading,1)
        self.kind=QComboBox()
        self.kind.addItems(["Gmail","Chrome","Movie",*KINDS])
        self.kind.setCurrentText(kind)
        self.kind.setAccessibleName("Task type")
        top.addWidget(self.kind)
        layout.addLayout(top)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.finish_suggestion)
        self.use_ai=button("Fill empty fields locally",self.suggestion,"spark","plain")
        self.use_ai.setVisible(bool(source and getattr(owner,"prefs",{}).get("local_ai",False)))
        layout.addWidget(self.use_ai)
        self.help=label("","small")
        self.help.setWordWrap(True)
        layout.addWidget(self.help)
        self.area=QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QScrollArea.NoFrame)
        layout.addWidget(self.area,1)
        self.error=label("","small")
        self.error.setWordWrap(True)
        layout.addWidget(self.error)
        row=box(horizontal=True,gap=8)
        row.addStretch()
        cancel=button("Cancel",self.reject)
        for b in (cancel,self.use_ai):
            b.setAutoDefault(False)
        row.addWidget(cancel)
        self.review=button("Review task",self.submit,None,"primary")
        self.review.setAutoDefault(False)
        row.addWidget(self.review)
        layout.addLayout(row)
        self.kind.currentTextChanged.connect(self.build)
        self.build(kind)

    def suggestion(self):
        kind=self.kind.currentText()
        source=self.source
        self.result=[]
        results=self.result
        model=getattr(self.parent(),"prefs",{}).get("local_model",LOCAL)
        def work():
            try:
                results.append(suggest(kind,source,model))
            except Exception:
                results.append(None)
        self.error.setText("Preparing suggestions on this PC…")
        self.kind.setEnabled(False)
        self.use_ai.setEnabled(False)
        self.review.setEnabled(False)
        self.timer.start(100)
        threading.Thread(target=work,daemon=True).start()

    def finish_suggestion(self):
        if not self.result:
            return
        self.timer.stop()
        self.kind.setEnabled(True)
        self.use_ai.setEnabled(True)
        self.review.setEnabled(True)
        filled=0
        for key,value in (self.result[0] or {}).items():
            field=self.fields[key]
            if key=="Message":
                if field.toPlainText().strip():
                    continue
                field.setPlainText(value)
            else:
                if field.text().strip():
                    continue
                field.setText(value)
            filled+=1
        self.error.setText("Review all suggestions before continuing." if filled else
                           "No suggestions filled. Enter details manually or check local Ollama.")

    def build(self,kind):
        self.error.clear()
        self.heading.setText("Find a screening" if kind=="Movie" else "Browser task")
        self.use_ai.setVisible(bool(kind not in ("Movie","Chrome") and self.source and getattr(self.parent(),"prefs",{}).get("local_ai",False)))
        self.review.setText("Review task")
        self.fields={}
        widget=QWidget()
        self.area.setWidget(widget)
        form=QFormLayout(widget)
        form.setVerticalSpacing(10)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        if self.source and kind!="Movie":
            title=label(self.source[:400],"small")
            title.setWordWrap(True)
            form.addRow("Request",title)
        if kind=="Chrome":
            self.heading.setText("Browse in Chrome")
            self.help.setText("Use a dedicated window in your running Chrome. Lumen can read and scroll to text in the approved page. No form submission.")
            self.url=QLineEdit()
            self.url.setPlaceholderText("https://…")
            self.fields["Find"]=QLineEdit()
            self.fields["Find"].setPlaceholderText("Optional text to bring into view")
            match=re.search(r"(https://\S+)(?:\s+(?:and )?find\s+(.+))?",self.source,re.I)
            if match:
                self.url.setText(match[1])
                self.fields["Find"].setText(match[2] or "")
            form.addRow("Address",self.url)
            form.addRow("Find",self.fields["Find"])
            return
        if kind=="Movie":
            self.movie_fields(form)
            return
        if kind=="Gmail":
            self.help.setText("Edit locally. Open Gmail in your usual browser and check the account first. Copy fields individually for privacy, or review a prefilled link. Nothing is sent automatically.")
            self.review.setText("Review draft")
            note=status_note(self.source) or {}
            for name in ("From","To","Subject","Message"):
                if name=="Message":
                    field=QPlainTextEdit()
                    field.setMinimumHeight(125)
                    field.setStyleSheet("border:1px solid #737373;border-radius:10px;padding:6px;")
                else:
                    field=QLineEdit()
                self.fields[name]=field
                field.setAccessibleName(name)
                if name in note:
                    if name=="Message":
                        field.setPlainText(note[name])
                    else:
                        field.setText(note[name])
                row=box(horizontal=True,gap=4)
                row.addWidget(field,1)
                copy=button("Copy",lambda k=name:self.copy_field(k),None,"plain")
                copy.setAutoDefault(False)
                copy.setAccessibleName("Copy "+name)
                row.addWidget(copy)
                form.addRow(name,row)
            self.fields["From"].setPlaceholderText("Optional Gmail account to verify")
            addresses=list(ADDRESS.finditer(self.source))
            for name in ("From","To"):
                hits=[a.group() for a in addresses if re.search(r"\b"+name+r"\s*:?\s*$",self.source[:a.start()],re.I)]
                if len(hits)==1:
                    self.fields[name].setText(hits[0])
            if len(addresses)==1 and not self.fields["From"].text():
                self.fields["To"].setText(addresses[0].group())
            for name in ("Subject","Message"):
                match=re.search(r"(?im)^"+name+r"\s*:\s*(.+)$",self.source)
                if match:
                    field=self.fields[name]
                    if name=="Message":
                        field.setPlainText(self.source[match.start(1):])
                    else:
                        field.setText(match.group(1))
            launch=button("Open Gmail in default browser",self.open_mail,None,"plain")
            launch.setAutoDefault(False)
            form.addRow(launch)
            self.send=QCheckBox("Use automated browser and offer to send after review")
            self.send.setChecked(bool(re.match(r"^(?:please |can you |i want you to )?send\b",self.source,re.I)))
            self.send.toggled.connect(lambda checked:self.review.setText("Review task" if checked else "Review draft"))
            if self.send.isChecked():
                self.review.setText("Review task")
            form.addRow(self.send)
            return
        default={"Hotel":"Booking.com (one room, adults)","Flight":"Google Flights (adults)","Train":"ixigo"}.get(kind,"Bing")
        self.help.setText(f"Enter a direct HTTPS booking link or leave it blank for {default}. Review dates and counts on the site. Contact fields stay local until approved.")
        self.url=QLineEdit()
        self.url.setPlaceholderText("https://…   (optional)")
        link=re.search(r"https://\S+",self.source)
        if link:
            self.url.setText(link.group())
        form.addRow("Provider page",self.url)
        dates=re.findall(r"\b\d{4}-\d\d-\d\d\b",self.source)
        route=re.search(r"\bfrom (.+?) to (.+?)(?= on | for | \d{4}-|$)",self.source,re.I)
        for key in (*KINDS[kind],"Name","Email","Phone"):
            field=QLineEdit()
            field.setAccessibleName(key)
            if key in ("Name","Email","Phone"):
                field.setPlaceholderText("Optional")
            elif key in ("Check-in","Check-out") or key.lower().endswith("date"):
                field.setPlaceholderText("YYYY-MM-DD"+("   (optional)" if key=="Return date" else ""))
                if dates:
                    field.setText(dates.pop(0))
            elif key=="Time":
                field.setPlaceholderText("HH:MM   (24 hour)")
                when=re.search(r"\b\d\d:\d\d\b",self.source)
                if when:
                    field.setText(when.group())
            elif key in ("Passengers","Party size","Guests"):
                number=re.search(r"\b(\d{1,2}) (?:passengers?|guests?|people|adults?)\b",self.source,re.I)
                field.setText(number.group(1) if number else ("" if self.source else "1"))
            elif route and key in ("From","To"):
                field.setText(route.group(1 if key=="From" else 2))
            self.fields[key]=field
            form.addRow(key,field)

    def movie_fields(self,form):
        self.help.setText("Compare BookMyShow listings by straight-line distance. Your starting point stays on this PC. You choose seats and pay.")
        self.review.setText("Review search")
        values=movies.parse_request(self.source)
        saved=getattr(self.parent(),"prefs",{}).get("cinema_origin")
        if saved and (not values["City"] or movies.city_slug(values["City"])==movies.city_slug(saved[0])):
            values["City"],values["Origin"]=saved
        for name in movies.KEYS:
            choices={"Language":movies.LANGUAGES,"Format":movies.FORMATS,"Tickets":list(map(str,range(1,11)))}.get(name)
            if choices:
                w=QComboBox()
                w.addItems(choices)
                w.setCurrentText(values[name])
            else:
                w=QLineEdit(values[name])
                w.setPlaceholderText({"City":"BookMyShow city","Movie":"Film title","Date":"YYYY-MM-DD","Origin":"Optional latitude, longitude"}[name])
            self.fields[name]=w
            w.setAccessibleName(name)
            if choices:
                if name=="Language":
                    selectors=box(horizontal=True,gap=8)
                col=box(gap=5)
                col.addWidget(label(name,"small"))
                col.addWidget(w)
                selectors.addLayout(col,1 if name=="Tickets" else 2)
                if name=="Tickets":
                    form.addRow(selectors)
            elif name=="Date":
                row=box(horizontal=True,gap=4)
                row.addWidget(w,1)
                for n,title in enumerate(("Today","Tomorrow")):
                    b=button(title,lambda i=n:self.fields["Date"].setText(str(movies.now().date()+movies.timedelta(days=i))),None,"plain")
                    b.setAutoDefault(False)
                    row.addWidget(b)
                form.addRow(name,row)
            else:
                form.addRow(name if name!="Origin" else "Start near",w)
        self.locate=button("Use Windows location once",self.locate_once,None,"plain")
        self.locate.setAutoDefault(False)
        form.addRow(self.locate)
        self.remember=QCheckBox("Remember this starting point on this PC")
        form.addRow(self.remember)
        if saved:
            clear=button("Forget saved location",self.forget_location,None,"plain")
            clear.setAutoDefault(False)
            form.addRow(clear)

    def forget_location(self):
        from preferences import persist
        owner=self.parent()
        owner.prefs.pop("cinema_origin",None)
        persist(owner.store,owner.prefs)
        self.fields["Origin"].clear()
        self.remember.setChecked(False)
        self.error.setText("Saved cinema location removed.")

    def locate_once(self):
        from winrt_location import locate
        self.locate.setEnabled(False)
        self.review.setEnabled(False)
        self.kind.setEnabled(False)
        self.error.setText("Waiting for Windows location permission…")
        results=[]
        def finish():
            if not results:
                QTimer.singleShot(150,self,finish)
                return
            self.locate.setEnabled(True)
            self.review.setEnabled(True)
            self.kind.setEnabled(True)
            if results[0] is None:
                self.error.setText("Windows location unavailable. Enter coordinates or continue with city listings.")
                return
            lat,lon,accuracy=results[0]
            self.fields["Origin"].setText(f"{lat:.4f},{lon:.4f}")
            if not self.fields["City"].text() and movies.distance((lat,lon),(12.97,77.59))<40:
                self.fields["City"].setText("Bengaluru")
            self.error.setText(f"Windows estimate ±{accuracy:.0f} m. Check the city and starting point.")
        locate(results)
        finish()

    def copy_field(self,key):
        field=self.fields[key]
        value=field.toPlainText() if key=="Message" else field.text()
        if value:
            QApplication.clipboard().setText(value)
            self.error.setText(key+" copied to the Windows clipboard.")

    def open_mail(self,job=None):
        try:
            prefs=getattr(self.parent(),"prefs",DEFAULTS)
            enforce(prefs,"open")
            if not prefs["gmail"]:
                raise PermissionError("Gmail is disabled in Browser settings.")
            url=compose_url(job) if job else "https://mail.google.com/mail/"
            check_url(prefs,url)
            check_url(prefs,"https://accounts.google.com/")
            if job:
                account=job.fields.get("From","your intended Gmail account")
                prompt=(f"Have you verified {account} in your default browser? Gmail may use a different active account. "
                        "The recipient, sender and message will be in the browser URL and may remain in history or sync. "
                        "Gmail may autosave this draft. For privacy, cancel and copy fields manually.\n\n"+job.preview())
                confirm=QMessageBox(QMessageBox.Question,"Open an unsent Gmail draft?",prompt,parent=self)
                from PySide6.QtCore import Qt
                confirm.setTextFormat(Qt.PlainText)
                confirm.setStandardButtons(QMessageBox.Yes|QMessageBox.Cancel)
                confirm.setDefaultButton(QMessageBox.Cancel)
                if confirm.exec()!=QMessageBox.Yes:
                    return
            if not QDesktopServices.openUrl(QUrl.fromEncoded(url.encode("ascii"))):
                raise ValueError("Could not open your default browser. Your draft is still here.")
            self.error.setText("Check the account and draft in Gmail. Saving is unverified. Nothing sent." if job else
                               "Sign in and verify the From account in Gmail, then return here.")
        except (ValueError,PermissionError) as exc:
            self.error.setText(str(exc))

    def submit(self):
        kind=self.kind.currentText()
        fields={k:(w.toPlainText() if k=="Message" else w.currentText() if isinstance(w,QComboBox) else w.text()).strip() for k,w in self.fields.items()}
        if kind=="Gmail" and not fields["From"]:
            del fields["From"]
        self.job=BrowserJob(kind,fields,"" if kind in ("Gmail","Movie") else self.url.text().strip(),
                            kind=="Gmail" and self.send.isChecked())
        try:
            self.job.validate()
        except ValueError as e:
            self.error.setText(str(e))
            return
        if kind=="Gmail" and not self.job.send:
            self.open_mail(self.job)
            return
        self.accept()
