"""Chat threads, global search, library and goal tracking for Lumen."""
from datetime import datetime
from uuid import uuid4
from PySide6.QtCore import Qt, QSize, QTimer
from PySide6.QtGui import QShortcut, QKeySequence, QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QVBoxLayout, QWidget, QLineEdit, QScrollArea, QMenu,
    QDialog, QInputDialog, QCheckBox, QListWidget, QListWidgetItem, QMessageBox,
    QProgressBar, QSizePolicy, QApplication, QAbstractItemView
)
from preferences import allowed_path
from visuals import button, label, icon

CATEGORIES = {"Spaces":"globe","Documents":"doc","Images":"images",
              "Videos":"videos","Podcasts":"audio","System files":"folder"}
EXTENSIONS = {"Documents":"txt md doc docx xls xlsx ppt pptx csv pdf rtf",
              "Images":"png jpg jpeg webp bmp gif","Videos":"mp4 mov avi webm mkv",
              "Podcasts":"mp3 wav m4a ogg flac","System files":"json xml log zip"}
GOALS = {"Health":"heart","Relationships":"people","Finance":"money","Career":"brief",
         "Interests":"spark","Productivity":"desktop","Something else":"goals"}
MUTED = "#94979c"


def box(owner=None, horizontal=False, margin=0, gap=0):
    line=(QHBoxLayout if horizontal else QVBoxLayout)(owner)
    line.setContentsMargins(margin,margin,margin,margin)
    line.setSpacing(gap)
    return line


def clear(line):
    while line.count():
        item=line.takeAt(0)
        widget=item.widget()
        if widget:
            widget.hide()
            widget.deleteLater()
        elif item.layout():
            clear(item.layout())


def scroll(parent):
    area=QScrollArea()
    area.setFrameShape(QFrame.NoFrame)
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    canvas=QWidget()
    area.setWidget(canvas)
    parent.addWidget(area,1)
    line=box(canvas)
    line.setAlignment(Qt.AlignTop)
    return line


def age(stamp):
    try:
        elapsed=max(0,(datetime.now()-datetime.strptime(stamp,"%d %b %Y  %H:%M")).total_seconds())
    except ValueError:
        return stamp
    for n,suffix in ((86400,"d"),(3600,"h"),(60,"m")):
        if elapsed>=n:
            return f"{int(elapsed/n)}{suffix} ago"
    return "now"


class SearchOverlay(QDialog):
    def __init__(self,desk):
        super().__init__(desk,Qt.Dialog|Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("Search")
        self.setModal(True)
        self.resize(desk.size())
        self.move(desk.mapToGlobal(desk.rect().topLeft()))
        self.data=list(desk.search_items())
        shade=QFrame(self)
        shade.setGeometry(self.rect())
        shade.setObjectName("shade")
        outer=box(shade)
        card=QFrame()
        self.card=card
        card.setObjectName("searchCard")
        card.setFixedSize(min(512,self.width()-50),min(320,self.height()-48))
        outer.addWidget(card,0,Qt.AlignCenter)
        content=box(card,margin=12)
        self.query=QLineEdit()
        self.query.setObjectName("globalQuery")
        self.query.setPlaceholderText("Search")
        self.query.addAction(icon("search",MUTED),QLineEdit.LeadingPosition)
        self.query.setClearButtonEnabled(True)
        content.addWidget(self.query)
        self.caption=label("Recents","caption")
        content.addWidget(self.caption)
        self.results=QListWidget()
        self.results.setObjectName("matches")
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.results.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        content.addWidget(self.results,1)
        self.query.textChanged.connect(self.filter)
        self.query.returnPressed.connect(self.choose)
        self.results.itemClicked.connect(self.choose)
        self.results.itemActivated.connect(self.choose)
        for code,step in (("Down",1),("Up",-1)):
            key=QShortcut(QKeySequence(code),self.query)
            key.setContext(Qt.WidgetShortcut)
            key.activated.connect(lambda n=step:self.results.setCurrentRow(
                max(0,min(len(self.hits)-1,self.results.currentRow()+n))))
        self.filter("")
        self.query.setFocus()

    def mousePressEvent(self,event):
        if not self.card.geometry().contains(event.position().toPoint()):
            self.reject()

    def filter(self,term):
        term=term.strip().casefold()
        self.results.clear()
        self.hits=[]
        for title,detail,symbol,stamp,action in self.data:
            offset=detail.casefold().find(term)
            if term and term not in title.casefold() and offset<0:
                continue
            self.hits.append(action)
            snippet=" ".join(detail[max(0,offset-18):max(0,offset-18)+180].split())
            row=QWidget()
            row.setAttribute(Qt.WA_TransparentForMouseEvents)
            line=box(row,True,5,9)
            mark=label("","round")
            mark.setAlignment(Qt.AlignCenter)
            mark.setPixmap(icon(symbol,"white").pixmap(18,18))
            line.addWidget(mark)
            names=box()
            for text,style in ((title,"hitName"),(snippet,"hitDetail")):
                w=label("",style)
                w.setText(w.fontMetrics().elidedText(text,Qt.ElideRight,self.card.width()-160))
                names.addWidget(w)
            line.addLayout(names,1)
            line.addWidget(label(stamp,"hitDetail"))
            item=QListWidgetItem()
            item.setSizeHint(QSize(0,50))
            item.setData(Qt.AccessibleTextRole,title)
            self.results.addItem(item)
            self.results.setItemWidget(item,row)
        self.caption.setText(("Results" if term else "Recents") if self.hits else "No results")
        self.results.setCurrentRow(0)

    def choose(self,*_):
        i=self.results.currentRow()
        if i>=0 and self.isVisible():
            self.accept()
            self.hits[i]()


class Workspace:
    def build_files_sidebar(self,outer):
        self.files_side=QFrame()
        self.files_side.setObjectName("sidebar")
        self.files_side.setFixedWidth(240)
        outer.addWidget(self.files_side)
        side=box(self.files_side,margin=12)
        self.file_search=QLineEdit()
        self.file_search.setPlaceholderText("Search")
        self.file_search.addAction(icon("search",MUTED),QLineEdit.LeadingPosition)
        self.file_search.setClearButtonEnabled(True)
        self.file_search.setFixedHeight(36)
        self.file_search.textChanged.connect(self.render_files)
        side.addWidget(self.file_search)
        side.addSpacing(12)
        self.categories={}
        for title,sym in CATEGORIES.items():
            if title=="Spaces":
                side.addWidget(label("Files","category"))
            if title=="Images":
                side.addSpacing(36)
                side.addWidget(label("Media","category"))
            if title=="System files":
                side.addStretch()
            b=button(title,lambda t=title:self.files(t),sym,"recent",MUTED)
            b.setCheckable(True)
            self.categories[title]=b
            side.addWidget(b)

    def build_workspace(self):
        self.thread_id="main"
        self.drafts={}
        self.files_page=QWidget()
        self.pages.addWidget(self.files_page)
        canvas=box(self.files_page)
        self.files_page.installEventFilter(self)
        canvas.setContentsMargins(64,40,64,30)
        heading=box(horizontal=True,gap=10)
        self.file_title=label("Spaces","heading")
        self.file_title.setMinimumWidth(0)
        self.file_title.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        heading.addWidget(self.file_title,1)
        self.select_btn=button("Select",self.multi,None,"plain")
        self.sort_btn=button("",self.sort_menu,"sort","plain","#ffffff",20)
        self.sort_btn.setAccessibleName("Sort")
        self.sort_btn.setToolTip("Sort")
        self.sort_btn.setFixedSize(36,36)
        self.create_btn=button("Create a space",self.add_space,"new","primary","white")
        for btn in (self.select_btn,self.sort_btn,self.create_btn):
            heading.addWidget(btn)
        canvas.addLayout(heading)
        canvas.addSpacing(14)
        self.file_list=QListWidget()
        self.file_list.setObjectName("fileList")
        self.file_list.itemClicked.connect(self.file_click)
        self.file_list.itemActivated.connect(self.file_activate)
        self.file_list.itemSelectionChanged.connect(self.selection_changed)
        copy=QShortcut(QKeySequence.Copy,self.file_list)
        copy.setContext(Qt.WidgetShortcut)
        copy.activated.connect(self.copy_names)
        canvas.addWidget(self.file_list,1)
        self.empty=QWidget()
        empty=box(self.empty,gap=5)
        empty.setAlignment(Qt.AlignCenter)
        self.empty_icon=label("")
        empty.addWidget(self.empty_icon,0,Qt.AlignCenter)
        self.empty_text=label("","emptyText")
        empty.addWidget(self.empty_text,0,Qt.AlignCenter)
        canvas.addWidget(self.empty,1)
        self.summary=label("","small")
        canvas.addWidget(self.summary)
        self.category="Spaces"
        self.sorting="Newest first"
        self.selecting=False
        self.goal_page=QWidget()
        self.pages.addWidget(self.goal_page)
        wrap=box(self.goal_page,horizontal=True,margin=34)
        goal_content=QWidget()
        goal_content.setMaximumWidth(786)
        wrap.addWidget(goal_content)
        goal_body=box(goal_content)
        self.goal_rows=scroll(goal_body)
        self.goal_rows.setSpacing(8)

    def focus_search(self):
        if self.gate or self.voice_stop:
            return
        self.overlay=SearchOverlay(self)
        self.overlay.setAttribute(Qt.WA_DeleteOnClose)
        self.overlay.open()

    def history_groups(self):
        groups={}
        for key,item in self.store.items("history"):
            thread=item.get("thread",f"task-{key}")
            groups.setdefault(thread,[]).append(item)
        return groups

    def search_items(self):
        for thread,items in self.history_groups().items():
            title=self.chat_title(thread,items)
            for item in items:
                detail="\n".join([*reversed(item["log"]),item["task"]])
                yield title,detail,"talk",age(item["date"]),lambda t=thread,i=item:self.open_chat(t,i)
        for key,g in self.store.items("goal"):
            yield g["name"]," · ".join([g["category"],*g["steps"]]),"goals","Goal",lambda k=key:self.goals(k)
        for category,title,value in self.inventory():
            yield title,category,CATEGORIES[category],category,lambda c=category,t=title,v=value:self.open_file(c,t,v)

    def chat_title(self,thread,items):
        if thread=="main":
            return "Main chat"
        if thread.startswith("space-"):
            return self.space_names.get(thread,items[-1]["task"].splitlines()[0])
        return items[-1]["task"].splitlines()[0]

    def refresh(self):
        clear(self.recent)
        self.space_names={}
        for key,name in self.store.items("space"):
            thread=f"space-{key}"
            self.space_names[thread]=name
        self.main_chat.setChecked(self.thread_id=="main")
        term=self.query.text().strip().casefold()
        for thread,items in self.history_groups().items():
            if thread=="main" or thread.startswith("space-"):
                continue
            title=self.chat_title(thread,items)
            if term not in title.casefold():
                continue
            b=button("",lambda t=thread:self.open_chat(t),None,"recent")
            b.setCheckable(True)
            b.setChecked(thread==self.thread_id)
            b.setText(b.fontMetrics().elidedText(title,Qt.ElideRight,183).replace("&","&&"))
            self.recent.addWidget(b)

    def new(self):
        self.open_chat(uuid4().hex)

    def open_chat(self,thread,target=None):
        if self.gate or self.voice_stop:
            return
        self.drafts[self.thread_id]=(self.input.toPlainText(),self.saved)
        self.thread_id=thread
        self.fill(*self.drafts.get(thread,("",None)))
        clear(self.messages)
        self.progress.hide()
        self.edit.hide()
        self.savebtn.hide()
        self.state.hide()
        self.refresh()
        self.badge.setToolTip(self.space_names.get(thread,"Lumen"))
        if thread in self.space_names:
            bar = box(horizontal=True, gap=8)
            bar.addWidget(label(self.space_names[thread],"section"), 1)
            space_key = int(thread.split("-", 1)[1]) if thread.startswith("space-") and thread.split("-", 1)[1].isdigit() else None
            if space_key is not None:
                bar.addWidget(button("Open mini-app", lambda k=space_key, n=self.space_names[thread]: self.launch_space_app(k, n), "globe", "plain"))
            row_wrap = QWidget()
            row_wrap.setLayout(bar)
            self.messages.addWidget(row_wrap)
        anchor=None
        for item in reversed(self.history_groups().get(thread,[])):
            self.write(item["task"],True)
            if item==target:
                anchor=self.messages.itemAt(self.messages.count()-1).widget()
            for msg in item["log"]:
                self.write(msg)
        if anchor:
            QTimer.singleShot(50,anchor,lambda:self.log.ensureWidgetVisible(anchor))
        if hasattr(self, "sync_welcome"):
            self.sync_welcome()

    def inventory(self):
        for key,title in self.store.items("space"):
            yield "Spaces",title,key
        for path in self.directory.iterdir():
            if not allowed_path(self.prefs,path) or path.is_symlink() or not path.is_file():
                continue
            for category,extensions in EXTENSIONS.items():
                if path.suffix.lower()[1:] in extensions.split():
                    yield category,path.name,path
                    break

    def files(self,category="Spaces"):
        if self.gate or self.voice_stop:
            return
        self.page(self.files_page,"Library")
        self.category=category
        self.file_title.setText(category)
        self.create_btn.setVisible(category=="Spaces")
        for title,b in self.categories.items():
            b.setChecked(title==category)
            b.setIcon(icon(CATEGORIES[title],"white" if title==category else MUTED))
        self.selecting=False
        self.file_search.clear()
        self.render_files()

    def add_space(self):
        if self.gate or self.voice_stop:
            return
        title,ok=QInputDialog.getText(self,"Create a space","Space name")
        if ok and title.strip():
            key=self.store.save("space",title.strip())
            self.refresh()
            self.files()
            return key

    def launch_space_app(self, space_key, title):
        from spaces_app import get_space_app, generate_space_html, save_space_app, open_space_app
        existing = get_space_app(self.store, space_key)
        if existing and existing.get("html"):
            html = existing["html"]
        else:
            desc, ok = QInputDialog.getText(
                self, "Build Space Mini-App",
                f"What should '{title}' do? (blank = interactive tracker)"
            )
            if not ok:
                return
            html, _ = generate_space_html(title, desc.strip() or f"Interactive tracker for {title}", self.prefs)
            save_space_app(self.store, space_key, title, html)
        open_space_app(self, self.directory, space_key, title, html)

    def sort_menu(self):
        m=QMenu(self)
        for title in ("Newest first","Oldest first","Name"):
            a=m.addAction(title)
            a.setCheckable(True)
            a.setChecked(self.sorting==title)
        action=m.exec(self.sort_btn.mapToGlobal(self.sort_btn.rect().bottomLeft()))
        if action:
            self.sorting=action.text()
            self.render_files()
        m.deleteLater()

    def render_files(self):
        self.file_list.clear()
        term=self.file_search.text().casefold()
        self.visible_files=[x for x in self.inventory() if x[0]==self.category and term in x[1].casefold()]
        def order(row):
            value=row[2]
            if self.sorting=="Name":
                return row[1].casefold()
            return value if isinstance(value,int) else value.stat().st_mtime
        self.visible_files.sort(key=order,reverse=self.sorting=="Newest first")
        for category,title,value in self.visible_files:
            self.file_list.addItem(QListWidgetItem(icon(CATEGORIES[category]),title))
        self.empty.setVisible(not self.visible_files)
        self.file_list.setVisible(bool(self.visible_files))
        self.empty_icon.setPixmap(icon(CATEGORIES[self.category],MUTED).pixmap(28,28))
        self.empty_text.setText("No results" if term else f"No {self.category.lower()} yet")
        self.select_btn.setText("Done" if self.selecting else "Select")
        self.file_list.setSelectionMode(QAbstractItemView.MultiSelection if self.selecting else QAbstractItemView.SingleSelection)
        self.selection_changed()

    def multi(self):
        self.selecting=not self.selecting
        self.render_files()

    def selection_changed(self):
        self.summary.setVisible(self.selecting)
        if self.selecting:
            self.summary.setText(f"{len(self.file_list.selectedItems())} selected  ·  Ctrl+C to copy names")

    def copy_names(self):
        names=[item.text() for item in self.file_list.selectedItems()]
        if names:
            QApplication.clipboard().setText("\n".join(names))

    def file_click(self,item):
        if not self.selecting:
            self.file_activate(item)

    def file_activate(self,item):
        if not self.selecting and self.files_page.isVisible():
            self.open_file(*self.visible_files[self.file_list.row(item)])

    def open_file(self,category,title,value):
        if category=="Spaces":
            self.open_chat(f"space-{value}")
            return
        if not allowed_path(self.prefs,value) or not value.is_file() or value.is_symlink():
            self.files(category)
            return
        if QMessageBox.question(self,"Open file",f"Open {title} with the default Windows app?",
                                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(value))):
                QMessageBox.warning(self,"Open file","Windows could not open this file.")

    def goals(self,chosen=None):
        if self.gate or self.voice_stop:
            return
        self.page(self.goal_page,"Goals")
        clear(self.goal_rows)
        self.goal_rows.addWidget(label("Goals","heading"))
        self.goal_rows.addWidget(label("Create a plan and check off milestones as you go.","small"))
        goals=list(self.store.items("goal"))
        goals.sort(key=lambda entry:entry[0]!=chosen)
        for key,data in goals:
            self.goal_card(key,data)
        self.goal_rows.addSpacing(15)
        self.goal_rows.addWidget(label("Create a goal","section"))
        for title,symbol in GOALS.items():
            self.goal_rows.addWidget(button(title,lambda t=title:self.create_goal(t),symbol,"recent",MUTED,21))

    def create_goal(self,category):
        title,ok=QInputDialog.getText(self,"Create a goal",category+" goal")
        if not ok or not title.strip():
            return
        plan,ok=QInputDialog.getMultiLineText(self,"Milestones","One milestone per line")
        if ok:
            steps=[x.strip() for x in plan.splitlines() if x.strip()] or [title.strip()]
            key=self.store.save("goal",dict(name=title.strip(),category=category,steps=steps,done=[]))
            self.goals(key)

    def goal_card(self,key,data):
        card=QFrame()
        card.setObjectName("card")
        line=box(card,margin=16,gap=9)
        head=box(horizontal=True)
        title=label(data["name"],"section")
        title.setWordWrap(True)
        head.addWidget(title,1)
        count=label("","small")
        head.addWidget(count)
        line.addLayout(head)
        bar=QProgressBar()
        bar.setFixedHeight(5)
        bar.setTextVisible(False)
        bar.setMaximum(len(data["steps"]))
        line.addWidget(bar)
        def progress():
            bar.setValue(len(data["done"]))
            count.setText(f'{data["category"]}   ·   {bar.value()} / {bar.maximum()}')
        def toggle(index,checked):
            if checked:
                data["done"].append(index)
            else:
                data["done"].remove(index)
            self.store.update("goal",key,data)
            progress()
        progress()
        for i,text in enumerate(data["steps"]):
            check=QCheckBox(text.replace("&","&&"))
            check.setChecked(i in data["done"])
            check.toggled.connect(lambda yes,n=i:toggle(n,yes))
            line.addWidget(check)
        def remove():
            if QMessageBox.question(self,"Delete goal","Delete this goal and its milestones?",
                                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
                self.store.remove(key)
                self.goals()
        from scheduler import schedule_summary, save_schedule
        sched_text = schedule_summary(self.store, "goal", key)
        if sched_text:
            line.addWidget(label(sched_text, "small"))
        def schedule_goal():
            mins, ok = QInputDialog.getInt(
                self, "Schedule Goal Check",
                "Remind/prepare prompt every N minutes:",
                value=1440, minValue=1, maxValue=43200,
            )
            if ok:
                save_schedule(self.store, "goal", key, data["name"], "ask Review progress on goal: " + data["name"], mins)
                self.goals(key)
        row=box(horizontal=True, gap=6)
        row.addWidget(button("Plan with Lumen",lambda:self.fill("ask Help me plan this goal: "+data["name"]),"spark","plain"))
        row.addWidget(button("Schedule",schedule_goal,"clock" if False else "goals","plain"))
        row.addStretch()
        row.addWidget(button("Delete",remove,"trash","danger"))
        line.addLayout(row)
        self.goal_rows.addWidget(card)

