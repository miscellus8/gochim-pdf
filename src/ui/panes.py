"""화면 분할: 문서를 최대 세 개까지 나란히 띄운다. 어느 칸에서든 그대로 편집할 수 있다."""
import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFileDialog, QFrame, QMenu, QPushButton, QSplitter, QToolButton, QVBoxLayout, QWidget

from core.paths import settings

from . import theme
from .widgets import button, label, row

LIMIT = 3


class Pane(QFrame):
    """문서 하나가 들어가는 칸. 위쪽 이름표에서 다른 문서로 바꿀 수 있다."""

    def __init__(self, panes):
        super().__init__()
        self.setObjectName("pane")
        self.panes, self.view = panes, None
        self.setAcceptDrops(True)
        self.setMinimumWidth(230)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.head = QFrame()
        self.head.setObjectName("panehead")
        self.name = QToolButton()
        self.name.setObjectName("panename")
        self.name.setPopupMode(QToolButton.InstantPopup)
        self.name.setToolTip("이 칸에 띄울 문서 바꾸기")
        self.name.setMinimumWidth(60)
        self.name.setSizePolicy(self.name.sizePolicy().Policy.Ignored, self.name.sizePolicy().Policy.Fixed)
        self.menu = QMenu(self.name)
        self.menu.aboutToShow.connect(self._fill)
        self.name.setMenu(self.menu)
        self.head.setLayout(row(self.name, button("close", "이 칸 닫기", lambda: panes.drop(self), size=17), spacing=4, margins=(8, 4, 6, 4)))
        self.head.layout().setStretch(0, 1)
        v.addWidget(self.head)
        self.blank = QWidget()
        b = QVBoxLayout(self.blank)
        b.addStretch(1)
        self.pic = label("")
        self.pic.setAlignment(Qt.AlignCenter)
        t = label("여기에 볼 문서를 고르세요", "head")
        t.setAlignment(Qt.AlignCenter)
        s = label("PDF 파일을 이 칸에 끌어다 놓아도 됩니다.", "sub", True)
        s.setAlignment(Qt.AlignCenter)
        op = QPushButton("파일 열기…")
        op.setObjectName("primary")
        op.clicked.connect(self._browse)
        self.pick = QPushButton("열린 문서에서 선택")
        m = QMenu(self.pick)
        m.aboutToShow.connect(lambda: self._opened(m))
        self.pick.setMenu(m)
        b.addWidget(self.pic)
        b.addSpacing(6)
        b.addWidget(t)
        b.addWidget(s)
        b.addSpacing(10)
        b.addLayout(row(None, op, None))
        b.addLayout(row(None, self.pick, None))
        b.addStretch(1)
        v.addWidget(self.blank, 1)

    def put(self, view):
        if self.view is view:
            return
        if self.view:
            self.layout().removeWidget(self.view)
            self.view.setParent(self.panes.shelf)
        self.view = view
        if view:
            self.layout().addWidget(view, 1)
            view.show()
        self.blank.setVisible(view is None)
        self.refresh()

    def refresh(self):
        n = len(self.panes.list)
        self.head.setVisible(n > 1)
        t = self.view.s.name if self.view else "문서 선택"
        self.name.setText(self.name.fontMetrics().elidedText(t, Qt.ElideMiddle, max(60, self.width() - 100)))
        self.pic.setPixmap(theme.pixmap("pages", theme.C["sub"], 48))
        self.pick.setVisible(bool(self.panes.main.views))
        on = n > 1 and self.panes.active is self
        if self.head.property("on") != on:
            self.head.setProperty("on", on)
            for w in (self.head, self.name):
                w.style().unpolish(w)
                w.style().polish(w)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.refresh()

    def mousePressEvent(self, e):
        self.panes.activate(self)

    def _opened(self, m):
        m.clear()
        for v in self.panes.main.views:
            a = m.addAction(("● " if v.s.dirty else "") + v.s.name, lambda v=v: self.panes.assign(self, v))
            a.setCheckable(True)
            a.setChecked(v is self.view)

    def _fill(self):
        self._opened(self.menu)
        self.menu.addSeparator()
        self.menu.addAction("다른 파일 열기…", self._browse)

    def _browse(self):
        f, _ = QFileDialog.getOpenFileName(self, "이 칸에 띄울 PDF 선택", settings.get("dir", ""), "PDF 문서 (*.pdf)")
        if f:
            settings.set("dir", os.path.dirname(f))
            self.panes.open_in(self, f)

    def dragEnterEvent(self, e):
        if len(self.panes.list) > 1 and any(u.toLocalFile().lower().endswith(".pdf") for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        fs = [u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile().lower().endswith(".pdf")]
        e.acceptProposedAction()
        self.panes.open_many(self, fs)


class Panes(QWidget):
    counted = Signal(int)       # 칸 수가 바뀜

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.shelf = QWidget(self)      # 지금 보이지 않는 문서 화면을 두는 곳
        self.shelf.hide()
        self.split = QSplitter()
        self.split.setHandleWidth(7)
        self.split.setChildrenCollapsible(False)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(self.split)
        self.list = []
        self.sync = False               # 함께 스크롤
        self._busy = False
        self.active = None
        self.set_count(1)

    # ── 칸 ──
    def set_count(self, n):
        n = max(1, min(LIMIT, n))
        if n == len(self.list):
            return
        while len(self.list) > n:
            p = next((p for p in reversed(self.list) if not p.view and p is not self.active), None) or \
                next(p for p in reversed(self.list) if p is not self.active)
            self._remove(p)
        while len(self.list) < n:
            p = Pane(self)
            self.list.append(p)
            self.split.addWidget(p)
        if self.active not in self.list:
            self.active = self.list[0]
        shown = [p.view for p in self.list]
        rest = [v for v in self.main.views if v not in shown]
        for p in self.list:                 # 이미 열어 둔 문서로 빈칸을 먼저 채운다
            if not p.view and rest:
                p.put(rest.pop(0))
        self.split.setSizes([1000] * n)
        self.refresh()
        self.counted.emit(n)

    def _remove(self, p):
        p.put(None)
        self.list.remove(p)
        p.setParent(None)
        p.deleteLater()

    def drop(self, p):
        """칸 하나를 닫는다. 문서는 탭에 그대로 남는다."""
        if len(self.list) == 1:
            return
        self._remove(p)
        if self.active is p:
            self.active = self.list[0]
        self.split.setSizes([1000] * len(self.list))
        self.refresh()
        self.counted.emit(len(self.list))
        self.activate(self.active)

    def refresh(self):
        for p in self.list:
            p.refresh()

    def activate(self, p):
        self.active = p
        self.refresh()
        if p.view:
            self.main.pick_view(p.view)

    def pane_of(self, view):
        return next((p for p in self.list if p.view is view), None)

    def show_view(self, view):
        """탭에서 고른 문서를 보여 준다. 빈칸이 있으면 빈칸에, 없으면 지금 쓰는 칸에 넣는다."""
        p = self.pane_of(view)
        if not p:
            p = self.active if not self.active.view else next((x for x in self.list if not x.view), self.active)
            p.put(view)
        self.active = p
        self.refresh()

    def assign(self, p, view):
        """칸 p에 문서를 넣는다. 다른 칸에 있던 문서면 두 칸을 맞바꾼다."""
        q = self.pane_of(view)
        if q is p:
            return self.activate(p)
        if q:
            old = p.view
            p.put(None)
            q.put(None)
            q.put(old)
        p.put(view)
        self.activate(p)

    def forget(self, view):
        p = self.pane_of(view)
        if p:
            p.put(None)

    def open_in(self, p, file):
        self.active = p
        v = self.main.open_file(file)
        if v and self.pane_of(v) is not p:
            self.assign(p, v)

    def open_many(self, p, files):
        """여러 파일을 놓으면 이 칸부터 차례로 채운다. 칸이 모자라면 세 칸까지 늘린다."""
        if len(files) > LIMIT:
            self.main.say(f"한 화면에는 문서를 {LIMIT}개까지 띄울 수 있습니다.")
            files = files[:LIMIT]
        i = self.list.index(p)
        if len(files) > len(self.list) - i:
            i = max(0, len(self.list) - len(files))
            if len(files) > len(self.list):
                self.set_count(len(files))
        for k, f in enumerate(files):
            self.open_in(self.list[i + k], f)

    # ── 함께 스크롤 ──
    def scrolled(self, view, before, now):
        if not self.sync or self._busy or len(self.list) < 2 or not self.pane_of(view):
            return
        self._busy = True
        try:
            for p in self.list:
                if p.view and p.view is not view:
                    b = p.view.verticalScrollBar()
                    b.setValue(round(b.value() + (now - before) * p.view.zoom / view.zoom))
        finally:
            self._busy = False
