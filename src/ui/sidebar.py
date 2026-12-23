"""왼쪽 패널: 페이지 · 목차 · 주석 · 찾기 · 이력."""
import time

import pymupdf
from PySide6.QtCore import QAbstractListModel, QItemSelectionModel, QMimeData, QModelIndex, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QFrame, QInputDialog, QLineEdit, QListView, QListWidget, QListWidgetItem,
                               QMenu, QPushButton, QStackedWidget, QStyle, QStyledItemDelegate, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from core import search

from . import annots, theme
from .widgets import Segment, button, label, row

MIME = "application/x-pdfeditor-pages"


# ── 페이지 ──
class PageModel(QAbstractListModel):
    def __init__(self, view):
        super().__init__(view)
        self.view, self.s, self.count = view, None, 0
        self.thumbs = {}
        self.queue = []
        self.timer = QTimer(self, singleShot=True, interval=8)
        self.timer.timeout.connect(self._work)

    def set_session(self, s):
        self.beginResetModel()
        self.s = s
        self.count = s.doc.page_count if s else 0
        self.thumbs.clear()
        self.queue.clear()
        self.endResetModel()

    def refresh(self):
        if self.s and self.s.doc.page_count == self.count:
            self.dataChanged.emit(self.index(0), self.index(max(0, self.count - 1)))
        else:
            sel = self.view.pages()
            self.set_session(self.s)
            self.view.select(sel, scroll=False)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self.count

    def data(self, i, role=Qt.DisplayRole):
        if role == Qt.DisplayRole or role == Qt.AccessibleTextRole:
            return f"{i.row() + 1}"

    def flags(self, i):
        f = Qt.ItemIsSelectable | Qt.ItemIsEnabled
        return f | Qt.ItemIsDragEnabled if i.isValid() else f | Qt.ItemIsDropEnabled

    def supportedDropActions(self):
        return Qt.MoveAction | Qt.CopyAction

    def mimeTypes(self):
        return [MIME, "text/uri-list"]

    def mimeData(self, idx):
        m = QMimeData()
        m.setData(MIME, ",".join(str(i.row()) for i in sorted(idx, key=lambda i: i.row())).encode())
        return m

    def thumb(self, n):
        t = self.thumbs.get(n)
        if not t or t[1] != self.s.stamp(n):
            if n not in self.queue:
                self.queue.append(n)
                self.timer.start(0)
        return t and t[0]

    def _work(self):
        if not self.queue or not self.s or not self.s.doc:
            return
        cv = self.view.canvas
        if cv and cv.busy:                      # 본문을 먼저 그리고 축소판은 나중에 만든다
            return self.timer.start(40)
        n = self.queue.pop()                    # 가장 최근에 보인 것부터
        if n < self.s.doc.page_count and self.view.visible(n):
            page = self.s.doc[n]
            d = self.view.devicePixelRatioF()
            z = 118 * d / max(page.rect.width, page.rect.height * .78)
            big = cv and cv.page_image(n)
            if big:
                pm = big.scaled(round(page.rect.width * z), round(page.rect.height * z), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            else:
                px = page.get_pixmap(matrix=pymupdf.Matrix(z, z))
                pm = QPixmap.fromImage(QImage(px.samples_mv, px.width, px.height, px.stride, QImage.Format_RGB888))
            pm.setDevicePixelRatio(d)
            self.thumbs[n] = (pm, self.s.stamp(n))
            if len(self.thumbs) > 300:
                for k in sorted(self.thumbs, key=lambda k: -abs(k - n))[:100]:
                    del self.thumbs[k]
            i = self.index(n)
            self.dataChanged.emit(i, i)
        if self.queue:
            self.timer.start(0)


class _ThumbDelegate(QStyledItemDelegate):
    def sizeHint(self, o, i):
        w = max(self.parent().viewport().width() - 2, 130)
        return QSize(w // max(1, w // 146), 186)

    def paint(self, p, o, i):
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = o.rect
        on = bool(o.state & QStyle.State_Selected)
        if on or o.state & QStyle.State_MouseOver:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.C["soft" if on else "hover"]))
            p.drawRoundedRect(r.adjusted(4, 3, -4, -3), 9, 9)
        pm = i.model().thumb(i.row())
        box = QRect(r.left(), r.top() + 9, r.width(), 150)
        if pm:
            s = pm.deviceIndependentSize().toSize()
            t = QRect(box.center().x() - s.width() // 2, box.center().y() - s.height() // 2, s.width(), s.height())
            p.drawPixmap(t, pm)
        else:
            t = QRect(box.center().x() - 53, box.top(), 106, 150)
            p.fillRect(t, Qt.white)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(theme.C["accent" if on else "line"]), 1.6 if on else 1))
        p.drawRect(t)
        cur = i.row() == i.model().view.current_page
        p.setPen(QColor(theme.C["accent" if cur else "sub"]))
        p.drawText(QRect(r.left(), r.bottom() - 25, r.width(), 18), Qt.AlignCenter, str(i.row() + 1))
        p.restore()


class PageList(QListView):
    """여러 페이지 선택과 드래그로 순서 바꾸기를 지원하는 썸네일 목록."""
    moved = Signal(list, int)
    dropped_files = Signal(list, int)
    activated_page = Signal(int)

    def __init__(self):
        super().__init__()
        self.current_page = 0
        self.canvas = None          # 이 문서의 본문 화면
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setMouseTracking(True)
        self.setItemDelegate(_ThumbDelegate(self))
        self.m = PageModel(self)
        self.setModel(self.m)
        self.clicked.connect(lambda i: self.activated_page.emit(i.row()))
        self._gap = None

    def pages(self):
        return sorted(i.row() for i in self.selectedIndexes())

    def select(self, pages, scroll=True):
        sm = self.selectionModel()
        sm.clearSelection()
        for p in pages:
            if p < self.m.count:
                sm.select(self.m.index(p), QItemSelectionModel.Select)
        if pages and scroll and pages[0] < self.m.count:
            self.scrollTo(self.m.index(pages[0]))

    def visible(self, n):
        return self.viewport().rect().adjusted(0, -300, 0, 300).intersects(self.visualRect(self.m.index(n)))

    def set_current(self, n):
        self.current_page = n
        self.viewport().update()
        if self.isVisible() and n < self.m.count and not self.viewport().rect().intersects(self.visualRect(self.m.index(n))):
            self.scrollTo(self.m.index(n))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.scheduleDelayedItemsLayout()

    def _slot(self, pos):
        i = self.indexAt(pos)
        if not i.isValid():
            for d in (-20, 20, -60, 60):
                i = self.indexAt(pos + type(pos)(d, 0))
                if i.isValid():
                    break
            else:
                return self.m.count
        r = self.visualRect(i)
        one = self.viewport().width() < 2 * r.width()
        after = pos.y() > r.center().y() if one else pos.x() > r.center().x()
        return i.row() + after

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(MIME) or e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        super().dragMoveEvent(e)        # 가장자리 자동 스크롤
        self._gap = self._slot(e.position().toPoint())
        self.viewport().update()
        e.accept()

    def dragLeaveEvent(self, e):
        self._gap = None
        self.viewport().update()

    def dropEvent(self, e):
        at, self._gap = self._slot(e.position().toPoint()), None
        self.viewport().update()
        e.setDropAction(Qt.CopyAction)      # 목록이 스스로 항목을 지우지 않게 한다
        e.accept()
        if e.mimeData().hasFormat(MIME):
            pages = [int(x) for x in bytes(e.mimeData().data(MIME)).decode().split(",")]
            QTimer.singleShot(0, lambda: self.moved.emit(pages, at))
        elif e.mimeData().hasUrls():
            files = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
            QTimer.singleShot(0, lambda: self.dropped_files.emit(files, at))

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._gap is not None and self.m.count:
            last = self._gap >= self.m.count
            r = self.visualRect(self.m.index(self.m.count - 1 if last else self._gap))
            p = QPainter(self.viewport())
            p.setPen(QPen(QColor(theme.C["accent"]), 3, Qt.SolidLine, Qt.RoundCap))
            if self.viewport().width() < 2 * r.width():
                y = r.bottom() if last else r.top()
                p.drawLine(r.left() + 10, y, r.right() - 10, y)
            else:
                x = r.right() if last else r.left()
                p.drawLine(x, r.top() + 10, x, r.bottom() - 10)


# ── 패널 묶음 ──
class Sidebar(QFrame):
    go = Signal(int, object)                # 페이지, 영역
    changed = Signal(str)                   # 문서를 바꾼 작업 이름
    restore = Signal(int)
    page_menu = Signal(object)
    want = Signal(str)                      # 다른 기능 실행 요청

    def __init__(self):
        super().__init__()
        self.setObjectName("sidebar")
        self.s = self.view = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 10, 0, 0)
        lay.setSpacing(8)
        self.seg = Segment([("pages", "pages", "페이지"), ("outline", "outline", "목차·북마크"), ("annots", "note", "주석"), ("search", "search", "찾기 (Ctrl+F)"),
                            ("history", "history", "편집 이력")])
        self.seg.changed.connect(self.show_tab)
        lay.addLayout(row(self.seg, margins=(10, 0, 10, 0)))
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.tabs = {}
        for k, fn in (("pages", self._pages), ("outline", self._outline), ("annots", self._annots), ("search", self._search), ("history", self._history)):
            w = QWidget()
            v = QVBoxLayout(w)
            v.setContentsMargins(12, 4, 10, 12)
            v.setSpacing(9)
            fn(v)
            self.tabs[k] = w
            self.stack.addWidget(w)
        self.seg.set("pages")
        self.show_tab("pages")

    def show_tab(self, k):
        self.seg.set(k)
        self.stack.setCurrentWidget(self.tabs[k])
        self.refresh()
        if k == "search":
            self.query.setFocus()
            self.query.selectAll()

    @property
    def tab(self):
        return self.seg.value()

    def set_view(self, view):
        self.view = view
        self.s = view.s if view else None
        self.pages.canvas = view
        self.pages.m.set_session(self.s)
        self.clear_hits()
        self.refresh()
        if view:
            self.pages.current_page = view.current

    def refresh(self):
        """지금 보이는 패널만 갱신한다."""
        t = self.tab
        if t == "pages":
            self.pages.m.refresh()
        elif t == "outline":
            self._load_toc()
        elif t == "annots":
            self._load_annots()
        elif t == "history":
            self._load_history()

    # 페이지
    def _pages(self, v):
        v.setContentsMargins(4, 0, 2, 4)
        self.pages = PageList()
        self.pages.setContextMenuPolicy(Qt.CustomContextMenu)
        self.pages.customContextMenuRequested.connect(lambda p: self.page_menu.emit(self.pages.viewport().mapToGlobal(p)))
        self.pages.activated_page.connect(lambda n: self.go.emit(n, None))
        v.addWidget(self.pages, 1)
        v.addLayout(row(button("plus", "빈 페이지 추가", lambda: self.want.emit("blank"), size=21), button("copy", "선택한 페이지 복제", lambda: self.want.emit("dup"), size=21),
                        button("rotr", "오른쪽으로 90° 회전", lambda: self.want.emit("rotr"), size=21), button("trash", "선택한 페이지 삭제", lambda: self.want.emit("delpages"), size=21),
                        None, button("more", "페이지 메뉴", lambda: self.page_menu.emit(self.cursor().pos()), size=21), margins=(6, 0, 6, 0)))

    # 목차
    def _outline(self, v):
        self.toc = _TocTree()
        self.toc.itemClicked.connect(lambda i, _: self.go.emit(i.data(0, Qt.UserRole) - 1, None) if i.data(0, Qt.UserRole) > 0 else None)
        self.toc.itemChanged.connect(lambda *_: self._save_toc("목차 이름 변경"))
        self.toc.reordered.connect(lambda: self._save_toc("목차 순서 변경"))
        self.toc_empty = label("목차가 없습니다.\n+ 단추로 지금 페이지를 북마크하거나, 아래 단추로 제목을 찾아 목차를 만들 수 있습니다.", "sub", True)
        v.addWidget(self.toc_empty)
        v.addWidget(self.toc, 1)
        b = QPushButton("제목으로 목차 만들기")
        b.clicked.connect(self._auto_toc)
        v.addWidget(b)
        v.addLayout(row(button("plus", "지금 페이지에 북마크 추가 (Ctrl+D)", self.add_bookmark, size=21), button("edit", "이름 바꾸기", self._rename, size=21),
                        button("left", "한 단계 위로", lambda: self._level(-1), size=21), button("right", "한 단계 아래로", lambda: self._level(1), size=21),
                        button("bookmark", "지금 페이지로 연결 바꾸기", self._retarget, size=21), None, button("trash", "북마크 삭제", self._del_toc, size=21)))

    def _load_toc(self):
        t = self.toc
        t.blockSignals(True)
        t.clear()
        rows = self.s.doc.get_toc() if self.s else []
        path = []
        for lv, title, pg in rows:
            it = QTreeWidgetItem([title, str(pg) if pg > 0 else ""])
            it.setData(0, Qt.UserRole, pg)
            it.setFlags(it.flags() | Qt.ItemIsEditable)
            it.setTextAlignment(1, Qt.AlignRight | Qt.AlignVCenter)
            it.setForeground(1, QColor(theme.C["sub"]))
            path = path[:lv - 1]
            (path[-1].addChild if path else t.addTopLevelItem)(it)
            path.append(it)
        t.expandAll()
        t.blockSignals(False)
        self.toc_empty.setVisible(not rows)

    def _toc_rows(self):
        out = []

        def walk(it, lv):
            out.append([lv, it.text(0) or "제목 없음", it.data(0, Qt.UserRole)])
            for i in range(it.childCount()):
                walk(it.child(i), lv + 1)
        for i in range(self.toc.topLevelItemCount()):
            walk(self.toc.topLevelItem(i), 1)
        return out

    def _write_toc(self, rows, name):
        if self.s.allowed("modify"):
            self.s.doc.set_toc(rows)
            self.s.commit(name)
            self.changed.emit(name)
        else:
            self.want.emit("unlock")
        QTimer.singleShot(0, self._load_toc)

    def _save_toc(self, name):
        self._write_toc(self._toc_rows(), name)

    def add_bookmark(self):
        if not self.view:
            return
        n = self.view.current
        words = self.s.doc[n].get_text("text").strip().split("\n")[0][:40]
        t, ok = QInputDialog.getText(self, "북마크 추가", f"{n + 1}페이지 북마크 이름", text=words or f"{n + 1}페이지")
        if ok and t.strip():
            rows = self.s.doc.get_toc()
            at = next((i for i, r in enumerate(rows) if r[2] > n + 1), len(rows))
            lv = min(rows[at][0] if at < len(rows) else 1, (rows[at - 1][0] + 1) if at else 1)
            rows.insert(at, [lv if at else 1, t.strip(), n + 1])
            if at + 1 < len(rows) and rows[at + 1][0] > rows[at][0] + 1:
                rows[at][0] = rows[at + 1][0] - 1
            self._write_toc(rows, "북마크 추가")

    def _rename(self):
        if self.toc.currentItem():
            self.toc.editItem(self.toc.currentItem(), 0)

    def _retarget(self):
        i = self.toc.currentItem()
        if i:
            i.setData(0, Qt.UserRole, self.view.current + 1)

    def _del_toc(self):
        i = self.toc.currentItem()
        if i:
            (i.parent() or self.toc.invisibleRootItem()).removeChild(i)
            self._save_toc("북마크 삭제")

    def _level(self, d):
        rows, i = self._toc_rows(), self.toc.currentItem()
        if not i:
            return
        flat = _flat(self.toc)
        k = flat.index(i)
        new = rows[k][0] + d
        if new < 1 or (d > 0 and (k == 0 or new > rows[k - 1][0] + 1)):
            return
        lv, j = rows[k][0], k + 1
        rows[k][0] = new
        while j < len(rows) and rows[j][0] > lv:
            rows[j][0] += d
            j += 1
        self._write_toc(rows, "목차 단계 변경")

    def _auto_toc(self):
        from core.outline import detect_headings
        rows = detect_headings(self.s.doc)
        if rows:
            self._write_toc(rows, "목차 자동 생성")
        else:
            self.view.status.emit("제목으로 볼 만한 큰 글자를 찾지 못했습니다.")

    # 주석
    def _annots(self, v):
        self.alist = QListWidget()
        self.alist.setWordWrap(True)
        self.alist.itemClicked.connect(self._open_annot)
        self.a_empty = label("현재 주석이 없습니다.", "sub")
        self.a_empty.setAlignment(Qt.AlignCenter)
        v.addWidget(self.a_empty, 1)
        v.addWidget(self.alist, 1)
        self.del_btn = QPushButton("주석 일괄 삭제…")
        self.del_btn.setObjectName("danger")
        self.del_btn.clicked.connect(self._delete_menu)
        v.addWidget(self.del_btn)

    def _load_annots(self):
        self.alist.clear()
        self._kinds = {}
        if self.s:
            for pg in self.s.doc:
                for a in annots.items(pg):
                    k = annots.kind(a)
                    self._kinds[k] = self._kinds.get(k, 0) + 1
                    inf = a.info
                    t = annots.style_of(a)["text"] or inf.get("subject") or ""
                    it = QListWidgetItem(f"{pg.number + 1}쪽 · {annots.NAMES.get(k, k)}" + (f"\n{t[:90]}" if t else ""))
                    it.setIcon(theme.icon({"polygon": "shape", "polyline": "line", "freetext": "textbox"}.get(k, k), size=21))
                    it.setData(Qt.UserRole, (pg.number, a.xref))
                    self.alist.addItem(it)
        n = self.alist.count()
        self.a_empty.setVisible(not n)
        self.alist.setVisible(n > 0)
        self.del_btn.setEnabled(n > 0)

    def _open_annot(self, it):
        n, x = it.data(Qt.UserRole)
        a = annots.by_xref(self.s.doc[n], x)
        if a:
            self.go.emit(n, annots.rect(a))
            self.view.finish_box()
            self.view.select_annot(n, a)

    def _delete_menu(self):
        m = QMenu(self)
        m.addAction(f"모든 주석 삭제 ({sum(self._kinds.values())}개)", lambda: self._delete(None))
        m.addSeparator()
        for k, c in self._kinds.items():
            m.addAction(f"{annots.NAMES.get(k, k)}만 삭제 ({c}개)", lambda k=k: self._delete({k}))
        m.exec(self.del_btn.mapToGlobal(self.del_btn.rect().topLeft()))

    def _delete(self, kinds):
        if not self.s.allowed("annotate"):
            return self.want.emit("unlock")
        self.view.finish_box()
        self.view.clear_object()
        n = annots.delete_all(self.s.doc, kinds)
        self.s.commit(f"주석 {n}개 삭제")
        self.changed.emit(f"주석 {n}개 삭제")

    # 찾기
    def _search(self, v):
        self.query = QLineEdit(placeholderText="찾을 내용")
        self.query.setClearButtonEnabled(True)
        self.query.returnPressed.connect(self._enter)
        v.addWidget(self.query)
        self.case = QCheckBox("대소문자 구분")
        self.whole = QCheckBox("단어 단위")
        v.addLayout(row(self.case, self.whole, None))
        self.range = QLineEdit(placeholderText="모든 페이지 (예: 1-3, 5)")
        self.range.returnPressed.connect(self.find)
        v.addLayout(row(label("범위", "sub"), self.range))
        self.found = label("", "sub")
        self.prev = button("up", "이전 결과 (Shift+F3)", lambda: self.step(-1), size=19)
        self.next = button("down", "다음 결과 (F3)", lambda: self.step(1), size=19)
        v.addLayout(row(self.found, None, self.prev, self.next, spacing=2))
        self.hlist = QListWidget()
        self.hlist.setWordWrap(True)
        self.hlist.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.hlist.setResizeMode(QListWidget.Adjust)            # 패널 폭에 맞춰 줄을 다시 나눈다
        self.hlist.setSpacing(1)
        self.hlist.currentRowChanged.connect(self._pick)
        v.addWidget(self.hlist, 1)
        self.repl = QLineEdit(placeholderText="바꿀 내용")
        v.addWidget(self.repl)
        self.b1, self.b2 = QPushButton("바꾸기"), QPushButton("모두 바꾸기")
        self.b1.clicked.connect(lambda: self._replace(False))
        self.b2.clicked.connect(lambda: self._replace(True))
        v.addLayout(row(self.b1, self.b2))
        self.b3 = QPushButton("찾은 내용을 제거할 곳으로 표시")
        self.b3.clicked.connect(self._mark_all)
        v.addWidget(self.b3)
        self.hits, self._todo, self._key = [], [], None
        self.stimer = QTimer(self, interval=0)
        self.stimer.timeout.connect(self._scan)
        for w in (self.query, self.range):
            w.textChanged.connect(lambda _: setattr(self, "_key", None))
        for w in (self.case, self.whole):
            w.toggled.connect(lambda _: self.find() if self.query.text().strip() else None)

    def clear_hits(self):
        self.stimer.stop()
        self.hits, self._key = [], None
        self.hlist.clear()
        self.found.setText("")
        for b in (self.b1, self.b2, self.b3, self.prev, self.next):
            b.setEnabled(False)
        if self.view:
            self.view.show_hits([])

    def _enter(self):
        self.step(1) if self._key == self._state() and self.hits else self.find()

    def _state(self):
        return (self.query.text(), self.range.text(), self.case.isChecked(), self.whole.isChecked(), self.s and self.s.revision)

    def find(self, keep=None):
        self.clear_hits()
        q = self.query.text().strip()
        if not q or not self.view:
            return
        self.view.finish_box()
        self.pat = search.build_pattern(q, self.case.isChecked(), self.whole.isChecked())
        n = self.s.doc.page_count
        try:
            from core.pages import flat_ranges
            self._todo = flat_ranges(self.range.text(), n) if self.range.text().strip() else list(range(n))
        except ValueError as e:
            self.found.setText(str(e))
            return
        self._q, self._keep, self._total = q, keep, len(self._todo)
        self._key = self._state()
        self.stimer.start()

    def _scan(self):
        """화면이 멈추지 않도록 짧은 시간씩 나누어 찾는다."""
        end = time.perf_counter() + .02
        while self._todo and time.perf_counter() < end:
            p = self._todo.pop(0)
            page = self.s.doc[p]
            if search.quick_has(page, self._q, self.case.isChecked()):
                for h in search.find(page, self.pat):
                    self.hits.append(h)
                    if len(self.hits) <= 2000:
                        self.hlist.addItem(QListWidgetItem(f"{p + 1}쪽 · {h.context}"))
        if self._todo:
            self.found.setText(f"찾는 중… {self._total - len(self._todo)}/{self._total}쪽 · {len(self.hits)}개")
            return
        self.stimer.stop()
        ok = bool(self.hits)
        for b in (self.b1, self.b2, self.b3, self.prev, self.next):
            b.setEnabled(ok)
        if not ok:
            self.found.setText("찾은 내용이 없습니다.")
            return
        cur = self.view.current
        i = self._keep if self._keep is not None else next((i for i, h in enumerate(self.hits) if h.page >= cur), 0)
        self.hlist.setCurrentRow(min(i, len(self.hits) - 1))

    def _pick(self, i):
        if 0 <= i < len(self.hits) and not self.stimer.isActive():
            h = self.hits[i]
            self.found.setText(f"{i + 1} / {len(self.hits)}개")
            self.view.show_hits(self.hits, h)
            if h.rects:
                self.view.show_rect(h.page, h.rects[0])

    def step(self, d):
        if self._key != self._state():
            return self.find()
        if self.hits:
            self.hlist.setCurrentRow((self.hlist.currentRow() + d) % len(self.hits))

    def _mark_all(self):
        for h in self.hits:
            self.view.marks.setdefault(h.page, []).extend(h.rects)
        self.view.words = getattr(self.view, "words", set()) | {h.text for h in self.hits}
        self.view.show_marks()
        self.want.emit("redact_tool")

    def _replace(self, everything):
        if self._key != self._state():
            return self.find()
        if not self.s.allowed("modify"):
            return self.want.emit("unlock")
        from core.replace import FontNeeded, replace_hits
        from .fontask import settle
        i = self.hlist.currentRow()
        hits = self.hits if everything else [self.hits[i]] if i >= 0 else []
        if not hits:
            return
        while True:
            try:
                done, skipped = replace_hits(self.s, hits, self.pat, self.repl.text())
                break
            except FontNeeded as e:                 # 바꾸기 전으로 돌려놓고 대신 쓸 글꼴을 물어본 뒤 처음부터 다시 한다
                self.s.revert()
                if not settle(self.window(), self.s.swap, e.need):
                    self.view.reload()
                    self.view.status.emit("글꼴이 없어 바꾸지 않았습니다.")
                    return self.find(keep=i)
        if done:
            name = f"'{self._q}' {done}곳 바꾸기"
            self.s.commit(name)
            self.changed.emit(name)
        else:
            self.s.revert()
            self.view.reload()
        self.view.status.emit(f"{done}곳을 바꿨습니다." + (f" {skipped}곳은 편집할 수 없는 글자라 그대로 두었습니다." if skipped else ""))
        self.find(keep=None if everything else i)

    # 이력
    def _history(self, v):
        self.hist = QListWidget()
        self.hist.itemDoubleClicked.connect(lambda i: self.restore.emit(self.hist.row(i)))
        v.addWidget(self.hist, 1)
        b = QPushButton("선택한 시점으로 복구")
        b.clicked.connect(lambda: self.restore.emit(self.hist.currentRow()) if self.hist.currentRow() >= 0 else None)
        v.addWidget(b)

    def _load_history(self):
        self.hist.clear()
        if not self.s:
            return
        for i, st in enumerate(self.s.states):
            it = QListWidgetItem(f"{st.label}\n{time.strftime('%H:%M:%S', time.localtime(st.time))}" + ("  · 저장됨" if i == self.s.saved else ""))
            if i > self.s.index:
                it.setForeground(QColor(theme.C["sub"]))
            it.setIcon(theme.icon("check" if i == self.s.index else "history", theme.C["accent"] if i == self.s.index else theme.C["sub"], 18))
            self.hist.addItem(it)
        self.hist.setCurrentRow(self.s.index)
        self.hist.scrollToItem(self.hist.item(self.s.index))


def _flat(tree):
    out = []

    def walk(i):
        out.append(i)
        for k in range(i.childCount()):
            walk(i.child(k))
    for k in range(tree.topLevelItemCount()):
        walk(tree.topLevelItem(k))
    return out


class _TocTree(QTreeWidget):
    reordered = Signal()

    def __init__(self):
        super().__init__()
        self.setColumnCount(2)
        self.setHeaderHidden(True)
        h = self.header()
        h.setStretchLastSection(False)
        h.setSectionResizeMode(0, h.ResizeMode.Stretch)
        h.setSectionResizeMode(1, h.ResizeMode.ResizeToContents)
        self.setIndentation(14)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setEditTriggers(QAbstractItemView.EditKeyPressed)

    def dropEvent(self, e):
        self.blockSignals(True)
        super().dropEvent(e)
        self.blockSignals(False)
        QTimer.singleShot(0, self.reordered.emit)


