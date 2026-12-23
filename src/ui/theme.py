"""색·글꼴·아이콘·공통 위젯. 밝은/어두운 화면을 모두 지원한다."""
from PySide6.QtCore import QByteArray, QRectF, QSize, Qt, QTranslator
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QImage, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QToolButton

from core.paths import ASSETS

LIGHT = {
    "bg": "#f4f4f6", "panel": "#fafafb", "bar": "#fcfcfd", "canvas": "#e6e6ea", "line": "#dcdce1", "text": "#1d1d1f",
    "sub": "#74747a", "field": "#ffffff", "fieldline": "#d2d2d8", "hover": "#ebebef", "press": "#dfdfe5", "accent": "#0a72e8",
    "accent2": "#0862c9", "soft": "#e1eefd", "danger": "#d9342b", "good": "#1a8f3c", "seg": "#e7e7ec", "segon": "#ffffff", "menu": "#ffffff",
}
DARK = {
    "bg": "#1f1f22", "panel": "#26262a", "bar": "#2a2a2e", "canvas": "#17171a", "line": "#38383e", "text": "#f2f2f4",
    "sub": "#9c9ca4", "field": "#1c1c1f", "fieldline": "#45454c", "hover": "#36363b", "press": "#424249", "accent": "#3b93ff",
    "accent2": "#2a80ea", "soft": "#213a58", "danger": "#ff6257", "good": "#3ecf68", "seg": "#1c1c1f", "segon": "#47474e", "menu": "#2c2c30",
}
C = dict(LIGHT)

# 24×24 선 아이콘
_P = {
    "open": "M3 7.5A1.5 1.5 0 0 1 4.5 6H9l2 2.2h8.5A1.5 1.5 0 0 1 21 9.7v8.8a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5z",
    "save": "M12 4v11M7.8 11 12 15.2 16.2 11M5 19.5h14",
    "undo": "M8.5 5 4.5 9l4 4M4.5 9H14a5.5 5.5 0 0 1 0 11h-3",
    "redo": "M15.5 5l4 4-4 4M19.5 9H10a5.5 5.5 0 0 0 0 11h3",
    "cursor": "M6 4.5 18.5 11l-5.3 1.7L10.7 18z",
    "edit": "M5 7V5h11v2M10.500 5v13M8.500 18h4M15 19.800l.6-2.600 4.300-4.300 2 2-4.300 4.300z",
    "textbox": "M4 6.500V4h2.500M17.500 4H20v2.500M20 17.500V20h-2.500M6.500 20H4v-2.500M8.500 9V8h7v1M12 8v8M10.700 16h2.600",
    "highlight": "M9 14.500 6.500 17l.3 1.700h3.700l1.700-1.500M9 14.500l7.600-9.300 3.300 2.800-7.700 9.200zM5 21h14",
    "underline": "M7.500 4.500V11a4.500 4.500 0 0 0 9 0V4.500M6 20h12",
    "strike": "M16.500 7.500C16 5.700 14.300 4.700 12 4.700c-2.600 0-4.400 1.300-4.400 3.400 0 1.700 1.200 2.700 3.200 3.300M4 12h16M7.200 16c.5 2 2.300 3.300 4.900 3.300 2.700 0 4.600-1.300 4.600-3.500 0-.6-.1-1.100-.4-1.500",
    "note": "M5 5.500h14a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1h-6.500L8.500 20v-3.500H5a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1zM8 9.500h8M8 12.500h5",
    "shape": "M4.500 4.500h9v9h-9zM19.500 15a4.800 4.800 0 1 1-9.600 0 4.800 4.800 0 0 1 9.600 0z",
    "rect": "M4.500 6h15v12h-15z", "ellipse": "M20.500 12c0 3.600-3.800 6.500-8.500 6.500S3.500 15.600 3.500 12 7.300 5.500 12 5.500s8.500 2.900 8.500 6.500z",
    "line": "M5 19 19 5", "arrow": "M5 19 19 5M10.500 5H19v8.500", "pen": "M4 18c2.500-7 5-10.500 7-10.500 2.500 0-1.500 8 1 8 2 0 3-3.500 5-3.500 1.500 0 1 3 3 3",
    "image": "M4.500 5h15a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1h-15a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1zM4 16.500l4.800-4.700 4 4 2.700-2.700 5 4.900M16.800 9.300a1.300 1.300 0 1 1-2.600 0 1.300 1.300 0 0 1 2.600 0z",
    "sign": "M4 16.500c3-1 6-9.500 8-9.500s-2.500 9 0 9 2.500-3.500 4.500-3.500c1.500 0 .5 3 3.500 3M4 20.500h16",
    "table": "M4 5h16v14H4zM4 9.700h16M4 14.300h16M9.500 5v14M14.800 5v14",
    "redact": "M4 5.500h16M4 18.500h9M4 9h16v6H4z", "crop": "M7.500 3v13.500H21M3 7.500h13.500V21",
    "search": "M16.500 10.500a6 6 0 1 1-12 0 6 6 0 0 1 12 0zM15 15l5 5", "pages": "M7.500 3.500h11v14h-11zM5.500 6.500v14h10.500",
    "outline": "M8.500 6H20M8.500 12H20M8.500 18H20M4 6h.5M4 12h.5M4 18h.5", "history": "M4.500 12a7.500 7.500 0 1 0 2.300-5.400L4.500 9M4.500 4.500V9H9M12 8v4.500l3 1.800",
    "lock": "M6.500 10.500h11a1 1 0 0 1 1 1v7a1 1 0 0 1-1 1h-11a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1zM8.500 10.500V8a3.500 3.500 0 0 1 7 0v2.500",
    "plus": "M12 5v14M5 12h14", "minus": "M5 12h14", "close": "M7 7l10 10M17 7 7 17", "trash": "M5 7h14M10 7V4.500h4V7M7 7l.8 12.500h8.400L17 7M10.500 10.500v6M13.500 10.500v6",
    "copy": "M9 8.500h10.500v11H9zM15 8.500V4.500H4.500v11H9", "rotl": "M8 4 4.500 7.500 8 11M4.500 7.500H14a6 6 0 0 1 0 12h-3", "rotr": "M16 4l3.500 3.500L16 11M19.500 7.500H10a6 6 0 0 0 0 12h3",
    "bold": "M7.500 5h5a3.400 3.400 0 0 1 0 6.800h-5zM7.500 11.800h5.800a3.600 3.600 0 0 1 0 7.200H7.500z", "italic": "M10 5h7M7 19h7M14 5l-4 14",
    "sup": "M4.500 7.500l8 10M12.500 7.500l-8 10M16 5.500c.3-1 1-1.500 2-1.500 1.200 0 2 .7 2 1.700 0 1.600-2.500 2-4 4.300h4.200", "sub": "M4.500 5.500l8 10M12.500 5.500l-8 10M16 15.500c.3-1 1-1.500 2-1.500 1.200 0 2 .7 2 1.700 0 1.600-2.500 2-4 4.300h4.200",
    "al": "M4 6h16M4 10h10M4 14h16M4 18h10", "ac": "M4 6h16M7 10h10M4 14h16M7 18h10", "ar": "M4 6h16M10 10h10M4 14h16M10 18h10", "aj": "M4 6h16M4 10h16M4 14h16M4 18h16",
    "vt": "M4 4.500h16M12 20V9M8.500 12 12 8.500l3.500 3.500", "vm": "M4 12h16M12 3v5.500M9.500 6.500 12 9l2.500-2.500M12 21v-5.500M9.500 17.500 12 15l2.500 2.500", "vb": "M4 19.500h16M12 4v11M8.500 12l3.500 3.500 3.500-3.500",
    "up": "M6 15l6-6 6 6", "down": "M6 9l6 6 6-6", "left": "M15 6l-6 6 6 6", "right": "M9 6l6 6-6 6", "more": "M6 12h.01M12 12h.01M18 12h.01",
    "sidebar": "M4.500 5h15a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1h-15a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1zM9.500 5v14",
    "bookmark": "M7 4.500h10v15l-5-3.800-5 3.800z",
    "check": "M5 12.500l4.500 4.500L19 7.500", "stamp": "M9.500 13.500c.5-2-1.500-3.500-1.500-5.500a4 4 0 0 1 8 0c0 2-2 3.500-1.500 5.500M5 17v-2.500a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1V17zM5 20h14",
    "compress": "M12 3v6M9.500 6.500 12 9l2.500-2.500M12 21v-6M9.500 17.500 12 15l2.500 2.500M4 12h16", "convert": "M5 9h13M15 5.500 18.500 9 15 12.500M19 15H6M9 11.500 5.500 15 9 18.500",
    "merge": "M5 4.500v4c0 3 7 2.500 7 6v5M19 4.500v4c0 3-7 2.500-7 6M9 17l3 3 3-3", "split": "M12 4.500v4c0 3.500-7 3-7 6v4M12 8.500c0 3.500 7 3 7 6v4M2.500 16 5 18.500 7.500 16M16.500 16l2.500 2.500 2.500-2.500",
    "ocr": "M4 8V5.500A1.500 1.500 0 0 1 5.500 4H8M16 4h2.500A1.500 1.500 0 0 1 20 5.500V8M20 16v2.500a1.500 1.500 0 0 1-1.500 1.500H16M8 20H5.500A1.500 1.500 0 0 1 4 18.500V16M8.500 16l3.500-8.500 3.500 8.500M9.800 13h4.400",
    "compare": "M4 5h7v14H4zM13 5h7v14h-7M6 9h3M6 12h3M15 9h3M15 12h3M15 15h3", "watermark": "M12 4c3 3.800 5.500 6.800 5.500 10a5.500 5.500 0 0 1-11 0c0-3.200 2.500-6.200 5.500-10z",
    "eye": "M3 12c2.200-4 5.300-6 9-6s6.800 2 9 6c-2.200 4-5.300 6-9 6s-6.800-2-9-6zM14.500 12a2.500 2.500 0 1 1-5 0 2.500 2.500 0 0 1 5 0z",
    "swap": "M4 8.500h14M14.500 5 18 8.500 14.500 12M20 15.500H6M9.500 12 6 15.500 9.500 19",
    "file": "M7 3.500h7.500L19 8v12a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4.500a1 1 0 0 1 1-1zM14 3.500V8.500h5M12.500 11.500v6M9.500 14.500h6",
    "panes": "M4 5h16v14H4zM12 5v14", "panes3": "M3 5h18v14H3zM9 5v14M15 5v14", "ask": "M20 12a8 8 0 1 1-16 0 8 8 0 0 1 16 0zM9.900 9.700a2.200 2.200 0 1 1 3.200 2c-.8.4-1.100.9-1.100 1.600M12 16h.01",
    "warn": "M12 4.500 20.500 19h-17zM12 10v4.200M12 16.600h.01",
    "info": "M20 12a8 8 0 1 1-16 0 8 8 0 0 1 16 0zM12 11v5M12 8h.01", "print": "M7 9V4.500h10V9M7 16.500H5a1 1 0 0 1-1-1V10a1 1 0 0 1 1-1h14a1 1 0 0 1 1 1v5.500a1 1 0 0 1-1 1h-2M7 14h10v6H7z",
}
_cache = {}


def pixmap(name, color, size=20, dpr=2.0):
    key = (name, color, size, dpr)
    if key not in _cache:
        w = 1.6 if name not in ("more", "outline") else 2.0
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{_P[name]}" fill="none" stroke="{color}" '
               f'stroke-width="{w}" stroke-linecap="round" stroke-linejoin="round"/></svg>')
        pm = QPixmap(QSize(round(size * dpr), round(size * dpr)))
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, pm.width(), pm.height()))
        p.end()
        pm.setDevicePixelRatio(dpr)
        _cache[key] = pm
    return _cache[key]


def icon(name, color=None, size=20):
    ic = QIcon()
    ic.addPixmap(pixmap(name, color or C["text"], size), QIcon.Normal, QIcon.Off)
    ic.addPixmap(pixmap(name, color or C["accent"], size), QIcon.Normal, QIcon.On)
    faint = pixmap(name, C["fieldline"] if color is None else color, size)
    ic.addPixmap(faint, QIcon.Disabled, QIcon.Off)
    ic.addPixmap(faint, QIcon.Disabled, QIcon.On)
    return ic


def app_icon():
    return QIcon(str(ASSETS / "app.ico"))


def button(name, tip, slot=None, checkable=False, text=None, size=22):
    b = QToolButton()
    b.setObjectName("tool")
    b.setProperty("iconName", name)
    b.setProperty("iconPx", size)
    b.setIcon(icon(name, size=size))
    b.setIconSize(QSize(size, size))
    b.setToolTip(tip)
    b.setAccessibleName(tip)
    b.setCheckable(checkable)
    b.setFocusPolicy(Qt.TabFocus)
    if text:
        b.setText(text)
        b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
    if slot:
        b.clicked.connect(slot)
    return b


def refresh_icons(root):
    for b in root.findChildren(QToolButton):
        n = b.property("iconName")
        if n:
            b.setIcon(icon(n, size=b.property("iconPx") or 22))


def korean(app):
    """색상 선택처럼 Qt가 만드는 창도 한국어로 보이게 한다."""
    t = QTranslator(app)
    if t.load(str(ASSETS / "qtbase_ko.qm")):
        app.installTranslator(t)


def load_fonts():
    for f in (ASSETS / "fonts").glob("*.otf"):
        QFontDatabase.addApplicationFont(str(f))


_SYSTEM_FONT = ("QMenu", "QMenuBar", "QMessageBox", "QAbstractItemView", "QHeaderView", "QStatusBar", "QTipLabel")


def apply(app: QApplication, mode="auto"):
    dark = mode == "dark" or (mode == "auto" and app.styleHints().colorScheme() == Qt.ColorScheme.Dark)
    C.update(DARK if dark else LIGHT)
    app.setStyle("Fusion")
    f = QFont()
    f.setFamilies(["Pretendard"])      # 여러 개를 적으면 시작할 때 모두 읽는다. 없는 글자는 Qt가 알아서 다른 글꼴로 그린다
    f.setPixelSize(14)
    app.setFont(f)
    for c in _SYSTEM_FONT:          # 윈도우가 종류별로 정한 글꼴 대신 같은 글꼴을 쓴다
        app.setFont(f, c)
    p = QPalette()
    for role, key in ((QPalette.Window, "bg"), (QPalette.WindowText, "text"), (QPalette.Base, "field"), (QPalette.AlternateBase, "panel"),
                      (QPalette.Text, "text"), (QPalette.Button, "panel"), (QPalette.ButtonText, "text"), (QPalette.Highlight, "accent"),
                      (QPalette.ToolTipBase, "menu"), (QPalette.ToolTipText, "text"), (QPalette.PlaceholderText, "sub")):
        p.setColor(role, QColor(C[key]))
    p.setColor(QPalette.HighlightedText, QColor("white"))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(C["sub"]))
    app.setPalette(p)
    chk = _asset("check", "#ffffff")
    app.setStyleSheet(QSS.replace("@down", _asset("down", C["sub"])).replace("@up", _asset("up", C["sub"])).replace("@check", chk)
                      % C)
    return dark


def _asset(name, color):
    """스타일시트에서 쓸 작은 그림을 파일로 만들어 경로를 돌려준다."""
    from core.paths import data_file
    f = data_file(f"ui_{name}_{color[1:]}.png")
    if not f.exists():
        im = QImage(32, 32, QImage.Format_ARGB32)
        im.fill(Qt.transparent)
        p = QPainter(im)
        p.drawPixmap(0, 0, 32, 32, pixmap(name, color, 16, 2.0))
        p.end()
        im.save(str(f))
    return f.as_posix()


QSS = """
* { outline: 0; }
QMainWindow, QDialog { background: %(bg)s; }
QMenuBar, QMenu, QAbstractItemView, QHeaderView, QStatusBar { font-family: "Pretendard"; font-size: 14px; }
QMenuBar { background: %(bar)s; padding: 3px 8px; }
QMenuBar::item { padding: 6px 11px; border-radius: 5px; background: transparent; }
QMenuBar::item:selected { background: %(hover)s; }
QMenu { background: %(menu)s; border: 1px solid %(line)s; border-radius: 8px; padding: 5px; }
QMenu::item { padding: 8px 30px 8px 14px; border-radius: 6px; }
QMenu::icon { padding-left: 10px; }
QMenu::item:selected { background: %(accent)s; color: white; }
QMenu::item:disabled { color: %(sub)s; background: transparent; }
QMenu::separator { height: 1px; background: %(line)s; margin: 5px 9px; }
#toolbar { background: %(bar)s; border-bottom: 1px solid %(line)s; }
#statusbar { background: %(bar)s; border-top: 1px solid %(line)s; }
#sidebar { background: %(panel)s; border-right: 1px solid %(line)s; }
#options { background: %(panel)s; border-bottom: 1px solid %(line)s; }
#options QLineEdit, #options QComboBox, #options QDoubleSpinBox { padding: 4px 8px; }
QPushButton[slim="true"] { padding: 5px 14px; font-size: 13px; }
#drop { border: 1px solid %(fieldline)s; border-radius: 7px; background: %(field)s; padding: 6px 8px 6px 10px; font-size: 13px; }
#drop:hover, #drop:focus { border-color: %(accent)s; }
QScrollArea { border: 0; }
#head { font-weight: 600; font-size: 15px; }
#title { font-weight: 600; font-size: 19px; }
#hero { font-weight: 600; font-size: 26px; }
#sub { color: %(sub)s; font-size: 13px; }
#body { font-size: 15px; }
#detail { background: %(field)s; border: 1px solid %(line)s; border-radius: 9px; padding: 11px 13px; font-size: 14px; }
#warn { color: %(danger)s; font-size: 14px; }
#panehead { background: %(panel)s; border-bottom: 2px solid %(line)s; }
#panehead[on="true"] { background: %(soft)s; border-bottom: 2px solid %(accent)s; }
#panename { border: 0; border-radius: 7px; background: transparent; padding: 7px 10px; font-size: 14px; font-weight: 500; text-align: left; }
#panename:hover { background: %(hover)s; }
#panename::menu-indicator { image: url(@down); width: 11px; height: 11px; subcontrol-origin: padding; subcontrol-position: right center; right: 9px; }
#card { background: %(field)s; border: 1px solid %(line)s; border-radius: 9px; }
#rule { background: %(line)s; max-height: 1px; min-height: 1px; border: 0; }
#vrule { background: %(line)s; max-width: 1px; min-width: 1px; border: 0; }
QToolButton#tool { border: 0; border-radius: 8px; padding: 7px; background: transparent; font-size: 13px; }
QToolButton#tool:hover { background: %(hover)s; }
QToolButton#tool:pressed { background: %(press)s; }
QToolButton#tool:checked { background: %(soft)s; color: %(accent)s; }
QToolButton#tool:focus:!hover { background: %(hover)s; }
QToolButton#tool:disabled { color: %(sub)s; }
QToolButton#tool::menu-indicator { image: none; width: 0; }
QToolButton#tool[popupMode="1"] { padding-right: 18px; }
QToolButton#tool::menu-button { border: 0; width: 17px; border-top-right-radius: 7px; border-bottom-right-radius: 7px; }
QToolButton#tool::menu-button:hover { background: %(press)s; }
QToolButton#tool::menu-arrow { image: url(@down); width: 10px; height: 10px; }
QPushButton { background: %(field)s; border: 1px solid %(fieldline)s; border-radius: 8px; padding: 8px 18px; min-height: 20px; }
QPushButton:hover { background: %(hover)s; }
QPushButton:pressed { background: %(press)s; }
QPushButton:focus { border-color: %(accent)s; }
QPushButton:disabled { color: %(sub)s; background: transparent; }
QPushButton#primary { background: %(accent)s; border-color: %(accent)s; color: white; font-weight: 500; }
QPushButton#primary:hover, QPushButton#primary:focus { background: %(accent2)s; }
QPushButton#primary:disabled { background: %(press)s; border-color: %(press)s; color: %(sub)s; }
QPushButton#danger { color: %(danger)s; }
QDialog QPushButton { min-height: 24px; font-size: 14px; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QDateTimeEdit { background: %(field)s; border: 1px solid %(fieldline)s;
  border-radius: 7px; padding: 6px 9px; min-height: 20px; selection-background-color: %(accent)s; selection-color: white; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus, QDateTimeEdit:focus { border-color: %(accent)s; }
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled { color: %(sub)s; background: %(bg)s; }
QSpinBox::up-button, QDoubleSpinBox::up-button, QDateTimeEdit::up-button { subcontrol-position: top right; width: 16px; border: 0; }
QSpinBox::down-button, QDoubleSpinBox::down-button, QDateTimeEdit::down-button { subcontrol-position: bottom right; width: 16px; border: 0; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow, QDateTimeEdit::up-arrow { image: url(@up); width: 9px; height: 9px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow, QDateTimeEdit::down-arrow { image: url(@down); width: 9px; height: 9px; }
QComboBox::drop-down, QDateTimeEdit::drop-down { border: 0; width: 20px; }
QComboBox::down-arrow, QDateTimeEdit::down-arrow { image: url(@down); width: 11px; height: 11px; }
QComboBox QAbstractItemView { background: %(menu)s; border: 1px solid %(line)s; selection-background-color: %(accent)s; selection-color: white; }
QCheckBox, QRadioButton { spacing: 9px; min-height: 24px; }
QCheckBox::indicator, QRadioButton::indicator { width: 18px; height: 18px; border: 1px solid %(fieldline)s; background: %(field)s; border-radius: 5px; }
QRadioButton::indicator { border-radius: 9px; }
QCheckBox::indicator:checked { background: %(accent)s; border-color: %(accent)s; image: url(@check); }
QRadioButton::indicator:checked { background: %(field)s; border: 6px solid %(accent)s; width: 8px; height: 8px; border-radius: 10px; }
QCheckBox:focus, QRadioButton:focus { color: %(accent)s; }
QSlider { min-height: 24px; }
QSlider::groove:horizontal { height: 4px; border-radius: 2px; background: %(press)s; }
QSlider::sub-page:horizontal { background: %(accent)s; border-radius: 2px; }
QSlider::handle:horizontal { width: 18px; height: 18px; margin: -8px 0; border-radius: 10px; background: white; border: 1px solid %(fieldline)s; }
QListView, QTreeView, QTableView { background: transparent; border: 0; show-decoration-selected: 1; }
QDialog QListView, QDialog QTreeView { background: %(field)s; border: 1px solid %(line)s; border-radius: 8px; padding: 4px; }
QListView::item, QTreeView::item { padding: 8px 8px; border-radius: 7px; color: %(text)s; }
QTreeView::item { border-radius: 0; }
QListView::item:hover, QTreeView::item:hover { background: %(hover)s; }
QListView::item:selected, QTreeView::item:selected { background: %(soft)s; color: %(text)s; }
#grid { background: %(field)s; border: 1px solid %(line)s; border-radius: 0; gridline-color: %(line)s; }
#grid::item { padding: 4px 8px; }
#grid::item:selected { background: %(soft)s; color: %(text)s; }
#grid QTableCornerButton::section { background: %(panel)s; border: 0; }
QHeaderView::section { background: transparent; color: %(sub)s; border: 0; border-bottom: 1px solid %(line)s; padding: 4px 6px; }
QScrollBar:vertical { width: 11px; background: transparent; margin: 0; }
QScrollBar:horizontal { height: 11px; background: transparent; margin: 0; }
QScrollBar::handle { background: rgba(130,130,140,110); border-radius: 4px; margin: 2px; }
QScrollBar::handle:vertical { min-height: 34px; } QScrollBar::handle:horizontal { min-width: 34px; }
QScrollBar::handle:hover { background: rgba(130,130,140,180); }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { background: transparent; width: 0; height: 0; }
QTabBar { background: %(bg)s; qproperty-drawBase: 0; }
QTabBar::tab { background: transparent; color: %(sub)s; padding: 8px 14px; margin: 5px 2px 5px 3px; border-radius: 8px; max-width: 260px; }
QTabBar::tab:selected { background: %(segon)s; color: %(text)s; }
QTabBar::tab:hover:!selected { background: %(hover)s; }
#seg { background: %(seg)s; border-radius: 9px; }
#seg QToolButton { border: 0; border-radius: 7px; padding: 6px; margin: 3px; background: transparent; }
#seg QToolButton:checked { background: %(segon)s; color: %(accent)s; }
#seg QToolButton:hover:!checked { background: %(hover)s; }
#seg QToolButton:focus:!checked { background: %(hover)s; }
QProgressBar { background: %(press)s; border: 0; border-radius: 3px; max-height: 6px; min-height: 6px; }
QProgressBar::chunk { background: %(accent)s; border-radius: 3px; }
#tile { background: %(field)s; border: 1px solid %(line)s; border-radius: 14px; padding: 16px 10px 13px 10px; font-size: 15px; font-weight: 500; }
#tile:hover, #tile:focus { border-color: %(accent)s; background: %(soft)s; }
#tile:pressed { background: %(press)s; }
#tile[main="true"] { background: %(accent)s; border-color: %(accent)s; color: white; }
#tile[main="true"]:hover, #tile[main="true"]:focus { background: %(accent2)s; }
#slot { background: %(field)s; border: 1.5px dashed %(fieldline)s; border-radius: 12px; }
#slot[filled="true"] { border: 1.5px solid %(accent)s; }
#link { border: 0; background: transparent; color: %(accent)s; padding: 4px 6px; }
#link:hover { background: %(hover)s; }
QSplitter::handle { background: %(bg)s; }
QSplitter::handle:hover, QSplitter::handle:pressed { background: %(accent)s; }
QGraphicsView { background: %(canvas)s; border: 0; }
"""
