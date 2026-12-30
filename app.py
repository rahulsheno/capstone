import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import queue
import re

import threading
import pythoncom
from PySide6.QtCore import Qt, QTimer, QPoint, QEvent
from PySide6.QtGui import QShortcut, QKeySequence, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QWidget, QFrame, QVBoxLayout, QHBoxLayout, QPlainTextEdit,
    QStackedWidget, QListWidget, QLineEdit,
    QMenu, QInputDialog, QMessageBox, QTextEdit, QProgressBar, QScrollArea, QSizePolicy,QComboBox
)
from core import Store, LOCAL
from engine import Engine, Gate
from workspace import Workspace
from desktop_options import DesktopOptions
from preferences import load, persist
from visuals import ChatMenu, DeskMenu, label, button, icon, lumen_pixmap, lumen_icon
from browser_tasks import BrowserJob, KINDS, run_job, pump
from task_form import JobForm, intent, classify_intent
from chrome_overlay import Activity

HOME = Path(os.environ["LOCALAPPDATA"]) / "LumenDesk"
BLUE = "#176cf2"
CENTER = Qt.AlignCenter
NAMES = {"history":"History", "routine":"Routines", "memory":"Memory", "guide":"Command guide"}


def layout(parent=None, margin=0, space=8, horizontal=False):
    row = (QHBoxLayout if horizontal else QVBoxLayout)(parent)
    row.setContentsMargins(margin,margin,margin,margin)
    row.setSpacing(space)
    return row


def frame(name="card"):
    widget = QFrame()
    widget.setObjectName(name)
    return widget


def reader():
    box = QTextEdit()
    box.setReadOnly(True)
    box.setMinimumSize(50,45)
    return box


class Desk(DesktopOptions,Workspace,QWidget):
    takeover_key = 0x78  # F9
    def __init__(self, home=HOME):
        super().__init__()
        self.setWindowTitle("Lumen")
        self.setWindowIcon(lumen_icon(BLUE))
        self.setStyleSheet(Path(__file__).with_name("style.qss").read_text(encoding="utf-8-sig"))
        self.setMinimumSize(830,550)
        area = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1150,area.width()-50),min(770,area.height()-56))
        home.mkdir(parents=True, exist_ok=True)
        self.directory = home
        self.store = Store(home / "vault.db")
        self.events, self.jobs = queue.Queue(), queue.Queue()
        self.activity=Activity(self)
        self.gate = self.allow = self.plan = self.saved = None
        self.stream_bubble = None
        self.stream_text = ""
        self.prefs=load(self.store)
        self.voice_stop=None
        self.cloud=self.prefs["cloud"]
        self.hot_ready = threading.Event()
        threading.Thread(target=self.listen,daemon=True).start()
        self.hot_ready.wait()
        outer = layout(self,space=0,horizontal=True)


        self.build_rail(outer)
        self.build_sidebar(outer)
        self.build_files_sidebar(outer)
        self.pages = QStackedWidget()
        outer.addWidget(self.pages,1)
        self.chat = frame("chat")
        self.pages.addWidget(self.chat)
        column = layout(self.chat,0,0)
        header = frame("header")
        header.setFixedHeight(98)
        bar = layout(header,12,0,True)
        bar.addStretch()
        self.avatar = label("","avatar")
        self.avatar.setFixedSize(56,56)
        self.avatar.setAlignment(CENTER)
        self.avatar.setPixmap(lumen_pixmap(112, self.prefs["accent"]).scaled(56,56,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        bar.addWidget(self.avatar,0,Qt.AlignTop)
        bar.addStretch()
        self.badge = label("Lumen","brand")
        self.badge.setParent(header)
        self.badge.setFixedSize(66,30)
        self.badge.setAlignment(CENTER)
        self.header = header
        self.chats_btn=button("Chats",self.toggle_panel,"menu","plain")
        self.chats_btn.setParent(header)
        self.chats_btn.setGeometry(12,12,98,36)
        header.installEventFilter(self)
        column.addWidget(header)
        self.state = label("●   Ready","status")
        column.addWidget(self.state,0,CENTER)
        self.state.hide()
        self.progress = QProgressBar()
        self.progress.setFixedHeight(3)
        self.progress.setTextVisible(False)
        self.progress.hide()
        column.addWidget(self.progress)
        center = layout(horizontal=True)
        center.setContentsMargins(18,0,18,16)
        shell = QWidget()
        shell.setMaximumWidth(768)
        center.addWidget(shell)
        content = layout(shell,space=6)
        column.addLayout(center,1)
        self.welcome = QWidget()
        wbox = layout(self.welcome, 12, 10)
        wbox.setAlignment(CENTER)
        wtitle = label("How can I help?", "welcomeTitle")
        wtitle.setAlignment(CENTER)
        wbox.addWidget(wtitle)
        self.welcome_sub = label("", "welcomeSub")
        self.welcome_sub.setAlignment(CENTER)
        wbox.addWidget(self.welcome_sub)
        wbox.addSpacing(8)
        chips = layout(horizontal=True, space=8)
        chips.setAlignment(CENTER)
        for chip_label, sym, preset in [
            ("Web brief", "globe", "open https://example.com/\nsummarize\nnote $result"),
            ("Ask anything", "spark", "ask "),
            ("Find nearby", "search", "find the nearest "),
            ("Open folder", "folder", "folder downloads"),
        ]:
            cb = button(chip_label, lambda t=preset: self.fill(t), sym, "chip", "#c8cdd6", 15)
            chips.addWidget(cb)
        wbox.addLayout(chips)
        content.addWidget(self.welcome, 3)
        self.log = QScrollArea()
        self.log.setWidgetResizable(True)
        self.log.setFrameShape(QFrame.NoFrame)
        self.log.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        transcript = QWidget()
        self.messages = layout(transcript,4,12)
        self.messages.setAlignment(Qt.AlignTop)
        self.log.setWidget(transcript)
        scroll = self.log.verticalScrollBar()
        scroll.rangeChanged.connect(lambda _,end:scroll.setValue(end))
        content.addWidget(self.log,3)
        self.log.hide()
        self.review = frame("review")
        inner = layout(self.review,12)
        inner.addWidget(label("Approval required","section"))
        self.request = reader()
        inner.addWidget(self.request,1)
        self.pick=QComboBox()
        self.pick.setAccessibleName("Cinema and showtimes")
        self.pick.setMinimumContentsLength(22)
        self.pick.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.pick.hide()
        inner.addWidget(self.pick)
        self.review_actions = actions = layout(horizontal=True)
        self.job_choices=[]
        self.browser_job=False
        actions.addStretch()
        actions.addWidget(button("Deny",self.stop,"","plain"))
        self.accept = button("Approve once",self.approve,None,"primary")
        actions.addWidget(self.accept)
        inner.addLayout(actions)
        content.addWidget(self.review,2)
        self.review.hide()
        controls = layout(horizontal=True)
        self.edit = button("Edit task",self.edit_task,"edit","plain")
        self.savebtn = button("Save routine",self.save,"routine","plain")
        self.pausebtn = button("Pause",self.pause,"pause","plain")
        self.takeover = button("Stop task",self.stop,"stop","danger","#ffc9cb",14)
        self.takeover.setAccessibleName("Stop task")
        self.takeover.setToolTip("Stop task  ·  Ctrl + Alt + F9" if self.hot else "Stop task")
        for b in (self.edit,self.savebtn,self.pausebtn,self.takeover):
            controls.addWidget(b)
            b.hide()
        controls.addStretch()
        content.addLayout(controls)
        self.composer = frame("composer")

        box = layout(self.composer,0,5,True)
        box.setContentsMargins(12,11,12,11)
        self.add_btn = add = button("",self.templates,"new","tool",size=21)
        add.setToolTip("Insert a task")
        add.setAccessibleName("Insert a task")
        box.addWidget(add)
        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("Message")
        self.input.setFixedHeight(30)
        self.input.setTabChangesFocus(True)
        self.input.installEventFilter(self)
        box.addWidget(self.input,1)
        self.mic = mic = button("",self.dictation,"mic","tool",size=20)
        mic.setToolTip("Dictation")
        mic.setAccessibleName("Dictation")
        box.addWidget(mic)
        self.send = button("",self.start,"up","send","white",19)
        self.send.setFixedSize(32,32)
        self.send.setAccessibleName("Send")
        self.send.setToolTip("Send  ·  Enter")
        self.send.hide()
        box.addWidget(self.send)
        self.stop_btn = button("",self.stop,"stop","stopTask","white",14)
        self.stop_btn.setFixedSize(32,32)
        self.stop_btn.setAccessibleName("Stop task")
        self.stop_btn.setToolTip("Stop task  ·  Ctrl + Alt + F9" if self.hot else "Stop task")
        self.stop_btn.hide()
        box.addWidget(self.stop_btn)
        self.input.textChanged.connect(self.changed)
        content.addWidget(self.composer)
        self.build_workspace()
        self.build_library()
        self.refresh()
        self.open_chat("main")
        self.initialize_options()
        self.shortcuts = []
        for key,fn in [("Ctrl+Return",self.start),("Ctrl+Enter",self.start),("Ctrl+N",self.new),("Ctrl+B",self.toggle_panel),
                       ("Ctrl+K",self.focus_search),("Ctrl+J",self.back),("Ctrl+/",self.shortcuts_menu),
                       ("Ctrl+,",self.settings),("Ctrl+.",self.toggle_panel),("Shift+Esc",self.back)]:
            hot = QShortcut(QKeySequence(key),self)
            hot.activated.connect(fn)
            self.shortcuts.append(hot)
        threading.Thread(target=self.worker,args=(home,),daemon=True).start()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.timer.start(35)
        self.sched_timer = QTimer(self)
        self.sched_timer.timeout.connect(self.check_schedules)
        self.sched_timer.start(30000)


    samples = [
        ("Web brief","Summarize a page and save a note","globe","open https://example.com/\nsummarize\nnote $result"),
        ("Desktop tools","Open Downloads and Calculator","desktop","folder downloads\ncalculator"),
        ("Ask locally","Get an answer from the local model","spark","ask "),
        ("Recall memory","Review your saved preferences","memory","recall"),
    ]


    def eventFilter(self,obj,event):
        if hasattr(self,"input") and self.voice_event(obj,event):
            return True
        if obj is getattr(self,"files_page",None) and event.type()==QEvent.Resize:
            compact=obj.width()<710
            inset=18 if compact else 64
            obj.layout().setContentsMargins(inset,40,inset,30)
            self.file_title.setStyleSheet("font-size:24px" if compact else "")
        if obj is getattr(self,"header",None) and event.type()==QEvent.Resize:
            self.badge.move((obj.width()-self.badge.width())//2,64)

        if obj is getattr(self,"input",None) and event.type()==QEvent.KeyPress:
            if event.key() in (Qt.Key_Return,Qt.Key_Enter) and not event.modifiers():
                self.start()
                return True
        return super().eventFilter(obj,event)

    def build_rail(self,outer):
        rail = frame("rail")
        rail.setFixedWidth(78)
        outer.addWidget(rail)
        stack = layout(rail,0,0)
        stack.setContentsMargins(0,12,0,9)
        self.mini = label("","mini")
        self.mini.setFixedSize(48,48)
        self.mini.setAlignment(CENTER)
        self.mini.setPixmap(lumen_pixmap(96, self.prefs["accent"]).scaled(44,44,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        stack.addWidget(self.mini,0,CENTER)
        stack.addSpacing(25)
        self.nav = []
        for sym,title,callback in [
            ("talk","Chat",self.back),("search","Search",self.focus_search),
            ("goals","Goals",self.goals),("spaces","Library",self.files),
            ("addbox","Add Space",self.add_space),
            ("menu","Menu",self.menu)]:
            if sym=="spaces":
                stack.addSpacing(11)
                line=frame("rule")
                line.setFixedSize(28,1)
                stack.addWidget(line,0,CENTER)
                stack.addSpacing(4)
            if sym=="menu":
                stack.addStretch()
            if sym!="talk":
                stack.addSpacing(7)
            b=button("",callback,sym,"railButton","#f3f3f4",21)
            b.setFixedSize(38,38)
            b.setAccessibleName(title)
            b.setToolTip(title)
            b.setProperty("page",title)
            b.setCheckable(sym not in ("menu","addbox","search"))
            self.nav.append(b)
            stack.addWidget(b,0,CENTER)


    def build_sidebar(self,outer):
        self.sidebar=frame("sidebar")
        self.sidebar.setFixedWidth(240)
        outer.addWidget(self.sidebar)
        side=layout(self.sidebar,12,0)
        top=layout(horizontal=True,space=2)
        self.query=QLineEdit()
        self.query.setPlaceholderText("Search")
        self.query.addAction(icon("search","#adb0b5"),QLineEdit.LeadingPosition)
        self.query.setTextMargins(4,0,0,0)
        self.query.setClearButtonEnabled(True)
        self.query.setFixedHeight(36)
        self.query.textChanged.connect(self.refresh)
        top.addWidget(self.query,1)
        more=self.chat_more=button("",self.chat_menu,"more","chatMore","#adaeb1")
        more.setFixedSize(24,24)
        more.setAccessibleName("Chat panel options")
        top.addWidget(more)
        side.addLayout(top)
        side.addSpacing(12)
        self.main_chat = button("Main chat",lambda:self.open_chat("main"),None,"recent")
        self.main_chat.setCheckable(True)
        side.addWidget(self.main_chat)
        self.channel_title=label("Channels","category")
        self.channel=button("WhatsApp",lambda:self.settings("Messaging channels"),"wa","recent")
        side.addWidget(self.channel_title)
        side.addWidget(self.channel)
        row=layout(horizontal=True)
        row.addWidget(label("Side chats","category"),1)
        self.newbtn=button("",self.new,"new","tool","#a1a3a7",16)
        self.newbtn.setToolTip("New side chat")
        self.newbtn.setAccessibleName("New side chat")
        row.addWidget(self.newbtn)
        side.addLayout(row)
        area=QScrollArea()
        area.setFrameShape(QFrame.NoFrame)
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        items=QWidget()
        self.recent=layout(items,space=0)
        self.recent.setAlignment(Qt.AlignTop)
        area.setWidget(items)
        side.addWidget(area,1)

    def chat_menu(self):
        popup=ChatMenu(self)
        anchor=self.chat_more.mapToGlobal(QPoint(self.chat_more.width(),self.chat_more.height()+6))
        popup.exec(anchor-QPoint(popup.width(),0))
        popup.deleteLater()

    def pin_chat(self,checked):
        self.prefs["pin_chat"]=checked
        persist(self.store,self.prefs)
        self.show_panel(checked)

    def show_panel(self,visible):
        self.sidebar.setVisible(visible)
        self.chats_btn.setVisible(not visible)

    def toggle_panel(self):
        if self.pages.currentWidget()==self.files_page:
            self.files_side.setVisible(self.files_side.isHidden())
        else:
            self.show_panel(self.sidebar.isHidden())

    def menu(self):
        m=DeskMenu(self)
        m.exec(self.mapToGlobal(QPoint(82,self.height()-m.sizeHint().height()-6)))
        m.deleteLater()

    def report_issue(self):
        msg,ok=QInputDialog.getMultiLineText(self,"Report an issue",
            "What went wrong? This report stays on this PC and is included in data exports.")
        if ok and msg.strip():
            self.store.save("feedback",msg.strip())
            QMessageBox.information(self,"Report an issue","Saved locally. Nothing was sent.")

    def shortcuts_menu(self):
        QMessageBox.information(self,"Keyboard Shortcuts","Chat with Lumen\tCtrl+J\nSearch\t\tCtrl+K\nToggle sidebar\tCtrl+B\nNew chat\t\tCtrl+N\nSettings\t\tCtrl+,\nSend\t\tEnter\nNew line\t\tShift+Enter\nTake over\t\tCtrl+Alt+F9")

    def templates(self):
        menu = QMenu(self)
        menu.addAction(icon("talk"),"Email with Gmail",lambda:self.guided("Gmail"))
        menu.addAction(icon("globe"),"Browse in existing Chrome",lambda:self.guided("Chrome"))
        bookings=menu.addMenu(icon("globe"),"Book or reserve")
        for kind in ("Movie",*KINDS):
            bookings.addAction(kind,lambda checked=False,k=kind:self.guided(k))
        menu.addSeparator()
        for title,_,sym,task in self.samples:
            menu.addAction(icon(sym),title,lambda checked=False,t=task:self.fill(t))
        menu.exec(self.composer.mapToGlobal(QPoint(0,-menu.sizeHint().height())))
        menu.deleteLater()

    def build_library(self):
        self.library_page = QWidget()
        self.pages.addWidget(self.library_page)
        body = layout(self.library_page,18,12)
        head = layout(horizontal=True)
        self.library_title = label("","heading")
        head.addWidget(self.library_title)
        head.addStretch()
        head.addWidget(button("Back to task",self.back,"back","plain"))
        body.addLayout(head)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search saved entries")
        self.search.textChanged.connect(self.filter_rows)
        body.addWidget(self.search)
        card = frame()
        split = layout(card,10,10)
        self.entries = QListWidget()
        self.entries.currentRowChanged.connect(self.select)
        split.addWidget(self.entries,2)
        self.detail = reader()
        split.addWidget(self.detail,3)
        body.addWidget(card,1)
        row = layout(horizontal=True)
        self.remove = button("Remove",self.delete_entry,"trash","danger","#aa3732")
        self.load = button("Load task",self.load_entry,"back","primary","white")
        row.addWidget(self.remove)
        row.addStretch()
        row.addWidget(self.load)
        body.addLayout(row)


    def page(self,widget,title):
        if self.gate and widget!=self.chat:
            return
        for b in self.nav:
            b.setChecked(b.property("page")==title)
        self.pages.setCurrentWidget(widget)
        self.mini.setObjectName("mini")
        self.mini.style().unpolish(self.mini)
        self.mini.style().polish(self.mini)
        self.show_panel(widget==self.chat and self.prefs["pin_chat"])
        self.files_side.setVisible(widget==self.files_page)

    def library(self,kind):
        if self.gate:
            return
        self.kind = kind
        self.page(self.library_page,kind)
        self.library_title.setText(NAMES[kind])
        guide = kind=="guide"
        self.search.setVisible(not guide)
        self.entries.setVisible(not guide)
        self.remove.setVisible(not guide)
        self.load.setVisible(kind in ("history","routine"))
        self.search.clear()
        if guide:
            self.detail.setPlainText(HELP)
            return
        self.rows = list(self.store.items(kind))
        self.filter_rows()

    def filter_rows(self):
        if self.kind=="guide":
            return
        term = self.search.text().casefold()
        self.entries.clear()
        self.filtered = []
        for key,item in self.rows:
            title = item if self.kind=="memory" else item["name"] if self.kind=="routine" else item["task"]
            if term in title.casefold():
                self.filtered.append((key,item))
                self.entries.addItem(title.splitlines()[0])
        self.entries.setCurrentRow(0)
        self.select(self.entries.currentRow())

    def select(self,i):
        self.remove.setEnabled(i>=0)
        self.load.setEnabled(i>=0)
        if i<0:
            text = "No matching entries." if self.search.text() else "No saved entries yet."
        else:
            item = self.filtered[i][1]
            if self.kind=="history":
                text = item["date"]+"   ·   "+item["status"]+"\n\n"+item["task"]+"\n\n"+"\n\n".join(item["log"])
            elif self.kind=="routine":
                text = item["name"]+"\n\n"+"\n".join(f"{op} {arg}" for op,arg in item["plan"])
            else:
                text = item
        self.detail.setPlainText(text)

    def load_entry(self):
        item = self.filtered[self.entries.currentRow()][1]
        self.fill(item["task"],item["plan"] if self.kind=="routine" else None)

    def delete_entry(self):
        if QMessageBox.question(self,"Remove entry","Delete this local entry?",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            self.store.remove(self.filtered[self.entries.currentRow()][0])
            self.library(self.kind)
            self.refresh()

    def back(self):
        if self.gate:
            return
        self.page(self.chat,"Chat")
        self.input.setFocus()

    def changed(self):
        self.send.setVisible(bool(self.input.toPlainText().strip()))
        self.input.setFixedHeight(min(124,max(30,int(self.input.document().size().height()*21)+9)))
        self.saved = None

    def fill(self, task, plan=None):
        if self.gate:
            return
        self.input.setPlainText(task)
        self.input.moveCursor(QTextCursor.End)
        self.saved = plan
        self.back()

    def edit_task(self):
        self.fill(self.task,self.original_plan)

    def sync_welcome(self):
        if not hasattr(self, "welcome"):
            return
        empty = self.messages.count() == 0
        self.welcome.setVisible(empty)
        self.log.setVisible(not empty)
        if empty:
            if self.prefs.get("cloud") and self.prefs.get("cloud_provider", "Gemini API") in ("Gemini API", "NVIDIA NIM", "TokenRouter", "OpenRouter", "AMD Token Lab", "Freepi"):
                eng = f"{self.prefs.get('cloud_provider', 'Gemini API')} · {self.prefs.get('cloud_model', '')}"
            elif self.prefs.get("local_ai"):
                eng = f"Local Ollama · {self.prefs.get('local_model', '')}"
            else:
                eng = "Explicit commands only"
            mode = "Adaptive Agent" if self.prefs.get("agent_mode") else "Planner"
            self.welcome_sub.setText(f"{eng}   ·   {mode}")

    def write(self,msg,user=False):
        row = QWidget()
        line = layout(row,0,0,True)
        if user:
            line.addSpacing(45)
            line.addStretch()
        name = "outgoing" if user else "incoming"
        if not user and msg.startswith(("Step ","Approved once","Saved routine")):
            name = "event"
        bubble = label(msg,name)
        bubble.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        bubble.setWordWrap(True)
        bubble.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Minimum)
        line.addWidget(bubble)
        if not user:
            line.addSpacing(24)
        self.messages.addWidget(row)
        self.sync_welcome()

    def guided(self,kind,source=""):
        if self.gate or self.voice_stop:
            return
        form=JobForm(self,kind,source)
        if not form.exec():
            form.deleteLater()
            return
        job=form.job
        if job.kind=="Movie" and form.remember.isChecked():
            self.prefs["cinema_origin"]=[job.fields["City"],job.fields["Origin"]]
            persist(self.store,self.prefs)
        form.deleteLater()
        self.browser_job=True
        self.task=job.kind if job.kind in ("Gmail","Chrome") else job.kind+" booking"
        self.before_job=None if source else (self.input.toPlainText(),self.saved)
        self.original_plan=None
        self.plan=None
        self.gate=Gate(lambda k,v:self.events.put((k,v)))
        self.running(True)
        self.progress.hide()
        self.write(self.task,True)
        if job.kind=="Movie":
            self.write("Find the film  →  Check the format  →  Read showtimes  →  Compare cinemas\nYou choose the seats and handle checkout.")
        self.state.setText("●   Preparing browser")
        self.jobs.put((job,self.gate,self.thread_id))

    def start(self):
        if self.voice_stop or self.gate or self.pages.currentWidget()!=self.chat:
            return
        task = self.input.toPlainText().strip()
        if not task:
            self.input.setFocus()
            return
        kind=classify_intent(task, self.prefs) if (self.saved is None and not self.prefs.get("agent_mode")) else None
        if kind:
            self.guided(kind,task)
            return
        self.task = task
        self.gate = Gate(lambda k,v:self.events.put((k,v)))
        self.page(self.chat,"Chat")
        self.running(True)
        self.state.setText("●   Running")
        self.progress.hide()
        self.original_plan = self.saved
        self.write(task,True)
        self.jobs.put((task,self.saved,self.cloud,self.gate,self.thread_id))

    def running(self,busy):
        self.power()
        for b in self.nav:
            b.setEnabled(not busy)
        self.state.show()
        self.sidebar.setEnabled(not busy)

        self.newbtn.setEnabled(not busy)
        self.recent.setEnabled(not busy)
        self.add_btn.setEnabled(not busy)
        self.mic.setVisible(not busy)
        self.input.setReadOnly(busy)
        self.input.setPlaceholderText("Task running…" if busy else "Message")
        self.send.setVisible(not busy and bool(self.input.toPlainText().strip()))
        self.stop_btn.setVisible(busy)
        self.stop_btn.setEnabled(busy)

        self.takeover.setVisible(busy)
        self.takeover.setEnabled(busy)
        self.pausebtn.setVisible(busy)
        self.pausebtn.setEnabled(True)
        self.pausebtn.setText("  Pause")
        self.pausebtn.setIcon(icon("pause"))
        self.edit.setVisible(not busy and not self.browser_job)
        self.savebtn.setVisible(not busy and bool(self.plan))

    def clear_review(self):
        self.allow = None
        self.pick.hide()
        self.pick.clear()
        for b in self.job_choices:
            b.hide()
            b.deleteLater()
        self.job_choices.clear()
        self.accept.show()
        self.review.hide()
        self.request.clear()

    def browser_choice(self,choice,answer):
        if not self.gate or self.gate.stop.is_set() or self.gate.pause.is_set() or answer:
            return
        answer.append((choice,self.pick.currentIndex()) if self.pick.count() else choice)
        self.write("Approved once · "+choice)
        self.clear_review()
        self.state.setText("●   Running")

    def approve(self):
        if self.allow and self.gate and not self.gate.pause.is_set() and not self.gate.stop.is_set():
            self.write("Approved once · "+self.request.toPlainText().splitlines()[0])
            self.allow.set()
            self.clear_review()
            self.state.setText("●   Running")

    def stop(self):
        if self.gate:
            self.gate.stop.set()
            self.clear_review()
            self.state.setText("●   Stopping")
            self.pausebtn.setEnabled(False)
            self.takeover.setEnabled(False)
            self.stop_btn.setEnabled(False)
            self.write("Stop requested. No further steps will start.")

    def pause(self):
        if self.gate:
            paused = self.gate.pause
            if paused.is_set():
                paused.clear()
                self.pausebtn.setText("  Pause")
                self.pausebtn.setIcon(icon("pause"))
                self.state.setText("●   Review" if self.allow or self.job_choices else "●   Running")
            else:
                paused.set()
                self.pausebtn.setText("  Resume")
                self.pausebtn.setIcon(icon("play"))
                self.state.setText("●   Paused")
            self.accept.setEnabled(not paused.is_set())
            for b in self.job_choices:
                b.setEnabled(not paused.is_set())

    def poll(self):
        while not self.events.empty():
            kind,value = self.events.get()
            if kind=="chrome_live" and self.gate and not self.gate.stop.is_set():
                self.activity.show_task(*value)
            elif kind=="chrome_end":
                self.activity.finish()
            elif kind=="speech":
                self.voice_received=True
                self.input.insertPlainText(value+" ")
            elif kind=="voice_done":
                self.finish_voice(value)
            elif kind=="stream_start":
                self.stream_text=""
                self.write("")
                row=self.messages.itemAt(self.messages.count()-1).widget()
                self.stream_bubble=row.findChild(type(self.state))
            elif kind=="stream_chunk":
                self.stream_text+=value
                if self.stream_bubble is not None:
                    self.stream_bubble.setText(self.stream_text)
            elif kind=="stream_end":
                if self.stream_bubble is not None:
                    row=self.stream_bubble.parentWidget()
                    self.stream_bubble=None
                    if row is not None:
                        row.hide()
                        row.deleteLater()
                self.stream_text=""
            elif kind=="session_error":
                QMessageBox.warning(self,"Browser",value)
            elif kind=="log":
                step = re.match(r"Step (\d+) of (\d+)   /   ",value)
                if step:
                    self.progress.setRange(0,int(step[2]))
                    self.progress.setValue(int(step[1])-1)
                    self.progress.show()
                elif value.startswith(("Verified\n","Model output ·")):
                    self.progress.setValue(self.progress.value()+1)
                self.write(value)
            elif kind=="stop" and self.gate is value:
                self.stop()
            elif kind=="browser_review" and self.gate and not self.gate.stop.is_set():
                message,choices,answer,items=value
                self.clear_review()
                if items:
                    self.pick.addItems(items)
                    self.pick.show()
                self.request.setPlainText(message)
                self.accept.hide()
                for choice in reversed(choices):
                    b=button(choice,lambda c=choice,a=answer:self.browser_choice(c,a),None,
                             "primary" if choice==choices[0] else "plain")
                    self.review_actions.addWidget(b)
                    self.job_choices.insert(0,b)
                    b.setEnabled(not self.gate.pause.is_set())
                self.review.show()
                self.notify()
                if not self.gate.pause.is_set():
                    self.state.setText("●   Review")
            elif kind=="approval" and self.gate and not self.gate.stop.is_set():
                message,self.allow = value
                self.request.setPlainText(message)
                self.review.show()
                self.notify()
                self.accept.setEnabled(not self.gate.pause.is_set())
                if not self.gate.pause.is_set():
                    self.state.setText("●   Review")
            elif kind=="done":
                self.activity.finish()
                self.clear_review()
                status,self.plan = value
                if status in ("Complete","Showtimes ready"):
                    self.progress.setValue(self.progress.maximum())
                self.gate = None
                self.state.setText("●   "+status)
                self.input.clear()
                if self.browser_job and self.before_job:
                    self.input.setPlainText(self.before_job[0])
                    self.saved=self.before_job[1]
                    self.before_job=None
                self.running(False)
                self.browser_job=False
                self.notify()
                self.input.setFocus()
                self.refresh()

    def check_schedules(self):
        if self.gate or self.voice_stop or not self.isVisible():
            return
        from scheduler import due_schedules
        for _, item in due_schedules(self.store):
            self.write(f"Scheduled reminder · {item.get('label','Task')}\nClick Send to run: {item.get('task','')}")
            self.notify()

    def save(self):
        name,ok = QInputDialog.getText(self,"Save routine","Routine name")
        if ok and name.strip() and self.plan:
            self.store.save("routine",dict(name=name.strip(),task=self.task,plan=self.plan))
            self.write("Saved routine · "+name.strip())

    def closeEvent(self,event):
        self.activity.finish()
        if self.voice_stop:
            self.voice_stop.set()
            self.voice_received=False
        if self.prefs["floating"] and not self.quitting:
            self.stop()
            self.hide()
            rect=self.screen().availableGeometry()
            self.float_button.move(rect.right()-110,rect.bottom()-62)
            self.float_button.show()
            event.ignore()
            return
        self.power(True)
        if self.quick_id:
            ctypes.windll.user32.UnregisterHotKey(int(self.winId()),92)
        self.timer.stop()
        self.sched_timer.stop()
        self.stop()
        if self.hot:
            ctypes.windll.user32.PostThreadMessageW(self.listener_id,0x12,0,0)
        self.jobs.put(None)
        self.store.db.close()
        event.accept()
    def listen(self):
        # A dedicated queue keeps Qt and modal dialogs from consuming WM_HOTKEY.
        user = ctypes.windll.user32
        self.listener_id = ctypes.windll.kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        user.PeekMessageW(ctypes.byref(msg),None,0,0,0)
        self.hot = user.RegisterHotKey(None, 91, 0x4003, self.takeover_key)
        self.hot_ready.set()
        if self.hot:
            while user.GetMessageW(ctypes.byref(msg),None,0,0) > 0:
                gate = self.gate
                if msg.message == 0x312 and gate:
                    gate.stop.set()
                    self.events.put(("stop",gate))
            user.UnregisterHotKey(None,91)

    def worker(self, home):
        pythoncom.CoInitialize()
        engine = Engine(home, lambda k,v:self.events.put((k,v)))
        try:
            while True:
                try:
                    job=self.jobs.get(timeout=.1 if engine.browser else None)
                except queue.Empty:
                    pump(engine)
                    continue
                if job is None:
                    break
                if job=="clear":
                    try:
                        engine.clear_session()
                    except Exception as e:
                        self.events.put(("session_error",str(e)))
                    continue
                try:
                    if isinstance(job[0],BrowserJob):
                        run_job(engine,*job)
                    else:
                        engine.run(*job)
                except Exception as e:
                    self.events.put(("log", "Browser action unverified. Check the provider before retrying." if isinstance(job[0],BrowserJob) else str(e)))
                    self.events.put(("done", ("Storage error",None)))
        finally:
            engine.close()
            pythoncom.CoUninitialize()


HELP = """GUIDED BROWSER TASKS

Use + → Email with Gmail or Book or reserve.
You can also type a request such as “Book a train from Pune to Mumbai” or “Draft an email to guest@example.org”. For drafts, open Gmail in your default browser, verify the account, and copy the fields or review a prefilled link. Booking tasks use an isolated browser. Return to Lumen for each approval. Sign in directly on the provider website. Never put passwords or payment details into Lumen.

COMMANDS    /    One per line, up to eight

open https://example.com/
find Example Domain
link More information
read
summarize
search Windows keyboard shortcuts
folder downloads
calculator
focus Exact window title
minimize Exact window title
ask Explain what a compiler does
note Write a project outline
note $result
remember I prefer short reports
personal How should I format a report?
recall
ui_inspect Notepad
ui_click Notepad || File
ui_type Notepad || Text editor || Hello world
mcp_call {"server":"filesystem","tool":"list_directory","arguments":{"path":"."}}

Use $result in a note to copy the previous output.
Folders include desktop, downloads, documents and pictures.

Plain English requests use local Qwen. Review each proposed step. For exact control, use commands. Page text and model answers are never executed.

History includes inputs and results, encrypted for your Windows account. Avoid entering secrets. Notes are ordinary text files. Cloud ordering uses the Gemini API and sends action names only after approval. Browser pages use the network.

Take over stops further steps. An operation already sent may finish. The browser stays open until Lumen exits."""




if __name__=="__main__":
    app = QApplication([])
    app.setStyle("Fusion")
    desk = Desk()
    desk.update_titlebar()
    desk.showMaximized()
    app.exec()




