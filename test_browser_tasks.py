"""Offline browser exercises. Every request is fulfilled in memory."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from browser_tasks import (BrowserJob, KINDS, GMAIL, run_job, gmail_task, booking_task,
    StopJob, final_snapshot)
from engine import Gate,Engine,Cancelled
import preferences
from task_form import intent,JobForm,suggest

MAIL="""<button onclick="document.querySelector('section').hidden=false">Compose</button>
<section role="dialog" hidden>
 <input role="combobox" onkeydown="if(event.key==='Enter'){
 let el=document.createElement('span');el.setAttribute('email',this.value);el.textContent=this.value;
 this.after(el);this.value=''}">
 <input name="subjectbox"><div contenteditable="true" role="textbox"></div>
 <button onclick="this.parentElement.remove();document.querySelector('p').hidden=false">Send</button>
</section><p hidden>Message sent</p>"""

def email(send=True):
    return BrowserJob("Gmail",{"To":"guest@example.org","Subject":"A local test","Message":"Test message."},send=send)

def booking(kind):
    values={"Destination":"Pune","Check-in":"2099-12-01","Check-out":"2099-12-02","Guests":"2",
        "Restaurant or city":"Jaipur","Date":"2099-11-12","Time":"18:00","Party size":"2",
        "From":"Mumbai","To":"New Delhi","Departure date":"2099-09-14","Passengers":"2",
        "Return date":"2099-09-19","Location":"Hyderabad","Service":"Haircut"}
    fields={name:values[name] for name in KINDS[kind]}
    fields.update({"Name":"Sample Person","Email":"secret@example.org","Phone":"5555555555"})
    return BrowserJob(kind,fields,"https://provider.test/")

def form(job,extra=""):
    fields=""
    for key in job.fields:
        typ="date" if "date" in key.lower() or key.startswith("Check-") else "time" if key=="Time" else "text"
        fields+=f'<label>{key}<input type="{typ}"></label>'
    return f"""<form onsubmit="event.preventDefault();document.querySelector('p').hidden=false">
        {fields}{extra}<button>Confirm booking</button></form><p hidden>Booking confirmed</p>"""

class LocalReview:
    def __init__(self,hook=None):
        self.hook=hook
        self.actions=[]

    def __call__(self,message,choices):
        if len(self.actions)>6:
            raise AssertionError("Expected task did not finish")
        self.last=choices[0]
        self.actions.append(self.last)
        if self.hook:
            self.hook(self.last)
        return self.last


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw=sync_playwright().start()
        cls.browser=cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        self.page=self.browser.new_page(service_workers="block")
        self.addCleanup(self.page.close)
        self.page.set_default_timeout(1200)
        self.gate=Gate(lambda *_:None)
        self.options=dict(preferences.DEFAULTS)

    def site(self,url,html):
        self.page.unroute("**/*")
        self.page.route("**/*",lambda r:r.fulfill(status=200,content_type="text/html",body=html))
        self.page.goto(url)

    def mail(self,job,review):
        self.site(GMAIL,MAIL)
        return gmail_task(self.page,job,self.options,self.gate,review,lambda _:None)

    def test_email_sent_once_after_approval(self):
        review=LocalReview()
        self.assertEqual(self.mail(email(),review)[0],"Sent")
        self.assertEqual(review.actions,["Continue","Fill draft","Send email"])
        self.assertTrue(self.page.locator("p").is_visible())

    def test_draft_only(self):
        self.assertEqual(self.mail(email(False),LocalReview())[0],"Draft ready")

    def test_account_mismatch_stops_before_compose(self):
        job=email(False)
        job.fields["From"]="sender@example.org"
        job.validate()
        self.site(GMAIL,'<button aria-label="Google Account: Someone (other@example.org)"></button>'+MAIL)
        with self.assertRaisesRegex(StopJob,"requested Gmail account"):
            gmail_task(self.page,job,self.options,self.gate,LocalReview(),print)
        self.assertFalse(self.page.locator("section").is_visible())

    def test_train_pauses_for_station_choice(self):
        job=booking("Train")
        job.url=""
        self.site(job.validate(),'<input type="search" placeholder="Enter Origin"><input type="search" placeholder="Enter Destination">')
        review=LocalReview()
        result=booking_task(self.page,job,self.options,self.gate,review,lambda _:None)
        self.assertEqual(result[0],"Manual handoff")
        self.assertEqual(review.actions,["Inspect form","Enter text","Continue","Enter text","Continue"])
        self.assertEqual(self.page.locator("input").last.input_value(),"New Delhi")

    def test_blocked_success_response(self):
        job=booking("Hotel")
        self.site(job.url,"<title>Access Denied</title>"+form(job))
        with self.assertRaisesRegex(StopJob,"verification"):
            booking_task(self.page,job,self.options,self.gate,LocalReview(),print)
        self.assertEqual(self.page.locator("input").first.input_value(),"")
        self.assertFalse(self.page.locator("p").is_visible())

    def test_email_recipient_changed(self):
        def change(choice):
            if choice=="Send email":
                self.page.locator("span").evaluate("e=>e.setAttribute('email','wrong@example.org')")
        with self.assertRaises(StopJob):
            self.mail(email(),LocalReview(change))
        self.assertFalse(self.page.locator("p").is_visible())

    def test_takeover_before_send(self):
        def stop(choice):
            if choice=="Send email":
                self.gate.stop.set()
        with self.assertRaises(Cancelled):
            self.mail(email(),LocalReview(stop))
        self.assertFalse(self.page.locator("p").is_visible())

    def test_booking_categories(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                job=booking(kind)
                self.site(job.validate(),form(job))
                review=LocalReview()
                status,_=booking_task(self.page,job,self.options,self.gate,review,lambda _:None)
                self.assertEqual(status,"Confirmation seen")
                self.assertEqual(review.actions,["Inspect form","Fill fields","Confirm booking"])

    def test_payment_handoff(self):
        job=booking("Hotel")
        self.site(job.validate(),form(job,"Payment required"))
        self.assertIsNone(final_snapshot(self.page,job,self.options))

    def test_availability_search(self):
        job=booking("Flight")
        self.site(job.validate(),form(job).replace("Confirm booking","Search flights").replace("Booking confirmed","Flights found"))
        def review(message,choices):
            if self.page.locator("p").is_visible():
                return "Finish manually"
            return choices[0]
        status,_=booking_task(self.page,job,self.options,self.gate,review,lambda _:None)
        self.assertEqual(status,"Manual handoff")
        self.assertTrue(self.page.locator("p").is_visible())

    def test_booking_changed(self):
        job=booking("Train")
        self.site(job.validate(),form(job))
        def change(choice):
            if choice=="Confirm booking":
                self.page.get_by_label("From",exact=True).fill("Different city")
        with self.assertRaises(StopJob):
            booking_task(self.page,job,self.options,self.gate,LocalReview(change),lambda _:None)
        self.assertFalse(self.page.locator("p").is_visible())

    def test_empty_search_url_excludes_contacts(self):
        for kind in KINDS:
            job=booking(kind)
            job.url=""
            url=job.validate()
            for token in ("secret","Sample","55555"):
                self.assertNotIn(token,url)

    def test_blocked_and_denied(self):
        with tempfile.TemporaryDirectory() as temp:
            events=[]
            engine=Engine(Path(temp),lambda *evt:events.append(evt))
            def deny(*_):
                self.gate.stop.set()
            self.gate.emit=deny
            try:
                with patch("browser_tasks.new_tab") as new:
                    run_job(engine,email(),self.gate,"main")
                    self.assertEqual(events[-1][1][0],"Stopped")
                    self.gate.stop.clear()
                    preferences.persist(engine.store,dict(preferences.DEFAULTS,blocked_sites=["google.com"]))
                    run_job(engine,email(),self.gate,"main")
                    self.assertEqual(events[-1][1][0],"Unverified")
                    new.assert_not_called()
                self.assertNotIn("guest@",str(list(engine.store.items("history"))))
            finally:
                engine.close()


class FormTests(unittest.TestCase):
    def test_regular_browser_draft(self):
        from urllib.parse import parse_qs,urlsplit
        from PySide6.QtWidgets import QMessageBox
        app=QApplication.instance() or QApplication([])
        text="draft a email regarding i am sick to [guest@example.org](mailto:guest@example.org) from [sender@example.org](mailto:sender@example.org)"
        with patch("task_form.QDesktopServices.openUrl",return_value=True) as launch:
            dialog=JobForm(None,intent(text),text)
            self.assertEqual(dialog.fields["Subject"].text(),"Feeling unwell")
            self.assertIn("not feeling well",dialog.fields["Message"].toPlainText())
            with patch.object(QMessageBox,"exec",return_value=QMessageBox.Cancel):
                dialog.submit()
            launch.assert_not_called()
            self.assertFalse(dialog.job.send)
            dialog.open_mail()
            self.assertEqual(launch.call_args.args[0].toString(),"https://mail.google.com/mail/")
            dialog.fields["Message"].setPlainText("Hello,\n\nA & B + 50% #1? I’m unwell.")
            with patch.object(QMessageBox,"exec",return_value=QMessageBox.Yes):
                dialog.submit()
            self.assertEqual(launch.call_count,2)
            url=urlsplit(bytes(launch.call_args.args[0].toEncoded()).decode())
            self.assertEqual(url.hostname,"mail.google.com")
            self.assertEqual(parse_qs(url.query),dict(to=["guest@example.org"],authuser=["sender@example.org"],
                su=["Feeling unwell"],body=[dialog.fields["Message"].toPlainText()],view=["cm"],fs=["1"]))
            self.assertEqual(dialog.result(),0)
            dialog.close()

    def test_gmail_disabled_blocks_normal_browser(self):
        from PySide6.QtWidgets import QWidget
        app=QApplication.instance() or QApplication([])
        owner=QWidget()
        owner.prefs=dict(preferences.DEFAULTS,gmail=False)
        dialog=JobForm(owner,"Gmail")
        with patch("task_form.QDesktopServices.openUrl") as launch:
            dialog.open_mail()
            launch.assert_not_called()
        self.assertIn("disabled",dialog.error.text())
        dialog.close()

    def test_status_does_not_request_leave(self):
        request="i want you to draft a email regarding i am sick to guest@example.org from sender@example.org"
        with patch("task_form.infer") as model:
            draft=suggest("Gmail",request)
            self.assertIn("not feeling well",draft["Message"])
            self.assertNotIn("@",str(draft))
            model.assert_not_called()

    def test_draft_request_sender_and_recipient(self):
        app=QApplication.instance() or QApplication([])
        for route in ["to guest@example.org from sender@example.org","from sender@example.org to guest@example.org"]:
            request="i want you to draft a email regarding a meeting "+route
            self.assertEqual(intent(request),"Gmail")
            dialog=JobForm(None,"Gmail",request)
            self.assertEqual(dialog.fields["From"].text(),"sender@example.org")
            self.assertEqual(dialog.fields["To"].text(),"guest@example.org")
            self.assertFalse(dialog.send.isChecked())
            dialog.close()

    def test_local_suggestions_never_choose_recipient(self):
        with patch("task_form.infer",return_value='{"To":"wrong@example.org","Message":"hello","send":true}'):
            self.assertEqual(suggest("Gmail","email guest@example.org"),{"Message":"hello"})

    def test_intent_and_form(self):
        app=QApplication.instance() or QApplication([])
        self.assertEqual(intent("send an email to guest@example.org"),"Gmail")
        self.assertIsNone(intent("ask What is an email?"))
        for kind in KINDS:
            self.assertEqual(intent("Book a "+kind.lower()),kind)
            dialog=JobForm(None,kind)
            job=booking(kind)
            for k,v in job.fields.items():
                dialog.fields[k].setText(v)
            dialog.url.setText(job.url)
            dialog.submit()
            self.assertEqual(dialog.job,job)
            dialog.close()

    def test_bad_inputs(self):
        job=booking("Hotel")
        job.fields["Check-out"]=job.fields["Check-in"]
        with self.assertRaises(ValueError):
            job.validate()
        job=email()
        job.fields["To"]="a@example.org,b@example.org"
        with self.assertRaises(ValueError):
            job.validate()
