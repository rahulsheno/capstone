"""Local vector controls for Lumen."""
from PySide6.QtCore import Qt, QRectF, QSize
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap, QPainterPath, QRegion
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel, QPushButton, QMenu

PATHS = {
    "keyboard":"M4 5h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2M6 9h.1M10 9h.1M14 9h.1M18 9h.1M6 12h.1M10 12h.1M14 12h.1M18 12h.1M8 15.5h8",
    "bug":"M6 11a6 6 0 0 1 12 0v4a6 6 0 0 1-12 0zM8 7V6a4 4 0 0 1 8 0v1M12 6v15M3 6l3 3M21 6l-3 3M2 13h4M18 13h4M3 20l3-3M21 20l-3-3",
    "settings":"M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M19 5l-2 2M5 19l2-2M19 19l-2-2M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
    "plug":"M8 3v5M16 3v5M5 8h14v5q0 4-7 4t-7-4zM12 17v5",
    "wallet":"M20 7H6a2 2 0 1 1 0-4h11v4M4 5v13q0 2 2 2h14zM16 13h1",
    "hand":"M6 13V6q2-3 3 0v6-8q2-3 3 0v8-7q2-3 3 0v7-5q3-2 3 1v6l3-3q2 0 0 3l-5 7H8l-5-8q-1-4 3 0",
    "devices":"M13 17H3V5h14v3M7 17v3M4 20h8M14 9h7v12h-7z",
    "help":"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9 9a3 3 0 1 1 4 3l-1 2M12 17h.1",

    "doc":"M6 3h12q2 0 2 2v14q0 2-2 2H6q-2 0-2-2V5q0-2 2-2M8 8h8M8 12h5",
    "images":"M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2M4 17l6-6 4 4M13 14l4-5 4 4M8 8h.3",
    "videos":"M3 14V5q0-2 2-2h11M8 7h11q2 0 2 2v10q0 2-2 2H8q-2 0-2-2V9q0-2 2-2M12 11l4 3-4 3z",
    "audio":"M3 8v8M9 3v18M15 6v12M21 9v6",
    "folder":"M3 19V6q0-2 2-2h5l2 3h7q2 0 2 2v10q0 1-2 1H5q-2 0-2-1M3 10h18",
    "sort":"M3 6h18M6 12h12M9 18h6",
    "heart":"M12 21C-7 7 7-1 12 7c5-8 19 0 0 14z",
    "brief":"M3 7h18v13H3zM9 7V4h6v3M3 12q9 4 18 0",
    "money":"M12 2v20M17 6C4 2 4 12 12 12s8 10-5 6",
    "people":"M10 7a3 3 0 1 1-6 0 3 3 0 1 1 6 0M20 8a3 3 0 1 1-6 0 3 3 0 1 1 6 0M2 19q4-12 10 0zM12 19q5-10 10 0z",

    "talk":"M5 17C-1 10 5 4 12 4c12 0 13 15 0 16-2 0-3-.3-4.5-1L3 20z",
    "search":"M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0M15 15l6 6",
    "feed":"M7 6H5Q3 6 3 8v11q0 2 2 2h14q2 0 2-2V5q0-2-2-2H9Q7 3 7 5v16M11 8h6M11 11h3",
    "goals":"M7 4h10q3 0 3 3v10q0 3-3 3H7q-3 0-3-3V7q0-3 3-3M8 12l3 4 6-9",
    "network":"M10 5Q5 3 5 11q-5 6 1 7 1 3 4 1M15 4q-5 0-5 7-5 6 1 7 2 4 4 1 3 3 4-1 5-1 1-7 0-7-5-7z",
    "spaces":"M7 3l4 4-4 4-4-4zM17 3l4 7h-8zM10 17a3.5 3.5 0 1 1-7 0 3.5 3.5 0 1 1 7 0M14 14h7v7h-7z",
    "addbox":"M6 3h12q3 0 3 3v12q0 3-3 3H6q-3 0-3-3V6q0-3 3-3M7 12h10M12 7v10",
    "downloads":"M8 9H6q-2 0-2 2v8q0 2 2 2h12q2 0 2-2v-8q0-2-2-2h-2M12 3v13M8 12l4 4 4-4",
    "menu":"M4 9h16M4 16h16",
    "mic":"M9 6a3 3 0 0 1 6 0v6a3 3 0 0 1-6 0zM6 11a6 6 0 0 0 12 0M12 17v4M9 21h6",
    "wa":"M4 17a9 9 0 1 1 4 3l-5 1zM8 8q0 6 8 8l1-2-3-1-1 1-3-3 1-1-2-3z",
    "gift":"M3 8h18v4H3zM5 12v9h14v-9M12 8v13M12 8C2 9 5-3 12 8c10 1 7-11 0 0",

    "more":"M5 12h.2M12 12h.2M19 12h.2",
    "ideas":"M9 18h6M10 21h4M9 15c0-3-4-3-4-7a7 7 0 0 1 14 0c0 4-4 4-4 7z",
    "target":"M21 12a9 9 0 1 1-9-9M17 12a5 5 0 1 1-5-5M12 12l9-9M17 3v4h4",
    "edit":"M19 13v6q0 2-2 2H5q-2 0-2-2V7q0-2 2-2h6M10 11l9-9 3 3-9 9-4 1z",

    "new": "M12 5v14M5 12h14",
    "history": "M3 11a9 9 0 1 1 2 7M3 5v6h6M12 7v5l3 2",
    "routine": "M4 4h6v6H4zM14 14h6v6h-6zM14 7h2q1 0 1 1v2M10 17H8q-1 0-1-1v-2",
    "memory": "M2 8l10-5 10 5-10 5zM2 12l10 5 10-5M2 16l10 5 10-5",
    "book": "M12 6Q8 3 3 5v14q5-2 9 1 4-3 9-1V5q-5-2-9 1v14",
    "shield": "M12 2L4 5v6q0 7 8 11 8-4 8-11V5zM8.5 11.5l2.5 2.5 5-5",
    "side": "M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2M9 4v16",
    "desktop": "M5 4h14q2 0 2 2v9q0 2-2 2H5q-2 0-2-2V6q0-2 2-2M12 17v3M8 20h8",
    "globe": "M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 1 1 19 0M2.5 12h19M12 2.5c-5 5-5 14 0 19 5-5 5-14 0-19",
    "spark": "M10 4q1 8 8 9-7 1-8 9-1-8-8-9 7-1 8-9M18 2v6M15 5h6",
    "up": "M12 20V4M5 11l7-7 7 7",
    "down": "M6 9l6 6 6-6",
    "pause": "M8 5v14M16 5v14",
    "play": "M6 4l13 8-13 8z",
    "stop": "M6 6h12v12H6z",
    "back": "M20 12H4M11 5l-7 7 7 7",
    "cloud": "M7 19a5 5 0 0 1-1-10 7 7 0 0 1 13 2 4 4 0 0 1-1 8z",
    "chat": "M5 4h14q2 0 2 2v10q0 2-2 2H9l-6 3V6q0-2 2-2",
    "lock": "M6 10h12q2 0 2 2v7q0 2-2 2H6q-2 0-2-2v-7q0-2 2-2M8 10V7a4 4 0 0 1 8 0v3M12 14v3",
    "check": "M4 12l5 5L20 6",
    "trash": "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7M14 10v7",
}


def icon(name, color="#ededee"):
    if name == "logo":
        shape = ''.join(f'<ellipse cx="12" cy="6" rx="1.5" ry="5.5" transform="rotate({a} 12 12)" fill="{color}"/>' for a in range(0,360,30))
    else:
        shape = f'<path d="{PATHS[name]}" fill="none" stroke="{color}" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"/>'
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">{shape}</svg>'
    pix = QPixmap(96,96)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    QSvgRenderer(svg.encode()).render(p, QRectF(0,0,96,96))
    p.end()
    return QIcon(pix)


def label(text, style=""):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(style)
    return w


class RoundedMenu(QMenu):
    """Use native menu focus and keyboard handling with separate shortcut styling."""
    def __init__(self, desk):
        super().__init__(desk)
        self.light = "#lightMarker" in desk.styleSheet()
        self.ink = "#1d2431" if self.light else "#f7f7f7"
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedWidth(224)
        self.setStyleSheet("""
            QMenu { padding: 6px; border: none; background: transparent; }
            QMenu::item { height: 36px; padding: 0; }
            QMenu::separator { height: 13px; }
        """)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        # Clip the native popup too, even when Windows ignores the alpha channel.
        outline=QPainterPath()
        outline.addRoundedRect(QRectF(self.rect()),16,16)
        self.setMask(QRegion(outline.toFillPolygon().toPolygon()))

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#f5f6f8" if self.light else "#323232"))
        p.drawRoundedRect(self.rect(),16,16)
        for action in self.actions():
            rect=self.actionGeometry(action)
            y=rect.y()+rect.height()//2
            if action.isSeparator():
                p.fillRect(14,y,self.width()-28,1,QColor("#d8dce2" if self.light else "#494949"))
                continue
            if action==self.activeAction():
                p.setBrush(QColor("#e0e6f0" if self.light else "#444444"))
                p.drawRoundedRect(rect,10,10)
            if not action.isCheckable() or action.isChecked():
                action.icon().paint(p,16,y-9,19,19)
            font=QFont(self.font())
            font.setPixelSize(15)
            font.setWeight(QFont.Medium)
            font.setLetterSpacing(QFont.AbsoluteSpacing,-0.25)
            p.setFont(font)
            p.setPen(QColor(self.ink))
            p.drawText(44,rect.y(),self.width()-44,rect.height(),Qt.AlignVCenter|Qt.AlignLeft,action.text())
            font.setPixelSize(13)
            p.setFont(font)
            p.setPen(QColor("#636a77" if self.light else "#85888c"))
            p.drawText(0,rect.y(),self.width()-14,rect.height(),Qt.AlignVCenter|Qt.AlignRight,action.data())
            p.setPen(Qt.NoPen)
        p.end()


class DeskMenu(RoundedMenu):
    def __init__(self, desk):
        super().__init__(desk)
        for name, symbol, hint, callback in [
            ("Keyboard shortcuts","keyboard","Ctrl+/",desk.shortcuts_menu),
            ("Report an issue","bug","",desk.report_issue),
            ("Settings","settings","Ctrl+,",desk.settings),
        ]:
            if name == "Settings":
                self.addSeparator()
            action = self.addAction(icon(symbol,self.ink),name)
            action.setData(hint)
            action.triggered.connect(lambda checked=False, fn=callback: fn())


class ChatMenu(RoundedMenu):
    def __init__(self,desk):
        super().__init__(desk)
        pin=self.addAction(icon("check",self.ink),"Keep chat panel visible")
        pin.setData("")
        pin.setCheckable(True)
        pin.setChecked(desk.prefs["pin_chat"])
        pin.triggered.connect(desk.pin_chat)


def button(title, callback, symbol=None, style="", color="#ededee", size=18):
    w = QPushButton(("  " if symbol and title else "") + title)
    w.setObjectName(style)
    if symbol:
        w.setProperty("symbol",symbol)
        w.setIcon(icon(symbol,color))
        w.setIconSize(QSize(size,size))
    w.clicked.connect(lambda: callback())
    w.setCursor(Qt.PointingHandCursor)
    return w




def lumen_orb_svg(accent="#1892ff"):
    """Original glowing Lumen orb icon (radial prism sphere + crisp light rays)."""
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
  <defs>
    <radialGradient id="bg" cx="50%" cy="38%" r="62%">
      <stop offset="0%" stop-color="#1e2942"/>
      <stop offset="55%" stop-color="#0d1220"/>
      <stop offset="100%" stop-color="#05070c"/>
    </radialGradient>
    <radialGradient id="glow" cx="50%" cy="44%" r="42%">
      <stop offset="0%" stop-color="#d8f3ff" stop-opacity="0.98"/>
      <stop offset="32%" stop-color="{accent}" stop-opacity="0.88"/>
      <stop offset="68%" stop-color="#6c5ce7" stop-opacity="0.38"/>
      <stop offset="100%" stop-color="#6c5ce7" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="ring" x1="15%" y1="10%" x2="85%" y2="90%">
      <stop offset="0%" stop-color="#9fe2ff" stop-opacity="0.9"/>
      <stop offset="50%" stop-color="{accent}" stop-opacity="0.55"/>
      <stop offset="100%" stop-color="#8b5cf6" stop-opacity="0.8"/>
    </linearGradient>
    <linearGradient id="core" x1="25%" y1="15%" x2="75%" y2="85%">
      <stop offset="0%" stop-color="#ffffff"/>
      <stop offset="55%" stop-color="#bce8ff"/>
      <stop offset="100%" stop-color="{accent}"/>
    </linearGradient>
  </defs>
  <circle cx="64" cy="64" r="60" fill="url(#bg)"/>
  <circle cx="64" cy="64" r="59" fill="none" stroke="url(#ring)" stroke-width="2.6"/>
  <circle cx="64" cy="62" r="46" fill="url(#glow)"/>
  <path d="M64 26 C66 47 72 54 96 64 C72 74 66 81 64 102 C62 81 56 74 32 64 C56 54 62 47 64 26 Z"
        fill="url(#core)"/>
  <circle cx="64" cy="64" r="10" fill="#ffffff" fill-opacity="0.96"/>
  <circle cx="48" cy="44" r="4" fill="#d9f4ff" fill-opacity="0.65"/>
</svg>"""


def lumen_pixmap(size=112, accent="#1892ff"):
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    QSvgRenderer(lumen_orb_svg(accent).encode("utf-8")).render(p, QRectF(0, 0, size, size))
    p.end()
    return pix


def lumen_icon(accent="#1892ff"):
    ic = QIcon()
    for sz in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(lumen_pixmap(sz, accent))
    return ic
