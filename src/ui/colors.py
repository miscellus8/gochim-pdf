"""색을 고르는 부품: 색 단추, 자주 쓰는 색 묶음, 색 고르기 창, 화면에서 색 따오기."""
from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QConicalGradient, QImage, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QApplication, QFrame, QGridLayout, QLineEdit, QPushButton, QToolButton, QVBoxLayout, QWidget

from core.paths import settings

from . import theme
from .widgets import Spin, label, row

BASIC = ["#000000", "#48484a", "#8e8e93", "#c7c7cc", "#ffffff", "#ff3b30", "#ff9500", "#ffcc00", "#34c759", "#00a3a3", "#0a7aff", "#5856d6",
         "#af52de", "#ff2d55", "#a2845e"]
KEEP = 16           # 사용자 정의 색상 칸 수


def parse(t):
    """#RRGGBB 또는 255, 0, 0 형식의 글을 색으로 바꾼다. 알 수 없으면 빈 글."""
    t = t.strip()
    if "," in t:
        try:
            r, g, b = (max(0, min(255, int(v))) for v in t.strip("rgbRGB() ").split(","))
            return QColor(r, g, b).name()
        except ValueError:
            return ""
    c = QColor("#" + t.lstrip("#"))
    return c.name() if c.isValid() else ""


class Panel(QFrame):
    """단추 아래로 펼쳐지는 둥근 창."""

    def __init__(self, owner):
        super().__init__(owner, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.owner = owner
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setLayoutDirection(Qt.LeftToRight)

    def popup(self):
        self.adjustSize()
        self.place()
        self.show()

    def place(self):
        """화면 밖으로 나가지 않게 단추 아래(자리가 없으면 위)에 놓는다."""
        o, a = self.owner, self.owner.screen().availableGeometry()
        p, up = o.mapToGlobal(QPoint(0, o.height() + 5)), o.mapToGlobal(QPoint(0, -5))
        y = p.y() if p.y() + self.height() <= a.bottom() - 6 else max(a.top() + 6, min(up.y() - self.height(), a.bottom() - 6 - self.height()))
        self.move(max(a.left() + 6, min(p.x(), a.right() - self.width() - 6)), y)

    def mousePressEvent(self, e):
        # 펼친 단추를 다시 누르면 닫히기만 하고 곧바로 다시 열리지 않게 한다
        o = self.owner
        self.setAttribute(Qt.WA_NoMouseReplay, QRect(o.mapToGlobal(QPoint()), o.size()).contains(e.globalPosition().toPoint()))
        super().mousePressEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(theme.C["fieldline"]), 1))
        p.setBrush(QColor(theme.C["menu"]))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 12, 12)


def _fill(p, r, c):
    p.setPen(QPen(QColor(theme.C["fieldline"]), 1))
    p.setBrush(QColor(c) if c else QColor("white"))
    p.drawRoundedRect(r, 5, 5)
    if not c:
        p.setPen(QPen(QColor("#ff3b30"), 1.6))
        p.drawLine(r.bottomLeft(), r.topRight())


class _Cell(QToolButton):
    """색 한 칸."""

    def __init__(self, c, w=32, h=30):
        super().__init__()
        self.setFixedSize(w, h)
        self.setStyleSheet("border:0")
        self.put(c)

    def put(self, c):
        self.c = c
        self.setEnabled(bool(c))
        self.setToolTip(c)
        self.setAccessibleName(f"색상 {c}")
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5)
        if self.c:
            _fill(p, r, self.c)
            if self.hasFocus() or self.underMouse():
                p.setPen(QPen(QColor(theme.C["accent"]), 1.8))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(r, 5, 5)
        else:
            p.setPen(QPen(QColor(theme.C["fieldline"]), 1, Qt.DotLine))
            p.drawRoundedRect(r, 4, 4)


class _Area(QWidget):
    """끌어서 고르는 영역. 끄는 동안 moved, 손을 떼면 done."""
    moved = Signal(float, float)
    done = Signal()
    M = 7               # 손잡이가 잘리지 않게 두는 여백

    def __init__(self, w, h, tip):
        super().__init__()
        self.setFixedSize(w + 2 * self.M, h + 2 * self.M)
        self.setAccessibleName(tip)
        self.setFocusPolicy(Qt.TabFocus)
        self.x_ = self.y_ = 0.0

    def box(self):
        return QRectF(self.rect()).adjusted(self.M, self.M, -self.M, -self.M)

    def _to(self, x, y):
        self.x_, self.y_ = max(0., min(1., x)), max(0., min(1., y))
        self.update()
        self.moved.emit(self.x_, self.y_)

    def mousePressEvent(self, e):
        self.mouseMoveEvent(e)

    def mouseMoveEvent(self, e):
        r, p = self.box(), e.position()
        self._to((p.x() - r.x()) / r.width(), (p.y() - r.y()) / r.height())

    def mouseReleaseEvent(self, e):
        self.done.emit()

    def keyPressEvent(self, e):
        d = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}.get(e.key())
        if not d:
            return super().keyPressEvent(e)
        self._to(self.x_ + d[0] / 60, self.y_ + d[1] / 60)

    def keyReleaseEvent(self, e):
        if not e.isAutoRepeat() and e.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            self.done.emit()

    def _edge(self, p, r):
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(theme.C["accent" if self.hasFocus() else "fieldline"]), 1))
        p.drawRoundedRect(r, 5, 5)


class _Square(_Area):
    """가로는 색상, 세로는 채도인 정사각형."""

    def paintEvent(self, e):
        p, r = QPainter(self), self.box()
        p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(r.topLeft(), r.topRight())
        for i in range(7):
            g.setColorAt(i / 6, QColor.fromHsvF((1 - i / 6) % 1, 1, 1))
        w = QLinearGradient(r.topLeft(), r.bottomLeft())
        w.setColorAt(0, QColor(255, 255, 255, 0))
        w.setColorAt(1, QColor(255, 255, 255))
        p.setPen(Qt.NoPen)
        for b in (g, w):
            p.setBrush(b)
            p.drawRoundedRect(r, 5, 5)
        self._edge(p, r)
        m = QPointF(r.x() + self.x_ * r.width(), r.y() + self.y_ * r.height())
        p.setBrush(QColor.fromHsvF((1 - self.x_) % 1, 1 - self.y_, 1))
        for c, w, d in (("#50000000", 1, 7), ("#ffffff", 2, 5.6)):
            p.setPen(QPen(QColor(c), w))
            p.drawEllipse(m, d, d)


class _Depth(_Area):
    """색의 진하기를 고르는 세로 막대. 위가 밝고 아래가 어둡다."""
    top = QColor("red")

    def paintEvent(self, e):
        p, r = QPainter(self), self.box()
        p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, self.top)
        g.setColorAt(1, QColor("black"))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawRoundedRect(r, 5, 5)
        self._edge(p, r)
        y = r.y() + self.y_ * r.height()
        p.setPen(QPen(QColor(0, 0, 0, 120), 1))
        p.setBrush(QColor("white"))
        p.drawRoundedRect(QRectF(r.x() - 3.5, y - 4, r.width() + 7, 8), 4, 4)


class _Now(QWidget):
    """지금 고른 색."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(36, 34)
        self.c = "#000000"

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        _fill(p, QRectF(self.rect()).adjusted(1, 1, -1, -1), self.c)


class Picker(Panel):
    """기본 색 옆에 색상·채도 정사각형과 진하기 막대를 두고, 나머지는 '더보기'에 접어 둔 창."""
    picked = Signal(str)

    def __init__(self, owner, none):
        super().__init__(owner)
        self.h, self.s, self.v, self.sent, self.busy = 0., 1., 1., "", False
        self.wait = QTimer(self, singleShot=True, interval=250)
        self.wait.timeout.connect(self._send)
        cells = QGridLayout()
        cells.setSpacing(4)
        for i, c in enumerate(BASIC):
            b = _Cell(c)
            b.clicked.connect(lambda _=0, c=c: self._choose(c))
            cells.addWidget(b, i // 5, i % 5)
        self.now, self.hex = _Now(), QLineEdit()
        self.hex.setFixedWidth(134)
        self.hex.setToolTip("#RRGGBB 또는 255, 0, 0 형식으로 입력하고 Enter")
        self.hex.setAccessibleName("색상 값")
        self.hex.returnPressed.connect(self._typed)
        self.more = QPushButton("더보기")
        self.more.setCheckable(True)
        self.more.setToolTip("화면 색상 선택, 사용자 정의 색상, 숫자로 고르기")
        self.more.toggled.connect(self._expand)
        nb = [QPushButton("없음")] if none else []
        for b in nb:
            b.clicked.connect(lambda: self._choose(""))
        for b in (self.more, *nb):
            b.setProperty("slim", True)
        self.square, self.depth = _Square(196, 176, "색상과 채도"), _Depth(16, 176, "색의 진하기")
        self.square.moved.connect(lambda x, y: self._hsv(1 - x, 1 - y, self.v))
        self.depth.moved.connect(lambda x, y: self._hsv(self.h, self.s, 1 - y))
        for a in (self.square, self.depth):
            a.done.connect(self._send)
        left = QVBoxLayout()
        left.setSpacing(10)
        left.addLayout(cells)
        left.addLayout(row(self.now, self.hex, spacing=6))
        left.addStretch(1)
        left.addLayout(row(self.more, *nb, spacing=6))
        left.setContentsMargins(0, self.square.M - 2, 0, self.square.M)
        self.extra, self.mine = None, []
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(14, 8, 8, 8)
        self.lay.setSpacing(4)
        self.lay.addLayout(row(left, 6, self.square, self.depth, spacing=0))

    # ── 더보기 ──
    def _details(self):
        w = QWidget()
        pick = QPushButton("화면 색상 선택")
        pick.setToolTip("화면에 보이는 곳을 눌러 그 색을 가져옵니다")
        pick.clicked.connect(self._screen)
        add = QPushButton("색 추가")
        add.setToolTip("지금 고른 색을 사용자 정의 색상에 넣습니다")
        add.clicked.connect(self._add)
        for b in (pick, add):
            b.setProperty("slim", True)
        g = QGridLayout()
        g.setSpacing(0)
        self.mine = [_Cell("", 24, 24) for _ in range(KEEP)]
        for i, b in enumerate(self.mine):
            b.clicked.connect(lambda _=0, b=b: self._choose(b.c))
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda _, b=b: self._drop(b.c))
            g.addWidget(b, i // 8, i % 8)
        left = QVBoxLayout()
        left.setSpacing(7)
        left.addWidget(pick)
        left.addSpacing(4)
        left.addWidget(label("사용자 정의 색상", "sub"))
        left.addLayout(g)
        left.addWidget(add)
        n = QGridLayout()
        n.setHorizontalSpacing(7)
        n.setVerticalSpacing(8)
        self.num = {}
        for i, (k, t, hi) in enumerate((("h", "색상", 359), ("s", "채도", 255), ("v", "휘도", 255), ("r", "빨강", 255), ("g", "녹색", 255), ("b", "파랑", 255))):
            s = self.num[k] = Spin(0, hi, 0, 1, 0, "", t, 68)
            s.edited.connect(lambda _, rgb=i > 2: self._number(rgb))
            n.addWidget(label(t, "sub"), i % 3, i // 3 * 2)
            n.addWidget(s, i % 3, i // 3 * 2 + 1)
        right = QVBoxLayout()
        right.addLayout(n)
        right.addStretch(1)
        w.setLayout(row(left, None, right, spacing=0, margins=(0, 6, 6, 8)))
        self.lay.addWidget(w)
        self.extra = w

    def _expand(self, on):
        if on and not self.extra:
            self._details()
        if self.extra:
            self.extra.setVisible(on)
        self.more.setText("접기" if on else "더보기")
        if on:
            self._cells()
            self._show()
        self.lay.activate()
        self.adjustSize()
        self.place()

    def _cells(self):
        have = settings.get("colors", [])
        for i, b in enumerate(self.mine):
            b.put(have[i] if i < len(have) else "")
            if b.c:
                b.setToolTip(f"{b.c}\n오른쪽 단추로 누르면 지웁니다")

    def _add(self):
        c = self.color()
        settings.set("colors", ([c] + [x for x in settings.get("colors", []) if x != c])[:KEEP])
        self._cells()

    def _drop(self, c):
        settings.set("colors", [x for x in settings.get("colors", []) if x != c])
        self._cells()

    def _number(self, rgb):
        if self.busy:
            return
        n = {k: int(s.value()) for k, s in self.num.items()}
        if rgb:
            self._take(QColor(n["r"], n["g"], n["b"]))
            self._show()
        else:
            self._hsv(n["h"] / 360, n["s"] / 255, n["v"] / 255)
        self.wait.start()

    def _screen(self):
        self._send()
        self.close()
        self.eye = ScreenPick(self.owner, self._choose)     # 다 고를 때까지 붙잡아 둔다

    # ── 색 ──
    def color(self):
        return QColor.fromHsvF(self.h % 1, self.s, self.v).name()

    def _take(self, c):
        h, s, v, _ = c.getHsvF()
        if v > 0:                   # 검정·회색이 되어도 고르던 색상 자리는 그대로 둔다
            if s > 0:
                self.h = max(h, 0.)
            self.s = s
        self.v = v

    def _hsv(self, h, s, v):
        self.h, self.s, self.v = h, s, v
        self._show()

    def _show(self):
        c = QColor(self.color())
        self.now.c = c.name()
        self.now.update()
        self.hex.setText(c.name())
        q, d = self.square, self.depth
        q.x_, q.y_, d.y_ = 1 - self.h, 1 - self.s, 1 - self.v
        d.top = QColor.fromHsvF(self.h % 1, self.s, 1)
        q.update()
        d.update()
        if self.extra and not self.extra.isHidden():
            self.busy = True
            for k, x in (("h", round(self.h * 360) % 360), ("s", round(self.s * 255)), ("v", round(self.v * 255)), ("r", c.red()), ("g", c.green()), ("b", c.blue())):
                self.num[k].show_value(x)
            self.busy = False

    def start(self, c):
        """지금 쓰는 색에서 시작해 연다."""
        self.more.setChecked(False)
        self._take(QColor(c or "#ff3b30"))
        self._show()
        self.sent = self.color()
        self.popup()

    def _send(self):
        self.wait.stop()
        c = self.color()
        if c != self.sent:
            self.sent = c
            self.picked.emit(c)

    def _choose(self, c):
        self.wait.stop()
        self.sent = c
        self.close()
        self.picked.emit(c)

    def _typed(self):
        c = parse(self.hex.text())
        if c:
            self._choose(c)
        else:
            self.hex.selectAll()

    def hideEvent(self, e):
        super().hideEvent(e)
        if self.wait.isActive():
            self._send()


class ColorButton(QToolButton):
    """지금 색을 보여 주고, 누르면 색 고르기 창을 여는 단추."""
    picked = Signal(str)

    def __init__(self, color="#000000", tip="색상", none=False):
        super().__init__()
        self.setObjectName("tool")
        self.color, self.none, self.panel = color, none, None
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setFixedSize(40, 34)
        self.clicked.connect(self.open)

    def open(self):
        if not self.panel:
            self.panel = Picker(self, self.none)
            self.panel.picked.connect(self._pick)
        self.panel.start(self.color)

    def set(self, c):
        self.color = c or ""
        self.update()

    def _pick(self, c):
        self.set(c)
        self.picked.emit(c)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        _fill(p, QRectF(7, 6, self.width() - 14, self.height() - 12), self.color)


class _Own(ColorButton):
    """직접 고른 색을 담아 두는 단추. 무지개 테두리로 다른 색과 구분한다."""

    def __init__(self, color, tip):
        super().__init__(color, tip)
        self.on = False
        self.setFixedSize(34, 34)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        m = QRectF(self.rect()).center()
        _ring(self, p, m, 14.5)
        g = QConicalGradient(m, 90)
        for i in range(7):
            g.setColorAt(i / 6, QColor.fromHsvF(i / 6 % 1, .85, 1))
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(m, 11.5, 11.5)
        p.setPen(QPen(QColor(theme.C["panel"]), 1.6))
        p.setBrush(QColor(self.color))
        p.drawEllipse(m, 7.6, 7.6)


class _Dot(QToolButton):
    """동그란 색 한 개. 빈 색은 '없음'."""

    def __init__(self, c):
        super().__init__()
        self.c, self.on = c, False
        self.setFixedSize(28, 30)
        self.setToolTip(c or "없음")
        self.setAccessibleName(f"색상 {c or '없음'}")
        self.setFocusPolicy(Qt.TabFocus)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        m = QRectF(self.rect()).center()
        _ring(self, p, m, 11.5)
        p.setPen(QPen(QColor(0, 0, 0, 40), 1))
        p.setBrush(QColor(self.c or "white"))
        p.drawEllipse(m, 8.5, 8.5)
        if not self.c:
            p.setPen(QPen(QColor("#ff3b30"), 1.6))
            p.drawLine(m + QPointF(-5.6, 5.6), m + QPointF(5.6, -5.6))


def _ring(b, p, m, r):
    """고른 색과 마우스가 올라간 색에 두르는 테두리."""
    if b.on or b.underMouse() or b.hasFocus():
        p.setPen(QPen(QColor(theme.C["accent" if b.on else "sub"]), 1.8))
        p.drawEllipse(m, r, r)


class Swatches(QWidget):
    """자주 쓰는 색과, 직접 고른 색을 담아 두는 단추. 자주 쓰는 색을 눌러도 담아 둔 색은 바뀌지 않는다."""
    picked = Signal(str)

    def __init__(self, colors, tip, key, first):
        super().__init__()
        self.color = ""
        self.own = _Own(settings.get(key, first), tip)
        self.own.picked.connect(lambda c: (settings.set(key, c), self._pick(c)))
        self.dots = [_Dot(c) for c in colors]
        for d in self.dots:
            d.clicked.connect(lambda _=0, c=d.c: self._pick(c))
        self.setLayout(row(*self.dots, 2, self.own, spacing=3))

    def _pick(self, c):
        self.set(c)
        self.picked.emit(c)

    def set(self, c):
        self.color = c = c or ""
        own = not any(d.c == c for d in self.dots)
        if own and c:
            self.own.color = c
        self.own.on = own
        self.own.update()
        for d in self.dots:
            if d.on != (d.c == c):
                d.on = not d.on
                d.update()


class ScreenPick:
    """화면을 멈춰 두고, 누른 곳의 색을 가져온다. Esc나 오른쪽 단추로 취소한다."""

    def __init__(self, owner, done):
        self.owner, self.done, self.wins = owner, done, []
        QTimer.singleShot(180, self._start)     # 펼친 창이 화면에서 사라진 뒤에 찍는다

    def _start(self):
        at = QApplication.screenAt(self.owner.cursor().pos())
        for s in QApplication.screens():
            shot = s.grabWindow(0)
            if not shot.isNull():
                self.wins.append(_Freeze(self, s, shot))
        for w in sorted(self.wins, key=lambda w: w.on == at):
            w.show()
            if w.on == at:
                w.activateWindow()
                w.setFocus()

    def finish(self, c=None):
        for w in self.wins:
            w.close()
            w.deleteLater()
        self.wins = []
        if c:
            self.done(c)


class _Freeze(QWidget):
    N, Z = 11, 11           # 확대경에 보이는 칸 수와 한 칸의 크기

    def __init__(self, job, screen, shot):
        super().__init__(job.owner.window(), Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.job, self.on, self.shot, self.at = job, screen, shot, None
        self.img = shot.toImage().convertToFormat(QImage.Format_RGB32)
        self.setGeometry(screen.geometry())
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)

    def _pixel(self, pos):
        r = self.shot.devicePixelRatio()
        return QPoint(min(max(int(pos.x() * r), 0), self.img.width() - 1), min(max(int(pos.y() * r), 0), self.img.height() - 1))

    def _lens(self, pos):
        w, h = self.N * self.Z, self.N * self.Z + 26
        x = pos.x() + 22 if pos.x() + 22 + w < self.width() else pos.x() - 22 - w
        y = pos.y() + 22 if pos.y() + 22 + h < self.height() else pos.y() - 22 - h
        return QRect(int(x), int(y), w, h)

    def mouseMoveEvent(self, e):
        for w in self.job.wins:
            if w is not self and w.at is not None:
                w.at = None
                w.update()
        old, self.at = self.at, e.position()
        for q in (old, self.at):
            if q is not None:
                self.update(self._lens(q).adjusted(-3, -3, 3, 3))

    def mousePressEvent(self, e):
        self.job.finish(self.img.pixelColor(self._pixel(e.position())).name() if e.button() == Qt.LeftButton else None)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.job.finish()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setClipRegion(e.region())
        p.drawPixmap(0, 0, self.shot)
        if self.at is None:
            return
        r, c, n = self._lens(self.at), self._pixel(self.at), self.N
        p.setPen(QPen(QColor(theme.C["fieldline"]), 1))
        p.setBrush(QColor(theme.C["menu"]))
        p.drawRect(r.adjusted(-1, -1, 0, 0))
        p.drawImage(QRect(r.x(), r.y(), r.width(), r.width()), self.img, QRect(c.x() - n // 2, c.y() - n // 2, n, n))
        m = QRect(r.x() + n // 2 * self.Z, r.y() + n // 2 * self.Z, self.Z, self.Z)
        for color, d in (("#000000", 1), ("#ffffff", 0)):
            p.setPen(QPen(QColor(color), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRect(m.adjusted(-d, -d, d - 1, d - 1))
        p.setPen(QColor(theme.C["text"]))
        p.drawText(r.adjusted(0, r.width(), 0, 0), Qt.AlignCenter, self.img.pixelColor(c).name())
