from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from browser_access import (NORMAL,AccessIssue,ManualHandoff,open_regular,
                            resolve_access,same_endpoint,classify)
from browser_tasks import new_tab,run_job,BrowserJob
from engine import Engine,Gate,Cancelled
from preferences import DEFAULTS,persist
from playwright.sync_api import sync_playwright


class AccessTests(unittest.TestCase):
    def test_redirect_boundaries(self):
        url="https://example.org/a?x=1"
        self.assertTrue(same_endpoint(url,"https://example.org/a/?x=1"))
        for other in ["https://example.org/b?x=1","https://example.com/a?x=1","https://example.org/a?x=2"]:
            self.assertFalse(same_endpoint(url,other))
        with self.assertRaises(ValueError):
            same_endpoint(url,"http://example.org/a?x=1")

    def test_errors_are_specific(self):
        self.assertIsNone(classify(200,"Blog","How to fix an access denied message"))
        self.assertTrue(classify(200,"Just a moment...","").can_resume)
        self.assertFalse(classify(200,"Couldn’t sign you in","").can_resume)
        self.assertFalse(classify(429,"","").can_open)
        self.assertIn("403",str(classify(403,"","")))

    def test_normal_browser_respects_cancel_and_settings(self):
        gate=Gate(None)
        url="https://example.org/"
        with patch("os.startfile") as launch:
            for option in ({"blocked_sites":["example.org"]},{"blocked_apps":["chrome.exe"]},{"browser":False},{"muted":["open"]}):
                with self.assertRaises(PermissionError):
                    open_regular(url,{**DEFAULTS,**option},gate)
            gate.stop.set()
            with self.assertRaises(Cancelled):
                open_regular(url,DEFAULTS,gate)
            launch.assert_not_called()

    def test_manual_browser_stops_following_actions(self):
        with TemporaryDirectory() as temp:
            events=[]
            engine=Engine(Path(temp),lambda *event:events.append(event))
            persist(engine.store,dict(DEFAULTS,regular_first=True))
            try:
                gate=Gate(lambda k,v:v[1].set())
                with patch("os.startfile") as launch,patch("engine.launch") as native:
                    engine.run("open https://example.org/\ncalculator",None,False,gate)
                    launch.assert_called_once_with("https://example.org/")
                    native.assert_not_called()
                    self.assertEqual(events[-1][1],("Manual handoff",None))
            finally:
                engine.close()

    def test_guided_handoff_no_submission_or_contact_details(self):
        with TemporaryDirectory() as temp:
            events=[]
            engine=Engine(Path(temp),lambda *event:events.append(event))
            job=BrowserJob("Train",{"From":"Mumbai","To":"Pune","Passengers":"1",
                              "Departure date":"2099-01-01","Name":"Private name"})
            def choose(k,v):
                self.assertEqual(k,"browser_review")
                self.assertIn(NORMAL,v[1])
                v[2].append(NORMAL)
            try:
                with patch("os.startfile") as launch,patch("browser_tasks.new_tab") as new:
                    run_job(engine,job,Gate(choose),"test")
                    launch.assert_called_once_with(job.validate())
                    new.assert_not_called()
                    self.assertEqual(events[-1][1][0],"Manual handoff")
                    self.assertNotIn("Private name",str(list(engine.store.items("history"))))
            finally:
                engine.close()


class ManagedTests(unittest.TestCase):
    def test_in_place_challenge_and_session_scope(self):
        with TemporaryDirectory() as td,sync_playwright() as pw:
            engine=Engine(Path(td),lambda *_:None)
            engine.browser=pw.chromium.launch()
            gate=Gate(None)
            try:
                key=("chat","Hotel","example.org")
                p=new_tab(engine,DEFAULTS,gate,key)
                requests=[]
                def fixture(route):
                    requests.append(route.request.url)
                    route.fulfill(status=200,content_type="text/html",body="<title>Security check</title>Verify you are human")
                p.route("**/*",fixture)
                url="https://example.org/"
                p.goto(url)
                def complete(msg,choices):
                    self.assertIn("Check again",choices)
                    p.set_content("<title>Hotel</title>Welcome")
                    return "Check again"
                resolve_access(p,200,url,DEFAULTS,gate,complete)
                self.assertEqual(requests,[url])
                with self.assertRaises(AccessIssue):
                    resolve_access(p,429,url,DEFAULTS,gate,lambda *_:self.fail("Unexpected retry"))
                t=new_tab(engine,DEFAULTS,gate,key)
                self.assertIs(t.context,p.context)
                self.assertIn(p,t._previous_tabs)
                self.assertIsNot(new_tab(engine,DEFAULTS,gate,("chat2",*key[1:])).context,p.context)
                self.assertIsNot(new_tab(engine,DEFAULTS,gate).context,p.context)
                engine.clear_session()
                self.assertFalse(engine.guided_contexts)
                self.assertTrue(p.is_closed())
            finally:
                engine.clear_session()
                engine.close()
