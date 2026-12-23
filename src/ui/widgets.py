"""여러 화면에서 함께 쓰는 작은 부품."""
import html
import re

from PySide6.QtCore import QEasingCurve, QEvent, QObject, QPoint, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QButtonGroup, QDialog, QDoubleSpinBox, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel,
                               QPushButton, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from core.paths import APP_NAME

from . import theme
from .theme import button  # noqa: F401  (다른 화면에서 함께 가져다 쓴다)


def label(text, name=None, wrap=False):
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def rule(vertical=False):
    f = QFrame()
    f.setObjectName("vrule" if vertical else "rule")
    return f


def row(*items, spacing=6, margins=(0, 0, 0, 0)):
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for i in items:
        if i is None:
            lay.addStretch(1)
        elif isinstance(i, int):
            lay.addSpacing(i)
        elif isinstance(i, QWidget):
            lay.addWidget(i)
        else:
            lay.addLayout(i)
    return lay


class Spin(QDoubleSpinBox):
    """입력이 끝났을 때만 알려 주고, 휠로 실수로 바뀌지 않는 숫자 칸."""
    edited = Signal(float)

    def __init__(self, lo, hi, val=0.0, step=1.0, dec=1, suffix="", tip="", width=None):
        super().__init__()
        self.setRange(lo, hi)
        self.setDecimals(dec)
        self.setSingleStep(step)
        self.setSuffix(suffix)
        self.setValue(val)
        self.setKeyboardTracking(False)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        if width:
            self.setFixedWidth(width)
        self._quiet = False
        self.valueChanged.connect(lambda v: None if self._quiet else self.edited.emit(v))

    def textFromValue(self, v):
        return f"{v:.{self.decimals()}f}".rstrip("0").rstrip(".") if self.decimals() else f"{v:.0f}"

    def show_value(self, v):
        self._quiet = True
        self.setValue(v)
        self._quiet = False

    def wheelEvent(self, e):
        e.ignore()


class Segment(QFrame):
    """서로 배타적인 아이콘/글자 단추 묶음."""
    changed = Signal(str)

    def __init__(self, items, size=21, text=False):
        super().__init__()
        self.setObjectName("seg")
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.group = QButtonGroup(self)
        self.buttons = {}
        for key, ic, tip in items:
            b = QToolButton()
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            if text:
                b.setText(ic)
            else:
                b.setProperty("iconName", ic)
                b.setProperty("iconPx", size)
                b.setIcon(theme.icon(ic, size=size))
                b.setIconSize(QSize(size, size))
            b.setSizePolicy(b.sizePolicy().Policy.Expanding, b.sizePolicy().Policy.Fixed)
            b.clicked.connect(lambda _=0, k=key: self.changed.emit(k))
            self.group.addButton(b)
            self.buttons[key] = b
            lay.addWidget(b)

    def set(self, key):
        b = self.buttons.get(key)
        if b:
            b.setChecked(True)
        else:
            self.group.setExclusive(False)
            for x in self.buttons.values():
                x.setChecked(False)
            self.group.setExclusive(True)

    def value(self):
        return next((k for k, b in self.buttons.items() if b.isChecked()), None)


def fit_screen(w, width, height, title=36):
    """창 크기를 정하되 화면(작업 표시줄 제외)을 넘지 않게 한다. 배율이 높은 노트북에서는 쓸 수 있는 높이가 짧다."""
    a = w.screen().availableGeometry()
    w.resize(min(width, a.width()), min(height, a.height() - title))


class Sheet(QDialog):
    """제목·설명·내용·확인/취소로 이루어진 기본 대화상자."""

    WIDTHS = (540, 660, 800)            # 창 크기를 세 가지로 통일한다

    def __init__(self, parent, title, desc="", ok="확인", width=540, cancel="취소", head=True):
        super().__init__(parent)
        self.scroll = None
        self.setWindowTitle(title)
        self.setFixedWidth(next((w for w in self.WIDTHS if w >= width), self.WIDTHS[-1]))
        out = QVBoxLayout(self)
        out.setContentsMargins(30, 28, 30, 26)
        out.setSpacing(16)
        if head:
            out.addWidget(label(title, "title", True))
        if desc:
            out.addWidget(spaced(desc))
        self.body = QVBoxLayout()
        self.body.setSpacing(12)
        out.addLayout(self.body, 1)
        self.warn = label("", "warn", True)
        self.warn.hide()
        out.addWidget(self.warn)
        self.ok = QPushButton(ok)
        self.ok.setObjectName("primary")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._try)
        self.ok.setMinimumWidth(104)
        self.foot = row(None, spacing=10)
        if cancel:
            c = QPushButton(cancel)
            c.setMinimumWidth(104)
            c.setAutoDefault(False)
            c.clicked.connect(self.reject)
            self.foot.addWidget(c)
        self.foot.addWidget(self.ok)
        out.addLayout(self.foot)

    def showEvent(self, e):
        super().showEvent(e)
        room = self.screen().availableGeometry().height() - 36
        if not self.scroll and self.sizeHint().height() > room:
            self._shorten(room)

    def _shorten(self, room):
        """화면보다 긴 창은 내용만 스크롤되게 해서 아래 단추가 늘 보이게 한다."""
        out = self.layout()
        i = next(k for k in range(out.count()) if out.itemAt(k).layout() is self.body)
        out.takeAt(i)
        inner = QWidget()
        self.body.setParent(None)
        inner.setLayout(self.body)
        self.body.setContentsMargins(0, 0, 14, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setObjectName("sheetscroll")
        inner.setObjectName("sheetscroll")
        self.scroll.setWidget(inner)
        out.insertWidget(i, self.scroll, 1)
        self.setMinimumHeight(0)
        self.setMaximumHeight(room)
        self.resize(self.width(), room)
        self.move(self.x(), self.screen().availableGeometry().top() + 4)

    def exec(self):
        """닫은 창은 부른 쪽의 일이 다 끝난 뒤 메모리에서 지운다.

        창이 닫히기 전(done)에 지우기를 예약하면, 부른 쪽이 값을 읽는 사이 뜨는 진행 창이나 파일 고르기 창 때문에 먼저 지워진다.
        """
        r = super().exec()
        self.deleteLater()
        return r

    def fail(self, msg):
        self.warn.setText(msg)
        self.warn.setVisible(bool(msg))
        return False

    def check(self):
        """확인을 눌렀을 때 입력을 검사한다. False면 닫지 않는다."""
        return True

    def _try(self):
        self.fail("")
        try:
            if self.check() is not False:
                self.accept()
        except ValueError as e:
            self.fail(str(e))

    def add(self, *items, **kw):
        lay = row(*items, **kw)
        self.body.addLayout(lay)
        return lay

    def field(self, text, w, width=108):
        lb = label(text)
        lb.setFixedWidth(width)
        self.add(lb, w) if isinstance(w, QWidget) else self.body.addLayout(row(lb, w))
        return w


class Alert(Sheet):
    """알림·확인 창. 어디서 띄우든 크기와 글 배열이 같다."""

    def __init__(self, parent, title, text, buttons, kind="info", detail=""):
        super().__init__(parent, title, ok=buttons[-1][0], cancel=None, head=False)
        self.setWindowTitle(APP_NAME)
        self.setMinimumHeight(216)
        self.answer = None
        ic = label("")
        ic.setPixmap(theme.pixmap({"info": "info", "ask": "ask", "warn": "warn"}[kind], theme.C["danger" if kind == "warn" else "accent"], 40))
        ic.setAlignment(Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(10)
        t = label(title, "title", True)
        col.addWidget(t)
        if text:
            col.addWidget(spaced(text))
        if detail:
            d = label(detail, "detail", True)
            d.setTextInteractionFlags(Qt.TextSelectableByMouse)
            col.addWidget(d)
        col.addStretch(1)
        self.body.addLayout(row(ic, 8, col))
        self.body.itemAt(0).layout().setStretch(2, 1)
        self.foot.removeWidget(self.ok)
        for name, key, style in buttons:
            b = self.ok if key == buttons[-1][1] else QPushButton(name)
            b.setObjectName(style)
            b.setAutoDefault(False)
            b.setMinimumWidth(104)
            b.clicked.disconnect() if b is self.ok else None
            b.clicked.connect(lambda _=0, k=key: self._done(k))
            self.foot.addWidget(b)
        main = self.ok if self.ok.objectName() == "primary" else self.foot.itemAt(self.foot.count() - 2).widget() if len(buttons) > 1 else self.ok
        main.setDefault(True)
        main.setFocus()

    def _done(self, key):
        self.answer = key
        self.accept()


def spaced(text):
    """안내 글: 한 문장씩 줄을 나누고 줄 사이를 넉넉히 띄운다."""
    t = html.escape(re.sub(r"(?<=[다요오]\.) +(?=\S)", "\n", text)).replace("\n", "<br>")
    return label(f'<div style="line-height:150%">{t}</div>', "body", True)


def choose(parent, title, text, buttons, kind="ask", detail=""):
    """buttons: [(이름, 값, 모양)]. 고른 값을 돌려주고, 창을 닫으면 None."""
    d = Alert(parent, title, text, buttons, kind, detail)
    d.exec()
    return d.answer


def ask(parent, title, text, yes="확인", no="취소", danger=False):
    return choose(parent, title, text, [(no, 0, ""), (yes, 1, "danger" if danger else "primary")], "warn" if danger else "ask") == 1


def tell(parent, title, text, detail=""):
    choose(parent, title, text, [("확인", 1, "primary")], "info", detail)


class Toast(QWidget):
    """작업이 끝났음을 화면 아래쪽에 잠깐 띄워 알린다."""

    def __init__(self, parent, over):
        super().__init__(parent)
        self.over = over            # 이 부분의 아래쪽 가운데에 띄운다
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.text = ""
        self.fx = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.fx)
        self.anim = QPropertyAnimation(self.fx, b"opacity", self)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.finished.connect(lambda: self.hide() if self.fx.opacity() < .05 else None)
        self.stay = QTimer(self, singleShot=True, interval=2200)
        self.stay.timeout.connect(lambda: self._fade(0, 260))
        self.hide()

    def show_text(self, t):
        self.text = t
        f = QFont(QApplication.font())
        f.setPixelSize(15)
        f.setWeight(QFont.Medium)
        self.setFont(f)
        r = self.over.rect()
        self.resize(min(QFontMetrics(f).horizontalAdvance(t) + 74, r.width() - 40), 62)
        self.move(self.over.mapTo(self.parentWidget(), QPoint((r.width() - self.width()) // 2, r.height() - self.height() - 26)))
        self.fx.setOpacity(self.fx.opacity() if self.isVisible() else 0)
        self.show()
        self.raise_()
        self._fade(1, 160)
        self.stay.start()

    def _fade(self, to, ms):
        self.anim.stop()
        self.anim.setDuration(ms)
        self.anim.setStartValue(self.fx.opacity())
        self.anim.setEndValue(to)
        self.anim.start()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(7, 6, -7, -9)
        p.setPen(Qt.NoPen)
        for i in range(7, 0, -1):
            p.setBrush(QColor(0, 0, 0, 7))
            p.drawRoundedRect(r.adjusted(-i, -i + 2, i, i + 2), 13 + i, 13 + i)
        p.setBrush(QColor("#2b2b30"))
        p.drawRoundedRect(r, 13, 13)
        p.drawPixmap(round(r.left() + 14), round(r.center().y() - 10), theme.pixmap("check", "#5be08d", 20))
        p.setPen(QColor("white"))
        t = r.adjusted(42, 0, -14, 0)
        p.drawText(t, Qt.AlignVCenter, self.fontMetrics().elidedText(self.text, Qt.ElideMiddle, round(t.width())))


class ElidedLabel(QLabel):
    mode = Qt.ElideMiddle

    def paintEvent(self, e):
        p = QPainter(self)
        p.drawText(self.rect(), int(self.alignment()), self.fontMetrics().elidedText(self.text(), self.mode, self.width()))

    def minimumSizeHint(self):
        return QSize(40, super().minimumSizeHint().height())


class SoftTips(QObject):
    """기본 툴팁 대신 쓰는 둥글고 부드럽게 나타나는 도움말. 단축키는 따로 구분해 보여 준다."""

    def __init__(self, app):
        super().__init__(app)
        self.tip = _Tip()
        self.owner = None
        app.installEventFilter(self)
        app.aboutToQuit.connect(lambda: app.removeEventFilter(self))

    def eventFilter(self, o, e):
        t = e.type()
        if t == QEvent.ToolTip and isinstance(o, QWidget) and o.toolTip():
            self.owner = o
            self.tip.present(o)
            return True
        if self.tip.isVisible() and t in (QEvent.Leave, QEvent.MouseButtonPress, QEvent.Wheel, QEvent.KeyPress, QEvent.WindowDeactivate, QEvent.Hide):
            if t != QEvent.Leave or o is self.owner:
                self.tip.vanish()
        return False


class _Tip(QWidget):
    PAD, SHADOW = 12, 12

    def __init__(self):
        super().__init__(None, Qt.ToolTip | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.text, self.keys = "", ""
        self.anim = QPropertyAnimation(self, b"windowOpacity", self)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.finished.connect(lambda: self.hide() if self.windowOpacity() < .05 else None)
        self.stay = QTimer(self, singleShot=True, interval=6000)
        self.stay.timeout.connect(self.vanish)

    def present(self, w):
        t = w.toolTip()
        m = re.fullmatch(r"(.*?)\s*\(((?:Ctrl|Shift|Alt|F\d|[A-Z])[^()]*)\)", t, re.S)
        self.text, self.keys = (m.group(1), m.group(2)) if m else (t, "")
        f = QFont(QApplication.font())
        f.setPixelSize(13)
        self.setFont(f)
        fm = QFontMetrics(f)
        r = fm.boundingRect(QRect(0, 0, 320, 400), Qt.TextWordWrap, self.text)
        self.kw = fm.horizontalAdvance(self.keys) + 14 if self.keys else 0
        self.tw = r.width() + 2
        wide = self.tw + 2 * self.PAD + (self.kw + 9 if self.keys else 0)
        self.resize(wide + 2 * self.SHADOW, r.height() + 17 + 2 * self.SHADOW)
        c = w.mapToGlobal(QPoint(w.width() // 2, w.height()))
        area = (w.screen() or QApplication.primaryScreen()).availableGeometry()
        x = max(area.left() - self.SHADOW + 6, min(c.x() - self.width() // 2, area.right() - self.width() + self.SHADOW - 6))
        y = c.y() - self.SHADOW + 7
        if y + self.height() - self.SHADOW > area.bottom():
            y = w.mapToGlobal(QPoint(0, 0)).y() - self.height() + self.SHADOW - 7
        self.move(x, y)
        self.anim.stop()
        if not self.isVisible():
            self.setWindowOpacity(0)
            self.show()
        self.update()
        self._fade(1, 150)
        self.stay.start()

    def _fade(self, to, ms):
        self.anim.setDuration(ms)
        self.anim.setStartValue(self.windowOpacity())
        self.anim.setEndValue(to)
        self.anim.start()

    def vanish(self):
        self.stay.stop()
        self._fade(0, 110)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(self.SHADOW, self.SHADOW, -self.SHADOW, -self.SHADOW)
        p.setPen(Qt.NoPen)
        for i in range(self.SHADOW, 0, -1):         # 퍼지는 그림자
            p.setBrush(QColor(0, 0, 0, 3))
            p.drawRoundedRect(r.adjusted(-i, -i + 3, i, i + 3), 9 + i, 9 + i)
        p.setPen(QPen(QColor(theme.C["line"]), 1))
        p.setBrush(QColor(theme.C["menu"]))
        p.drawRoundedRect(r.adjusted(.5, .5, -.5, -.5), 9, 9)
        p.setPen(QColor(theme.C["text"]))
        p.drawText(QRectF(r.left() + self.PAD, r.top(), self.tw, r.height()), Qt.AlignVCenter | Qt.TextWordWrap, self.text)
        if self.keys:
            k = QRectF(r.right() - self.PAD - self.kw + 2, r.center().y() - 10.5, self.kw, 21)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.C["seg"]))
            p.drawRoundedRect(k, 5, 5)
            p.setPen(QColor(theme.C["sub"]))
            p.drawText(k, Qt.AlignCenter, self.keys)


class NoWheel(QWidget):
    """콤보·슬라이더 위에서 휠을 굴려도 값이 바뀌지 않게 하는 필터."""

    def eventFilter(self, o, e):
        if e.type() == QEvent.Wheel and not o.hasFocus():
            e.ignore()
            return True
        return False
