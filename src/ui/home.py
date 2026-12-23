"""첫 화면: 큰 작업 단추와 미리보기가 있는 최근 문서."""
import hashlib
import os
import time

import pymupdf
from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QListWidget, QListWidgetItem, QMenu, QPushButton, QStyle, QStyledItemDelegate, QToolButton,
                               QVBoxLayout, QWidget)

from core.paths import data_file, settings

from . import theme
from .dialogs import size_text
from .widgets import label, row

CARD = QSize(190, 278)


def when(t):
    d = time.localtime(t)
    n = time.localtime()
    if d[:3] == n[:3]:
        return time.strftime("오늘 %H:%M", d)
    return time.strftime("%m월 %d일" if d.tm_year == n.tm_year else "%Y년 %m월 %d일", d)


def _key(f, mtime):
    return hashlib.sha1(f"{os.path.normcase(f)}|{mtime}".encode()).hexdigest()[:20] + ".png"


class _Card(QStyledItemDelegate):
    def sizeHint(self, o, i):
        return CARD

    def paint(self, p, o, i):
        p.save()
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        r = QRectF(o.rect).adjusted(1, 7, -13, -7)
        hot = bool(o.state & QStyle.State_MouseOver or o.state & QStyle.State_HasFocus)
        p.setPen(QPen(QColor(theme.C["accent" if hot else "line"]), 1.5 if hot else 1))
        p.setBrush(QColor(theme.C["field"]))
        p.drawRoundedRect(r, 12, 12)
        top = QRectF(r.left() + 1, r.top() + 1, r.width() - 2, 172)
        clip = QPainterPath()
        clip.setFillRule(Qt.WindingFill)
        clip.addRoundedRect(top, 11, 11)
        clip.addRect(top.adjusted(0, 20, 0, 0))
        p.setPen(Qt.NoPen)
        p.setClipPath(clip)
        p.fillRect(top, QColor(theme.C["canvas"]))
        pm = i.data(Qt.DecorationRole)
        if isinstance(pm, QPixmap) and not pm.isNull():
            k = min((top.width() - 28) / pm.width(), (top.height() - 22) / pm.height())
            w, h = pm.width() * k, pm.height() * k
            t = QRectF(top.center().x() - w / 2, top.center().y() - h / 2, w, h)
            p.fillRect(t.adjusted(-1, 0, 1, 2), QColor(0, 0, 0, 26))
            p.drawPixmap(t, pm, QRectF(pm.rect()))
        else:
            ic = theme.pixmap("lock" if i.data(Qt.UserRole + 2) else "pages", theme.C["sub"], 44)
            p.drawPixmap(int(top.center().x() - 22), int(top.center().y() - 22), ic)
        p.setClipping(False)
        f = p.font()
        f.setPixelSize(14)
        f.setWeight(f.Weight.Medium)
        p.setFont(f)
        p.setPen(QColor(theme.C["text"]))
        box = QRect(int(r.left()) + 13, int(top.bottom()) + 10, int(r.width()) - 26, 40)
        p.drawText(box, Qt.AlignLeft | Qt.AlignTop | Qt.TextWrapAnywhere, _two_lines(p.fontMetrics(), i.data(Qt.DisplayRole), box.width()))
        f.setPixelSize(12)
        f.setWeight(f.Weight.Normal)
        p.setFont(f)
        p.setPen(QColor(theme.C["sub"]))
        p.drawText(QRect(box.left(), int(r.bottom()) - 27, box.width(), 18), Qt.AlignLeft | Qt.AlignVCenter, i.data(Qt.UserRole + 1))
        p.restore()


def _two_lines(fm, text, w):
    """긴 이름은 두 줄까지 보여 주고 뒷부분(확장자 쪽)은 남긴다."""
    if fm.horizontalAdvance(text) <= w:
        return text
    n = 1
    while n < len(text) and fm.horizontalAdvance(text[:n + 1]) <= w:
        n += 1
    return text[:n] + "\n" + fm.elidedText(text[n:], Qt.ElideMiddle, w)


class SplitTile(QToolButton):
    """마우스를 올리면 왼쪽 절반은 2분할, 오른쪽 절반은 3분할로 바뀌는 단추. 글쇠로 누르면 2분할."""
    chosen = Signal(int)
    HALVES = (("panes", "2분할", 2), ("panes3", "3분할", 3))

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setAccessibleDescription("왼쪽 절반은 2분할, 오른쪽 절반은 3분할")
        self.half = None                # 마우스가 올라가 있는 쪽
        self.clicked.connect(lambda: self.chosen.emit(self.HALVES[self.half or 0][2]))

    def _at(self, x):
        h = None if x is None else int(x >= self.width() / 2)
        if h != self.half:
            self.half = h
            self.update()

    def enterEvent(self, e):
        self._at(e.position().x())
        super().enterEvent(e)

    def mouseMoveEvent(self, e):
        self._at(e.position().x() if self.rect().contains(e.position().toPoint()) else None)
        super().mouseMoveEvent(e)

    def mousePressEvent(self, e):
        self._at(e.position().x())
        super().mousePressEvent(e)

    def leaveEvent(self, e):
        self._at(None)
        super().leaveEvent(e)

    def hideEvent(self, e):
        self._at(None)
        super().hideEvent(e)

    def paintEvent(self, e):
        if self.half is None:
            return super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        p.fillPath(path, QColor(theme.C["field"]))
        mid = r.center().x()
        p.save()
        p.setClipPath(path)
        side = QRectF(r.left(), r.top(), mid - r.left(), r.height()) if self.half == 0 else QRectF(mid, r.top(), r.right() - mid, r.height())
        p.fillRect(side, QColor(theme.C["press" if self.isDown() else "soft"]))
        p.setPen(QPen(QColor(theme.C["line"]), 1))
        p.drawLine(int(mid), int(r.top()), int(mid), int(r.bottom()))
        p.restore()
        for k, (ic, t, _) in enumerate(self.HALVES):
            box = QRect(int(r.left() if k == 0 else mid), 0, int(mid - r.left()), self.height())
            on = k == self.half
            p.drawPixmap(box.center().x() - 16, 24, 34, 34, theme.pixmap(ic, theme.C["accent" if on else "sub"], 34))
            p.setPen(QColor(theme.C["text" if on else "sub"]))
            p.setFont(self.font())
            p.drawText(QRect(box.left(), 66, box.width(), 24), Qt.AlignCenter, t)
        p.setPen(QPen(QColor(theme.C["accent"]), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)


class Home(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setFocusPolicy(Qt.StrongFocus)
        out = QHBoxLayout(self)
        out.setContentsMargins(32, 0, 32, 0)
        out.addStretch(1)
        body = QWidget()
        body.setMaximumWidth(1160)
        out.addWidget(body, 100)
        out.addStretch(1)
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 34, 0, 18)
        v.setSpacing(0)
        ic = label("")
        ic.setPixmap(theme.app_icon().pixmap(44, 44))
        v.addLayout(row(ic, label("무엇을 할까요?", "hero"), None, spacing=12))
        v.addSpacing(20)
        self.tiles = []
        r = row(spacing=12)
        for ic, t, tip, fn, main in (("open", "PDF 열기", "PDF나 이미지 열기 (Ctrl+O)", win.open_dialog, True), ("file", "새 문서", "빈 문서 만들기 (Ctrl+N)", win.new, False),
                                     ("panes", "분할하여 보기", "", win.side_by_side, False), ("merge", "PDF 병합", "여러 PDF를 하나로 합치기 (Ctrl+M)", win.merge, False),
                                     ("image", "이미지를 PDF로", "이미지를 모아 PDF로 만들기 (Ctrl+G)", win.images_to_pdf, False)):
            b = SplitTile() if ic == "panes" else QToolButton()
            b.setObjectName("tile")
            b.setProperty("main", main)
            b.setText(t)
            b.setToolTip(tip)
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setIconSize(QSize(34, 34))
            b.setFixedHeight(112)
            b.setSizePolicy(b.sizePolicy().Policy.Expanding, b.sizePolicy().Policy.Fixed)
            if ic == "panes":
                b.chosen.connect(fn)
            else:
                b.clicked.connect(lambda _=0, f=fn: f())
            self.tiles.append((b, ic, main))
            r.addWidget(b)
        v.addLayout(r)
        v.addSpacing(28)
        self.clear = QPushButton("목록 지우기")
        self.clear.setObjectName("link")
        self.clear.clicked.connect(self._clear)
        self.head = label("최근 문서", "title")
        v.addLayout(row(self.head, None, self.clear))
        v.addSpacing(8)
        self.empty = label("PDF 파일을 이 곳에 끌어다 놓아도 됩니다.", "sub")      # 최근 문서가 없을 때 빈 자리 한가운데에 보인다
        self.empty.setAlignment(Qt.AlignCenter)
        v.addWidget(self.empty, 1)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setSelectionMode(QAbstractItemView.NoSelection)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.setItemDelegate(_Card(self.list))
        self.list.setMouseTracking(True)
        self.list.setUniformItemSizes(True)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        self.list.itemClicked.connect(lambda it: win.open_file(it.data(Qt.UserRole)))
        self.list.itemActivated.connect(lambda it: win.open_file(it.data(Qt.UserRole)))
        v.addWidget(self.list, 1)
        self.timer = QTimer(self, singleShot=True, interval=15)
        self.timer.timeout.connect(self._thumb)
        self.todo = []

    def hints(self):
        """Alt를 누르고 있을 때 보여 줄 (단추, 단축키)."""
        return zip((b for b, *_ in self.tiles), ("Ctrl+O", "Ctrl+N", "Ctrl+Alt+2", "Ctrl+M", "Ctrl+G"))

    def refresh(self):
        for b, ic, main in self.tiles:
            b.setIcon(theme.icon(ic, "#ffffff" if main else theme.C["accent"], 34))
        self.list.clear()
        self.todo = []
        for f in settings.get("recent", []):
            try:
                st = os.stat(f)
            except OSError:
                continue
            it = QListWidgetItem(os.path.basename(f))
            it.setData(Qt.UserRole, f)
            it.setData(Qt.UserRole + 1, f"{when(st.st_mtime)}  ·  {size_text(st.st_size)}")
            it.setToolTip(f)
            self.list.addItem(it)
            self.todo.append((it, f, st.st_mtime))
        n = self.list.count()
        self.empty.setVisible(not n)
        self.head.setVisible(n > 0)
        self.list.setVisible(n > 0)
        self.clear.setVisible(n > 0)
        self.timer.start()

    def showEvent(self, e):
        self.refresh()
        super().showEvent(e)

    def hideEvent(self, e):
        self.todo = []
        super().hideEvent(e)

    def _thumb(self):
        """미리보기는 하나씩 만들어 저장해 두고 다음부터는 저장한 것을 쓴다."""
        if not self.todo:
            return self._tidy()
        it, f, mt = self.todo.pop(0)
        folder = data_file("thumbs")
        folder.mkdir(exist_ok=True)
        png = folder / _key(f, mt)
        pm = QPixmap(str(png)) if png.exists() else QPixmap()
        if pm.isNull():
            try:
                with pymupdf.open(f) as d:
                    if d.needs_pass:
                        it.setData(Qt.UserRole + 2, True)       # 암호 문서는 내용을 미리 보여 주지 않는다
                    else:
                        p = d[0]
                        z = 300 / max(p.rect.width, p.rect.height)
                        px = p.get_pixmap(matrix=pymupdf.Matrix(z, z))
                        im = QImage(px.samples_mv, px.width, px.height, px.stride, QImage.Format_RGB888)
                        if not d.is_encrypted and not d.metadata.get("encryption"):
                            im.save(str(png))
                        pm = QPixmap.fromImage(im)
            except Exception:       # 읽을 수 없는 파일은 기본 그림으로 둔다
                pass
        if not pm.isNull():
            it.setData(Qt.DecorationRole, pm)
        self.timer.start()

    @staticmethod
    def _tidy():
        """목록에 없거나 예전 내용으로 만든 미리보기를 지운다."""
        keep = {_key(f, os.stat(f).st_mtime) for f in settings.get("recent", []) if os.path.exists(f)}
        for p in data_file("thumbs").glob("*.png"):
            if p.name not in keep:
                p.unlink(missing_ok=True)

    def _menu(self, pos):
        it = self.list.itemAt(pos)
        if it:
            f = it.data(Qt.UserRole)
            m = QMenu(self)
            m.addAction("열기", lambda: self.win.open_file(f))
            m.addAction("파일 위치 열기", lambda: self.win.show_in_folder(f))
            m.addSeparator()
            m.addAction("목록에서 빼기", lambda: (settings.set("recent", [x for x in settings.get("recent", []) if x != f]), self.refresh()))
            m.exec(self.list.viewport().mapToGlobal(pos))

    def _clear(self):
        settings.set("recent", [])
        for f in data_file("thumbs").glob("*.png"):
            f.unlink(missing_ok=True)
        self.refresh()
