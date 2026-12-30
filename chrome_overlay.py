"""Transparent Chrome activity frame and a separate, keyboard-independent control dock."""
import ctypes
from ctypes import wintypes
import math
import win32gui
from PySide6.QtCore import Qt,QTimer,QPointF,QRectF
from PySide6.QtGui import QPainter,QColor,QLinearGradient,QPen,QPixmap,QFont,QPolygonF
from PySide6.QtWidgets import QWidget,QHBoxLayout,QVBoxLayout,QLabel,QPushButton

FLAGS=Qt.Tool|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint|Qt.WindowDoesNotAcceptFocus

class Frame(QWidget):
    def __init__(self):
        super().__init__(None,FLAGS|Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.layer=None
        self.detail="Browsing the web"

    def resizeEvent(self,event):
        self.layer=None

    def paintEvent(self,event):
        w,h=self.width(),self.height()
        if self.layer is None:
            self.layer=QPixmap(self.size())
            self.layer.fill(Qt.transparent)
            p=QPainter(self.layer)
            p.setRenderHint(QPainter.Antialiasing)
            for x,y,u,v in [(0,0,114,0),(w,0,w-114,0),(0,0,0,128),(0,h,0,h-122)]:
                g=QLinearGradient(x,y,u,v)
                g.setColorAt(0,QColor(105,149,255,164))
                g.setColorAt(.36,QColor(135,173,255,56))
                g.setColorAt(1,QColor(144,170,255,0))
                p.fillRect(self.rect(),g)
            p.setPen(Qt.NoPen)
            for x in range(5,w,8):
                for y in range(5,h,8):
                    a=1-min(x,w-x,y,h-y)/110
                    if a>0:
                        p.setBrush(QColor(241,247,255,int(190*a)))
                        p.drawEllipse(QPointF(x,y),1.05,1.05)
            p.setPen(QPen(QColor("#93b6ff"),2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(1,1,w-2,h-2),10,10)
            p.end()
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(0,0,self.layer)
        p.setFont(QFont("Segoe UI",10,QFont.DemiBold))
        tag=QRectF(53,123,p.fontMetrics().horizontalAdvance(self.detail)+26,32)
        p.setBrush(QColor(27,31,43,228))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(tag,16,16)
        p.setPen(Qt.white)
        p.drawText(tag,Qt.AlignCenter,self.detail)
        p.setPen(QPen(Qt.white,1.5))
        p.drawPolygon(QPolygonF([QPointF(37,111),QPointF(55,120),QPointF(46,123),QPointF(42,132)]))
        p.end()


class Activity(QWidget):
    def __init__(self,owner):
        super().__init__(None,FLAGS)
        self.owner=owner
        self.frame=Frame()
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.hwnd=0
        self.phase=0
        self.setFixedSize(490,70)
        self.setStyleSheet("""
          QLabel{font:600 14px "Segoe UI";color:white;background:transparent;}
          QLabel#state{color:#91bcff;font-size:13px;}
          QPushButton{color:white;background:rgba(255,255,255,32);border:0;border-radius:13px;padding:9px 13px;font:600 13px "Segoe UI";}
          QPushButton:hover{background:rgba(255,255,255,65);}
          QPushButton#stop{color:#ffa89d;}
        """)
        row=QHBoxLayout(self)
        row.setContentsMargins(54,9,13,9)
        info=QVBoxLayout()
        info.setSpacing(1)
        self.title=QLabel("Lumen")
        self.state=QLabel("Agent is in control")
        self.state.setObjectName("state")
        for field in (self.title,self.state):
            field.setTextFormat(Qt.PlainText)
            info.addWidget(field)
        row.addLayout(info,1)
        self.take=QPushButton("Take over")
        self.take.clicked.connect(self.toggle)
        row.addWidget(self.take)
        stop=QPushButton("Stop")
        stop.setObjectName("stop")
        stop.clicked.connect(self.stop)
        row.addWidget(stop)
        self.tick=QTimer(self)
        self.tick.timeout.connect(self.follow)

    def show_task(self,hwnd,title,detail):
        self.hwnd=hwnd
        self.title.setText(self.title.fontMetrics().elidedText(title,Qt.ElideRight,238))
        self.frame.detail=detail
        self.frame.update()
        self.tick.start(85)
        self.follow()

    def toggle(self):
        if self.owner.gate:
            self.owner.pause()
            self.follow()

    def stop(self):
        self.owner.stop()
        self.finish()

    def finish(self):
        self.tick.stop()
        self.frame.hide()
        self.hide()
        self.hwnd=0

    def follow(self):
        gate=self.owner.gate
        if not self.hwnd or not gate or gate.stop.is_set() or not win32gui.IsWindow(self.hwnd):
            self.finish()
            return
        if win32gui.GetForegroundWindow()!=self.hwnd or win32gui.IsIconic(self.hwnd):
            self.frame.hide()
            self.hide()
            return
        rect=wintypes.RECT()
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(self.hwnd,9,ctypes.byref(rect),ctypes.sizeof(rect)):
            return
        scale=ctypes.windll.user32.GetDpiForWindow(self.hwnd)/96 or 1
        monitor=next((s for s in self.owner.screen().virtualSiblings()
            if s.geometry().x()<=rect.left+20<s.geometry().x()+s.geometry().width()*scale
            and s.geometry().y()<=rect.top+20<s.geometry().y()+s.geometry().height()*scale),self.owner.screen())
        origin=monitor.geometry().topLeft()
        x=origin.x()+round((rect.left-origin.x())/scale)
        y=origin.y()+round((rect.top-origin.y())/scale)
        w,h=round((rect.right-rect.left)/scale),round((rect.bottom-rect.top)/scale)
        self.frame.setGeometry(x,y,w,h)
        self.move(x+(w-self.width())//2,y+h-94)
        paused=gate.pause.is_set()
        self.take.setText("Resume" if paused else "Take over")
        self.state.setText("You’re in control" if paused else "Agent is in control")
        self.frame.setVisible(not paused)
        self.show()
        self.raise_()
        self.phase=(self.phase+1)%12
        self.update()

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(38,42,54,244))
        p.setPen(QPen(QColor(255,255,255,85),1))
        p.drawRoundedRect(QRectF(1,1,self.width()-2,self.height()-2),23,23)
        p.translate(29,35)
        for i in range(12):
            p.rotate(30)
            p.setPen(QPen(QColor(220,236,255,42+17*((i-self.phase)%12)),2.7,Qt.SolidLine,Qt.RoundCap))
            p.drawLine(0,8,0,12)
        p.end()
