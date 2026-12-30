"""Lumen settings. Only the user's explicit UI actions change stored preferences."""
import os
import platform
import re
import sys
from pathlib import Path
import win32com.client
from PySide6.QtCore import Qt,QPoint,QTimer
from PySide6.QtGui import QColor,QPainter
from PySide6.QtWidgets import (
    QDialog,QFrame,QWidget,QComboBox,QLineEdit,QFileDialog,QInputDialog,QMessageBox,
    QPushButton,QAbstractButton,QProgressBar,QApplication,QScrollArea
)
from workspace import box,clear,scroll
from visuals import label,button,icon
from core import ACTIONS,LOCAL,CLOUD,list_models
from preferences import persist,DEFAULTS,CLOUD_PROVIDERS,cloud_client_for,DATA,export_data,import_memory

TABS={"General":"settings","Browser":"globe","Connectors":"plug","Computer use":"desktop",
      "Memory files":"memory","File system access":"doc","Dictation":"mic","Wallet":"wallet","Secure store":"shield",
      "Permissions":"hand","Messaging channels":"talk","Devices":"devices","Data controls":"lock",
      "Help & support":"help","Legal info":"goals"}
SWATCHES=["#146ed9","#1892ff","#8250c8","#cb1472","#b85a0c","#477816","#846958","#586479"]


class Switch(QAbstractButton):
    def __init__(self,checked,accent):
        super().__init__()
        self.accent=accent
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(38,23)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(self.accent if self.isChecked() else "#696b6e"))
        p.drawRoundedRect(0,1,38,21,10,10)
        p.setBrush(QColor("white"))
        p.drawEllipse(19 if self.isChecked() else 2,3,17,17)


def confirm(parent,title,text):
    return QMessageBox.question(parent,title,text,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes


def startup_path():
    return Path(os.environ["APPDATA"])/"Microsoft/Windows/Start Menu/Programs/Startup/LumenDesk.lnk"


class Settings(QDialog):
    def __init__(self,desk,tab="General"):
        super().__init__(desk,Qt.FramelessWindowHint|Qt.Dialog)
        self.desk=desk
        self.store=desk.store
        self.p=desk.prefs
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("Settings")
        self.setModal(True)
        self.resize(desk.size())
        self.move(desk.mapToGlobal(QPoint(0,0)))
        shade=QFrame(self)
        shade.setGeometry(self.rect())
        shade.setObjectName("shade")
        root=box(shade)
        self.shell=QFrame()
        self.shell.setObjectName("preferences")
        self.shell.setFixedSize(min(800,desk.width()-24),min(576,desk.height()-44))
        root.addWidget(self.shell,0,Qt.AlignCenter)
        panel=box(self.shell,True,16,24)
        nav=QWidget()
        nav.setFixedWidth(208)
        panel.addWidget(nav)
        left=box(nav,gap=8)
        heading=label(" Settings","section")
        heading.setFixedHeight(36)
        left.addWidget(heading)
        self.buttons={}
        links=scroll(left)
        links.setSpacing(4)
        for name,symbol in TABS.items():
            b=button(name.replace("&","&&"),lambda t=name:self.show_page(t),symbol,"prefTab",size=16)
            b.setCheckable(True)
            links.addWidget(b)
            self.buttons[name]=b
        left.addWidget(button("Exit Lumen",self.exit_app,"back","prefTab",size=16))
        right=box(gap=8)
        panel.addLayout(right,1)
        top=box(horizontal=True)
        self.title=label("","section")
        top.addWidget(self.title,1)
        close=button("×",self.reject,None,"prefClose")
        close.setAccessibleName("Close settings")
        close.setFixedSize(28,28)
        top.addWidget(close)
        top.setContentsMargins(0,4,6,4)
        right.addLayout(top)
        self.content=scroll(right)
        self.content.setSpacing(12)
        self.content.setContentsMargins(0,0,7,8)
        self.show_page(tab)

    def mousePressEvent(self,e):
        if not self.shell.geometry().contains(e.position().toPoint()):
            self.reject()

    def exit_app(self):
        self.accept()
        self.desk.quitting=True
        self.desk.close()

    def show_page(self,name):
        self.title.setText(name)
        for key,b in self.buttons.items():
            b.setChecked(name==key)
        clear(self.content)
        self.group=None
        self.area=self.content.parentWidget().parentWidget().parentWidget()
        getattr(self,name.lower().replace(" & ","_").replace(" ","_"))()
        self.area.verticalScrollBar().setValue(0)

    def reload(self):
        pos=self.area.verticalScrollBar().value()
        self.show_page(self.title.text())
        QTimer.singleShot(0,self,lambda:self.area.verticalScrollBar().setValue(pos))

    def heading(self,text):
        self.content.addWidget(label(text,"prefHeading"))
        self.group=None

    def info(self,text):
        w=label(text,"prefInfo")
        w.setWordWrap(True)
        self.content.addWidget(w)
        self.group=None

    def row(self,title,detail="",control=None):
        if self.group is None:
            frame=QFrame()
            frame.setObjectName("prefGroup")
            self.content.addWidget(frame)
            self.group=box(frame,margin=4)
        else:
            sep=QFrame()
            sep.setFixedHeight(1)
            sep.setObjectName("prefLine")
            self.group.addWidget(sep)
        cell=QWidget()
        cell.setMinimumHeight(47)
        line=box(cell,True,gap=10)
        line.setContentsMargins(12,8,10,8)
        names=box(gap=2)
        for text,style in [(title,"prefName"),(detail,"prefInfo")]:
            if text:
                w=label(text,style)
                w.setWordWrap(True)
                names.addWidget(w)
        line.addLayout(names,1)
        if control is not None:
            control.setAccessibleName(title)
            line.addWidget(control)
        self.group.addWidget(cell)

    def action(self,name,caption,fn,detail="",danger=False):
        def execute():
            try:
                fn()
            except Exception as e:
                QMessageBox.warning(self,name,str(e)[:400])
        self.row(name,detail,button(caption,execute,None,"danger" if danger else "prefLink"))

    def set(self,key,value):
        old=self.p[key]
        self.p[key]=value
        if key == "cloud_provider":
            _, client = cloud_client_for(value)
            cur_m = str(self.p.get("cloud_model", ""))
            if value == "Gemini API" and "/" in cur_m:
                self.p["cloud_model"] = CLOUD
            elif value != "Gemini API" and ("/" not in cur_m or cur_m.startswith("gemini-") or old != value):
                self.p["cloud_model"] = client.DEFAULT_MODEL
        try:
            persist(self.store,self.p)
        except Exception:
            self.p[key]=old
            raise
        self.desk.apply_prefs()
        if key in ("files","blocked_folders"):
            self.desk.render_files()
        if key in ("browser","blocked_sites","blocked_apps","managed_browser","reuse_guided","persistent_profile","block_ads","gmail","bookings"):
            self.desk.jobs.put("clear")
        if key in ("mode","accent","quick","browser","local_ai","cloud","cloud_provider","agent_mode"):
            self.reload()

    def toggle(self,name,key,detail=""):
        switch=Switch(self.p[key],self.p["accent"])
        switch.toggled.connect(lambda value:self.set(key,value))
        self.row(name,detail,switch)

    def text_pref(self,name,key,detail=""):
        edit=QLineEdit(str(self.p.get(key,"")))
        edit.setMaximumWidth(210)
        edit.editingFinished.connect(lambda:self.set(key,edit.text().strip() or DEFAULTS[key]))
        self.row(name,detail,edit)

    def pick_installed_model(self):
        models=list_models()
        if not models:
            QMessageBox.information(self,"Ollama","No local Ollama models detected at 127.0.0.1:11434.")
            return
        choice,ok=QInputDialog.getItem(self,"Select local model","Installed models:",models,0,False)
        if ok and choice:
            self.set("local_model",choice)
            self.reload()

    def _cloud_client(self):
        return cloud_client_for(self.p.get("cloud_provider", "Gemini API"))

    def pick_cloud_model(self):
        provider, client = self._cloud_client()
        models = client.list_models(store=self.store)
        if not models:
            QMessageBox.information(self, provider, f"No {provider} models returned. Check your API key in Connectors.")
            return
        choice, ok = QInputDialog.getItem(self, f"Select {provider} model", "Available models:", models, 0, False)
        if ok and choice:
            self.set("cloud_model", choice)
            self.reload()

    def choice(self,name,key,options,detail=""):
        choice=QComboBox()
        choice.addItems(options)
        choice.setCurrentText(self.p[key])
        choice.setMaximumWidth(207)
        choice.currentTextChanged.connect(lambda value:self.set(key,value))
        self.row(name,detail,choice)

    def _ai_summary(self):
        use_local = bool(self.p.get("local_ai"))
        use_cloud = bool(self.p.get("cloud"))
        agent_on = bool(self.p.get("agent_mode"))
        if not use_local and not use_cloud:
            return "Off · Explicit commands only"
        provider, client = self._cloud_client()
        engine = (
            f"{provider} ({self.p.get('cloud_model', getattr(client, 'DEFAULT_MODEL', CLOUD))})"
            if use_cloud
            else f"Local Ollama ({self.p.get('local_model', LOCAL)})"
        )
        mode = "Adaptive Agent (tool-calling loop)" if agent_on else "Planner (one-shot steps)"
        extra = ""
        if use_cloud and not client.get_api_key(self.store):
            extra = " · API key missing"
        return f"Active: {engine} · {mode}{extra}"

    def general(self):
        provider, client = self._cloud_client()
        self.heading("AI Engine")
        self.row("Current mode", self._ai_summary())
        self.toggle("Use local model (Ollama)","local_ai","Turn off to rely only on Cloud AI or explicit commands.")
        self.toggle("Use Cloud AI","cloud",f"Provider: {provider} · Key: {client.key_status(self.store)}.")
        if self.p.get("cloud"):
            self.choice("Cloud provider","cloud_provider",list(CLOUD_PROVIDERS),"Choose your cloud AI provider for tasks and Adaptive Agent.")
        agent_hint = (
            "Multi-step tool-calling loop with error recovery. Every action still asks approval."
            if (self.p.get("local_ai") or self.p.get("cloud"))
            else "Turn on Local model or Cloud AI above to use Adaptive Agent."
        )
        self.toggle("Adaptive Agent","agent_mode",agent_hint)
        self.toggle("Stream AI responses","streaming","Show replies live as tokens arrive.")
        if self.p.get("local_ai") or self.p.get("cloud"):
            self.heading("Models")
        if self.p.get("local_ai"):
            self.text_pref("Local model","local_model","Ollama model for offline planning, Q&A and summaries.")
            self.action("Detect Ollama models","Refresh",self.pick_installed_model,"Pick from models installed in local Ollama.")
            self.text_pref("Embedding model","embed_model","Ollama embedding model for RAG memory (falls back to keyword match).")
        if self.p.get("cloud"):
            self.text_pref(f"{provider} model","cloud_model",f"{provider} model ID for cloud requests and Adaptive Agent.")
            self.action(f"Detect {provider} models","Refresh",self.pick_cloud_model,f"Pick from {provider} models available with your API key.")
            self.choice("Thinking level","thinking_level",["Default","Off","Low","Medium","High"],"Lower levels speed up responses; Higher helps complex proofs where supported.")
            self.action(f"{provider} key","Manage",lambda:self.show_page("Connectors"),client.key_status(self.store))
        self.heading("Usage")
        total=self.store.db.execute("SELECT COUNT(*) FROM items WHERE kind='history'").fetchone()[0]
        size=(self.desk.directory/"vault.db").stat().st_size
        self.row(f"{total} saved tasks",f"{size/1024:.0f} KB in your local database")
        self.choice("Response language","language",["Automatic","English","Hindi","Kannada","Tamil","Telugu","Malayalam","Spanish","French","German","Japanese"])
        self.heading("Appearance")
        self.choice("Mode","mode",["Light","Dark","System"])
        colors=QWidget()
        line=box(colors,True,gap=6)
        for color in SWATCHES:
            b=button("✓" if color==self.p["accent"] else "",lambda c=color:self.set("accent",c))
            b.setFixedSize(24,24)
            b.setAccessibleName(color)
            b.setStyleSheet(f"background:{color};color:white;border-radius:12px;padding:0;")
            line.addWidget(b)
        self.row("Theme color",control=colors)
        self.heading("App behavior")
        self.action("Run on startup","Turn off" if startup_path().exists() else "Turn on",self.startup,"Open Lumen when you sign in to Windows.")
        self.toggle("Show floating button","floating","Keep a small launcher when the main window closes.")
        self.choice("Keep computer awake","awake",["Off","During tasks","While open"])
        self.heading("Shortcuts")
        self.choice("Quick Chat","quick",["Off","Ctrl+Alt+Space","Ctrl+Alt+J","Ctrl+Alt+L"],self.desk.quick_status)
        self.action("Keyboard shortcuts","View",self.desk.shortcuts_menu)
        self.heading("Notifications")
        self.toggle("Allow notifications","notifications","Flash the taskbar on approval requests and completion.")
        self.action("Windows notifications","Open Settings",lambda:os.startfile("ms-settings:notifications"))
        self.heading("About")
        self.row("Lumen 0.2","Local development build. Automatic updates are unavailable.")

    def startup(self):
        path=startup_path()
        if path.exists():
            if confirm(self,"Startup","Remove the LumenDesk startup shortcut?"):
                path.unlink()
        elif confirm(self,"Startup","Create a shortcut in your Windows Startup folder for Lumen?"):
            link=win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(path))
            link.TargetPath=str(Path(sys.executable).with_name("pythonw.exe"))
            link.Arguments='"'+str(Path(__file__).with_name("app.py").resolve())+'"'
            link.WorkingDirectory=str(Path(__file__).resolve().parent)
            link.Save()
        self.reload()

    def blocks(self,key,noun):
        def add():
            if key=="blocked_folders":
                value=QFileDialog.getExistingDirectory(self,"Block folder")
            elif key=="blocked_apps":
                path=QFileDialog.getOpenFileName(self,"Block an executable","","Applications (*.exe)")[0]
                value=Path(path).name.casefold() if path else ""
            else:
                value,ok=QInputDialog.getText(self,"Block website","Domain, including subdomains")
                if not ok:
                    return
                value=value.strip().lower().rstrip(".")
                if not re.fullmatch("[a-z0-9.-]+",value):
                    raise ValueError("Enter a domain such as example.com.")
            if value and value not in self.p[key]:
                self.set(key,[*self.p[key],value])
                self.reload()
        def remove(value):
            if confirm(self,"Remove block",f"Remove the block on {value}? Actions still need approval."):
                self.set(key,[x for x in self.p[key] if x!=value])
                self.reload()
        self.heading("Blocked "+noun+"s")
        self.action("Add "+noun,"Add",add)
        for value in self.p[key]:
            self.action(value,"Remove",lambda v=value:remove(v))

    def browser(self):
        self.heading("Browsers on this device")
        self.toggle("Website access","browser","Changes to browser access close Lumen’s temporary browser windows.")
        self.choice("Managed browser","managed_browser",["Chromium","Google Chrome"],"Uses a separate temporary profile. Chrome must be installed. Switching closes managed tabs.")
        self.toggle("Prefer my default browser","regular_first","Open approved links in your usual browser for manual use. Lumen cannot inspect these tabs or continue dependent steps.")
        self.toggle("Reuse guided sign-ins until exit","reuse_guided","Keep a temporary session per workflow, starting site and chat. Changing this closes managed tabs.")
        self.toggle("Persistent browser profile","persistent_profile","Keep sign-ins across restarts in %LOCALAPPDATA%\\LumenDesk\\browser_profile.")
        self.toggle("Block common ad & tracker domains","block_ads","Abort requests to known ad/interstitial hosts (AdSense, DoubleClick, Taboola, etc.) in Lumen’s managed browser. Turn off if a site asks to disable ad blocking.")
        self.action("uBlock Origin Lite extension","Open store",self.open_ublock_store,"Opens the official Chrome Web Store page inside Lumen’s persistent Chrome profile so you can click Add to Chrome.")
        self.action("Clear persistent profile","Wipe",self.wipe_profile,"Deletes saved cookies/logins in the persistent profile folder.",True)
        self.row("Visit websites","Ask every time" if self.p["browser"] else "Blocked")
        self.heading("Guided browser tasks")
        self.toggle("Gmail","gmail","Review the draft before sending. Sign in directly in the browser.")
        self.toggle("Bookings","bookings","Review fields and confirm supported reservations. Complete payments yourself.")
        self.row("Credential autofill, file transfers and background sync","Unavailable in this browser.")
        self.blocks("blocked_sites","website")
        self.heading("Cookies")
        self.action("Clear browser session","Clear",self.clear_browser,"Closes Lumen’s browser and removes its temporary cookies.",True)

    def clear_browser(self):
        if confirm(self,"Close browser","Close the Lumen browser, including unsaved pages?"):
            self.desk.jobs.put("clear")

    def open_ublock_store(self):
        import subprocess, shutil
        import preferences as prefs
        chrome = shutil.which("chrome") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        if not Path(chrome).exists():
            QMessageBox.warning(self,"Browser","Google Chrome was not found on this PC.")
            return
        self.desk.jobs.put("clear")
        profile = self.desk.directory / "browser_profile"
        profile.mkdir(parents=True, exist_ok=True)
        subprocess.Popen([str(chrome), f"--user-data-dir={profile}", prefs.UBLOCK_LITE_STORE_URL])
        QMessageBox.information(self,"uBlock Origin Lite","Opened the Chrome Web Store in Lumen’s persistent Chrome profile. Click ‘Add to Chrome’ → ‘Add extension’, then close that Chrome window before running a Lumen task.")

    def wipe_profile(self):
        from browser_access import clear_persistent_profile
        if confirm(self,"Clear persistent profile","Close the browser and permanently delete saved profile logins?"):
            self.desk.jobs.put("clear")
            clear_persistent_profile(self.desk.directory)
            QMessageBox.information(self,"Browser","Persistent profile cleared.")

    def connectors(self):
        from mcp_client import list_servers, save_server, probe_tools
        import gemini_client
        self.heading("Local services")
        self.toggle("Ollama","local_ai","Local planning and answers. Explicit commands still work when off.")
        self.action("Test local model","Check",self.test_model,self.p.get("local_model",LOCAL))
        self.heading("Gemini API (replaces Ollama Cloud)")
        self.toggle("Use Gemini API","cloud","Uses Gemini for cloud step ordering (action names only after approval) and cloud answers/agent mode.")
        self.row("API key status",gemini_client.key_status(self.store))
        def set_gemini_key():
            key, ok = QInputDialog.getText(self,"Gemini API key","Paste Gemini API key (stored encrypted in local vault):",QLineEdit.Password)
            if ok and key.strip():
                gemini_client.save_api_key(self.store, key)
                self.reload()
        def test_gemini():
            models = gemini_client.list_models(store=self.store)
            target = self.p.get("cloud_model", CLOUD)
            found = target in models
            QMessageBox.information(self,"Gemini API",f"Connected! {len(models)} models available.\nSelected ({target}): {'available' if found else 'not found'}")
        def remove_gemini():
            if confirm(self,"Remove Gemini API key","Delete the saved Gemini API key from local vault?"):
                gemini_client.clear_api_key(self.store)
                self.reload()
        self.action("Gemini API key","Set key",set_gemini_key,"Stored with Windows DPAPI encryption in vault.db. Excluded from exports.")
        self.action("Test Gemini API","Check",test_gemini,self.p.get("cloud_model",CLOUD))
        if gemini_client.get_api_key(self.store):
            self.action("Remove Gemini API key","Delete",remove_gemini,"",True)
        import nvidia_client, tokenrouter_client, openrouter_client, amd_client, freepi_client
        for label, mod in (("NVIDIA NIM", nvidia_client), ("TokenRouter", tokenrouter_client), ("OpenRouter", openrouter_client), ("AMD Token Lab", amd_client), ("Freepi", freepi_client)):
            self.heading(label)
            self.row(f"{label} key status", mod.key_status(self.store))
            def _set_k(_=False, m=mod, n=label):
                key, ok = QInputDialog.getText(self, f"{n} API key", f"Paste {n} API key (stored encrypted in local vault):", QLineEdit.Password)
                if ok and key.strip():
                    m.save_api_key(self.store, key)
                    self.reload()
            def _test_k(_=False, m=mod, n=label):
                models = m.list_models(store=self.store)
                target = self.p.get("cloud_model", m.DEFAULT_MODEL)
                found = target in models
                QMessageBox.information(self, n, f"Connected! {len(models)} models available.\nSelected ({target}): {'available' if found else 'pick from General'}")
            def _del_k(_=False, m=mod, n=label):
                if confirm(self, f"Remove {n} API key", f"Delete the saved {n} API key from local vault?"):
                    m.clear_api_key(self.store)
                    self.reload()
            self.action(f"{label} API key", "Set key", _set_k, "Stored with Windows DPAPI encryption in vault.db. Excluded from exports.")
            self.action(f"Test {label}", "Check", _test_k, self.p.get("cloud_model", mod.DEFAULT_MODEL))
            if mod.get_api_key(self.store):
                self.action(f"Remove {label} API key", "Delete", _del_k, "", True)
        self.heading("MCP Servers (Model Context Protocol)")
        self.toggle("Enable MCP tools","mcp_enabled","Allow approved mcp_call steps to talk to local stdio MCP servers.")
        def add_mcp():
            name, ok = QInputDialog.getText(self, "Add MCP Server", "Server name (e.g. filesystem, github, gmail):")
            if not ok or not name.strip():
                return
            cmd, ok = QInputDialog.getText(self, "Add MCP Server", "Executable command (e.g. npx, uvx, python):")
            if not ok or not cmd.strip():
                return
            args, ok = QInputDialog.getText(self, "Add MCP Server", "Arguments (optional, space-separated):")
            if not ok:
                return
            save_server(self.store, name, cmd, args)
            self.reload()
        self.action("Add MCP server","Add",add_mcp,"Connect any standard local stdio MCP server (Gmail, Calendar, GitHub, Filesystem, WhatsApp bridges).")
        for key, cfg in list_servers(self.store):
            def test_srv(c=cfg):
                tools = probe_tools(c)
                names = ", ".join(t.get("name", "?") for t in tools[:20]) or "No tools returned"
                QMessageBox.information(self, c["name"], f"Connected ({len(tools)} tools):\n{names}")
            def remove_srv(k=key, n=cfg["name"]):
                if confirm(self, "Remove MCP server", f"Delete '{n}'?"):
                    self.store.remove(k)
                    self.reload()
            self.action(cfg["name"], "Test", test_srv, cfg["command"] + " " + " ".join(cfg.get("args", [])))
            self.action(f"Remove {cfg['name']}", "Delete", remove_srv, "", True)

    def test_model(self):
        target=self.p.get("local_model",LOCAL)
        models=list_models(timeout=2)
        found=target in models
        QMessageBox.information(self,"Ollama","Local model installed: "+target if found else f"Model missing: {target}\nInstalled: {', '.join(models) or 'none'}")

    def computer_use(self):
        self.toggle("Computer use on this PC","computer","Controls supported window actions, app launches and opening notes.")
        self.choice("Keep computer awake","awake",["Off","During tasks","While open"])
        self.heading("Manage permissions")
        self.action("Computer control","Manage",lambda:self.show_page("Permissions"),"Ask every time")
        self.blocks("blocked_apps","app")
        self.info("Blocks supported agent actions by executable name. Changing the list closes Lumen’s browser. This is not a Windows-wide restriction.")

    def memory_files(self):
        import persona_memory
        from PySide6.QtWidgets import QPlainTextEdit
        base = persona_memory.ensure_files(self.desk.directory)
        self.heading("Persona & Memory Files")
        self.info("Editable Markdown files loaded by Lumen's agent. Similar to Muse/Hermes Memory.md, Soul.md, Identity.md, User.md, and Interests.md.")
        self.action("Memory folder","Open",lambda:os.startfile(str(base)),str(base))
        def run_curator():
            import memory_curator
            summary = memory_curator.curate_all(self.desk.directory, dry_run=True)
            total_dupes = sum(v["removed_dupes"] for v in summary.values())
            total_ph = sum(v["removed_placeholders"] for v in summary.values())
            if not total_dupes and not total_ph:
                QMessageBox.information(self, "Memory curator", "Your memory files are already clean (no duplicates or stale placeholders).")
                return
            if confirm(self, "Curate memory files", f"Remove {total_dupes} duplicate/near-duplicate line(s) and {total_ph} placeholder line(s) across MEMORY.md, USER.md, and INTERESTS.md?"):
                memory_curator.curate_all(self.desk.directory, dry_run=False)
                QMessageBox.information(self, "Memory curator", "Cleanup complete.")
        self.action("Curate & dedupe","Run",run_curator,"Clean duplicate or near-duplicate entries across MEMORY.md, USER.md, and INTERESTS.md.")
        def edit_md(fname):
            dlg = QDialog(self)
            dlg.setWindowTitle(fname)
            dlg.resize(620, 480)
            lay = box(dlg, margin=16, gap=10)
            lay.addWidget(label(fname, "section"))
            lay.addWidget(label(persona_memory.MEMORY_FILES[fname][0], "small"))
            editor = QPlainTextEdit(persona_memory.read_memory_file(self.desk.directory, fname))
            editor.setStyleSheet("font-family: Consolas, monospace; font-size: 13px; background:#202124; border:1px solid #3a3b3f; border-radius:10px; padding:8px;")
            lay.addWidget(editor, 1)
            row = box(horizontal=True, gap=8)
            def do_reset():
                if confirm(dlg, "Reset file", f"Reset {fname} to its default template?"):
                    editor.setPlainText(persona_memory.MEMORY_FILES[fname][1])
            row.addWidget(button("Reset default", do_reset, None, "danger"))
            row.addStretch()
            row.addWidget(button("Cancel", dlg.reject, None, "plain"))
            def do_save():
                persona_memory.write_memory_file(self.desk.directory, fname, editor.toPlainText())
                dlg.accept()
            row.addWidget(button("Save", do_save, None, "primary"))
            lay.addLayout(row)
            dlg.exec()
        for fname, (desc, _) in persona_memory.MEMORY_FILES.items():
            self.action(fname, "Edit", lambda f=fname: edit_md(f), desc)

    def file_system_access(self):
        self.toggle("File access","files","Applies to Library files, notes and folder commands. Lumen still reads its database.")
        self.blocks("blocked_folders","folder")
        self.info("Covers selected folders and their descendants for those operations. Files you explicitly pick for import and export are separate.")

    def dictation(self):
        self.action("Microphone","Open Settings",lambda:os.startfile("ms-settings:privacy-microphone"))
        from voice_whisper import whisper_available
        status = "faster-whisper installed" if whisper_available() else "faster-whisper not installed — using Windows SAPI fallback"
        self.toggle("Local dictation","dictation",f"Voice input ({status}). No recording starts here.")
        self.choice("Voice engine","voice_engine",["Auto","Faster-Whisper","Windows SAPI"])
        self.choice("Whisper model","whisper_model",["tiny","base","small","medium"])
        inputs=["System default"]
        try:
            devices=win32com.client.Dispatch("SAPI.SpInprocRecognizer").GetAudioInputs()
            inputs.extend(devices.Item(i).GetDescription() for i in range(devices.Count))
        except Exception:
            self.info("Windows speech recognition is unavailable.")
        self.choice("Input device","mic",inputs)
        self.heading("During dictation")
        self.toggle("Automatically send","voice_send","Start a task after you finish speaking. Every step still requires approval.")
        self.toggle("Play audio cues","cues")
        self.heading("Shortcuts")
        self.choice("Hands-free mode","voice_shortcut",["Off","Ctrl+Shift+D","Ctrl+Shift+M"])
        self.choice("Push to talk","push",["Off","F7","F8"],"Only while the Lumen chat is focused.")

    def wallet(self):
        self.row("Payments unavailable","Lumen cannot charge a card, store card numbers or access Meta Pay.")
        self.heading("Payment references")
        self.info("Save labels only, such as Personal or Business. Never enter payment details.")
        self.records("wallet")

    def secure_store(self):
        self.info("Private notes are encrypted for this Windows user and excluded from search, AI prompts and exports. Any process running as this account may be able to decrypt them.")
        self.records("private")

    def records(self,kind):
        def add():
            title,ok=QInputDialog.getText(self,"New entry","Label")
            if not ok or not title.strip():
                return
            if kind=="wallet" and any(x.isdigit() for x in title):
                raise ValueError("Use a label without numbers.")
            value=""
            if kind=="private":
                value,ok=QInputDialog.getMultiLineText(self,"Private note","Text")
                if not ok:
                    return
            self.store.save(kind,{"name":title.strip(),"value":value})
            self.reload()
        def manage(key,data):
            dlg=QMessageBox(self)
            dlg.setWindowTitle(data["name"])
            dlg.setTextFormat(Qt.PlainText)
            dlg.setText(data["value"] or data["name"])
            dlg.addButton(QMessageBox.Close)
            delete=dlg.addButton("Delete",QMessageBox.DestructiveRole)
            dlg.exec()
            if dlg.clickedButton()==delete and confirm(self,"Remove entry","Delete this local entry?"):
                self.store.remove(key)
                self.reload()
        self.action("New entry","Add",add)
        for key,data in self.store.items(kind):
            self.action(data["name"],"View",lambda k=key,d=data:manage(k,d))

    def permissions(self):
        self.heading("Manage permissions")
        self.info("Every allowed action requires your approval, including saved routines. Switch off an action to block it completely.")
        for name in ("Browser","Computer use","File system access","Connectors"):
            self.action(name,"Manage",lambda n=name:self.show_page(n))
        self.heading("Allowed commands")
        def toggle(op,enabled):
            muted=set(self.p["muted"])
            (muted.discard if enabled else muted.add)(op)
            self.set("muted",sorted(muted))
        for op in ACTIONS:
            w=Switch(op not in self.p["muted"],self.p["accent"])
            w.toggled.connect(lambda value,k=op:toggle(k,value))
            self.row(op,control=w)

    def messaging_channels(self):
        self.toggle("Show WhatsApp shortcut in Chat","whatsapp","Hidden by default. To connect WhatsApp, add a WhatsApp MCP server in Settings → Connectors.")

    def devices(self):
        self.heading("This device")
        self.row(platform.node(),platform.platform())
        self.row("Takeover shortcut","Ctrl + Alt + F9" if self.desk.hot else "Unavailable")
        self.row("Remote devices","Local device only. Device sync is unavailable.")

    def data_controls(self):
        def open_saved(kind):
            self.accept()
            self.desk.library(kind)
        for kind in ("history","memory","routine"):
            self.action("Routines" if kind=="routine" else kind.title(),"Open",lambda k=kind:open_saved(k))
        self.row("Model training","Lumen does not send chats for training.")
        self.toggle("Save chat history","history","When disabled, new tasks are not saved to your local history.")
        self.action("Import memory","Import",self.import_file,"Text or JSON. Imported facts are used by the personal command.")
        self.action("Export your information","Export",self.export_file,"Plain JSON. Excludes files, private notes, payment labels and settings.")
        self.action("Clear history","Clear",lambda:self.erase(["history"]),"Remove saved chat history from this PC.",True)
        self.action("Reset local content","Reset",lambda:self.erase([*DATA,"wallet","private"]),"Deletes chats, spaces, goals, routines, memory, feedback and private entries. Keeps files and settings.",True)

    def erase(self,kinds):
        if not confirm(self,"Permanent deletion","Permanently delete "+", ".join(kinds)+" and clear open drafts?"):
            return
        with self.store.db:
            self.store.db.executemany("DELETE FROM items WHERE kind=?",[(k,) for k in kinds])
        self.desk.input.clear()
        self.desk.drafts.clear()
        self.desk.open_chat("main")
        self.desk.rows=[]
        self.desk.filtered=[]
        self.desk.detail.clear()
        self.desk.entries.clear()
        self.desk.task=""
        self.desk.plan=self.desk.original_plan=None
        self.desk.jobs.put("clear")
        self.desk.render_files()
        self.reload()

    def export_file(self):
        path=QFileDialog.getSaveFileName(self,"Export to a new file","Lumen-export.json","JSON (*.json)")[0]
        if path and confirm(self,"Plain-text export","Write unencrypted local data to "+path+"?"):
            export_data(self.store,path)
            QMessageBox.information(self,"Export","Saved "+path)

    def import_file(self):
        path=QFileDialog.getOpenFileName(self,"Import memory","","Memory (*.txt *.json)")[0]
        if path and confirm(self,"Import memory","Add facts from "+path+" to local memory?"):
            count=import_memory(self.store,path)
            QMessageBox.information(self,"Memory",f"Added {count} entries.")

    def help_support(self):
        def guide():
            self.accept()
            self.desk.library("guide")
        self.action("Command guide","Open",guide)
        self.action("Keyboard shortcuts","View",self.desk.shortcuts_menu)
        self.action("Report an issue","Save locally",self.desk.report_issue,"Included in your data export. Nothing is sent.")
        self.action("README","Open",lambda:os.startfile(str(Path(__file__).with_name("README.md"))))

    def legal_info(self):
        from importlib.metadata import version
        self.row("Lumen","Independent local project. No Meta account or subscription.")
        self.heading("Components")
        for dist in ("PySide6-Essentials","playwright","pywin32"):
            self.row(dist,version(dist))
        self.info("Websites and optional Gemini API requests are subject to their providers’ terms and privacy practices.")

