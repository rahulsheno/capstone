import ctypes
from ctypes import wintypes
import threading
import time
from pathlib import Path
import pythoncom
import win32com.client
from PySide6.QtCore import Qt,QEvent
from PySide6.QtGui import QShortcut,QKeySequence,QIcon,QPainter,QPixmap
from PySide6.QtWidgets import QApplication,QMessageBox,QPushButton
from settings_ui import Settings
from visuals import button


def speech_worker(options,stop,events):
    pythoncom.CoInitialize()
    try:
        rec=win32com.client.Dispatch("SAPI.SpInprocRecognizer")
        devices=rec.GetAudioInputs()
        if not devices.Count:
            raise RuntimeError("No microphone available.")
        if options["mic"]=="System default":
            rec.AudioInput=win32com.client.Dispatch("SAPI.SpMMAudioIn")
        else:
            device=next((devices.Item(i) for i in range(devices.Count)
                         if devices.Item(i).GetDescription()==options["mic"]),None)
            if not device:
                raise RuntimeError("The selected microphone is unavailable.")
            rec.AudioInput=device
        ctx=rec.CreateRecoContext()
        class Handler:
            def OnRecognition(self,*args):
                result=win32com.client.Dispatch(args[-1])
                events.put(("speech",result.PhraseInfo.GetText()))
        listener=win32com.client.WithEvents(ctx,Handler)
        grammar=ctx.CreateGrammar(1)
        grammar.DictationLoad()
        grammar.DictationSetState(1)
        try:
            deadline=time.monotonic()+90
            while not stop.wait(.04) and time.monotonic()<deadline:
                pythoncom.PumpWaitingMessages()
        finally:
            grammar.DictationSetState(0)
            listener.close()
        events.put(("voice_done",""))
    except Exception as e:
        events.put(("voice_done",str(e)[:230]))
    finally:
        pythoncom.CoUninitialize()


class DesktopOptions:
    def initialize_options(self):
        self.voice_stop=None
        self.quitting=False
        self.quick_status=""
        self.quick_id=0
        self.quick_value=None
        self.float_button=button("Lumen",self.restore_window,None,"primary")
        self.float_button.setWindowFlags(Qt.Tool|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint)
        self.float_button.setParent(self,self.float_button.windowFlags())
        self.float_button.setFixedSize(92,42)
        self.voice_key=QShortcut(self)
        self.voice_key.activated.connect(self.dictation)
        self.base_style=Path(__file__).with_name("style.qss").read_text(encoding="utf-8-sig")
        self.apply_prefs()
        QApplication.instance().styleHints().colorSchemeChanged.connect(self.apply_prefs)

    def apply_prefs(self,*_):
        p=self.prefs
        self.cloud=p["cloud"]
        self.channel.setVisible(p["whatsapp"])
        self.channel_title.setVisible(p["whatsapp"])
        self.voice_key.setKey(QKeySequence(p["voice_shortcut"] if p["voice_shortcut"]!="Off" else ""))
        self.register_quick()
        self.power()
        light=p["mode"]=="Light" or (p["mode"]=="System" and QApplication.styleHints().colorScheme()==Qt.Light)
        style=self.base_style
        if light:
            style+=Path(__file__).with_name("light.qss").read_text(encoding="utf-8-sig")
        for color in ("#1088ee","#1892ff","#1596ff","#1897ff"):
            style=style.replace(color,p["accent"])
        if self.styleSheet()!=style:
            self.setStyleSheet(style)
        for btn in self.findChildren(QPushButton):
            if btn.property("symbol") and btn.objectName() not in ("primary","send","danger","stopTask"):
                from visuals import icon
                btn.setIcon(icon(btn.property("symbol"),"#425169" if light else "#efefef"))
        from visuals import lumen_pixmap, lumen_icon
        self.avatar.setPixmap(lumen_pixmap(112, p["accent"]).scaled(56,56,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        self.mini.setPixmap(lumen_pixmap(96, p["accent"]).scaled(44,44,Qt.KeepAspectRatio,Qt.SmoothTransformation))
        self.setWindowIcon(lumen_icon(p["accent"]))
        if hasattr(self, "sync_welcome"):
            self.sync_welcome()
        if self.isVisible():
            self.update_titlebar()

    def update_titlebar(self):
        dark=ctypes.c_int(int("#lightMarker" not in self.styleSheet()))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(self.winId())),20,ctypes.byref(dark),4)

    def power(self,closing=False):
        mode=self.prefs["awake"]
        active=not closing and (mode=="While open" or (mode=="During tasks" and self.gate is not None))
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if active else 0x80000000)

    def register_quick(self):
        value=self.prefs["quick"]
        if value==self.quick_value:
            return
        if self.quick_id:
            ctypes.windll.user32.UnregisterHotKey(int(self.winId()),92)
            self.quick_id=0
        self.quick_value=value
        self.quick_status="Disabled"
        if value!="Off":
            key={"Ctrl+Alt+Space":32,"Ctrl+Alt+J":74,"Ctrl+Alt+L":76}[value]
            self.quick_id=ctypes.windll.user32.RegisterHotKey(int(self.winId()),92,0x4003,key)
            self.quick_status="Registered" if self.quick_id else "Shortcut in use. Select another."
            if not self.quick_id:
                QMessageBox.warning(self,"Quick Chat",self.quick_status)

    def nativeEvent(self,eventType,message):
        msg=wintypes.MSG.from_address(int(message))
        if msg.message==0x312 and msg.wParam==92:
            self.restore_window()
            return True,0
        return super().nativeEvent(eventType,message)

    def restore_window(self):
        self.float_button.hide()
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        if not QApplication.activeModalWidget():
            self.back()

    def settings(self,tab="General"):
        if self.gate or self.voice_stop:
            QMessageBox.information(self,"Settings","Finish the active task or dictation before changing settings.")
            return
        dialog=Settings(self,tab)
        self.settings_dialog=dialog
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.open()

    def notify(self):
        if self.prefs["notifications"] and not self.isActiveWindow():
            QApplication.alert(self,5000)

    def dictation(self):
        if self.voice_stop:
            self.voice_stop.set()
            return
        if self.gate or self.pages.currentWidget()!=self.chat:
            return
        if not self.prefs["dictation"]:
            self.settings("Dictation")
            return
        self.voice_stop=threading.Event()
        self.voice_received=False
        self.mic.setToolTip("Stop dictation")
        self.mic.setStyleSheet("background:#c83944")
        self.state.setText("Listening · click the microphone to stop")
        self.state.show()
        self.input.setReadOnly(True)
        self.sidebar.setEnabled(False)
        self.send.setEnabled(False)
        for b in self.nav:
            b.setEnabled(False)
        if self.prefs["cues"]:
            QApplication.beep()
        from voice_whisper import active_engine, whisper_worker
        worker = whisper_worker if active_engine(self.prefs) == "whisper" else speech_worker
        threading.Thread(target=worker,args=(dict(self.prefs),self.voice_stop,self.events),daemon=True).start()

    def finish_voice(self,error):
        self.voice_stop=None
        self.mic.setToolTip("Dictation")
        self.mic.setStyleSheet("")
        self.state.hide()
        self.input.setReadOnly(False)
        self.sidebar.setEnabled(True)
        self.send.setEnabled(True)
        for b in self.nav:
            b.setEnabled(True)
        if self.prefs["cues"]:
            QApplication.beep()
        if error:
            QMessageBox.warning(self,"Local dictation",error)
        elif self.voice_received and self.prefs["voice_send"]:
            self.start()

    def voice_event(self,obj,event):
        if obj is self.input and event.type() in (QEvent.KeyPress,QEvent.KeyRelease):
            key={"F7":Qt.Key_F7,"F8":Qt.Key_F8}.get(self.prefs["push"])
            if key and event.key()==key and self.prefs["dictation"]:
                if not event.isAutoRepeat():
                    if event.type()==QEvent.KeyPress and not self.voice_stop:
                        self.dictation()
                    elif event.type()==QEvent.KeyRelease and self.voice_stop:
                        self.voice_stop.set()
                return True
        return False
