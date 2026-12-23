"""주 화면: 메뉴·도구 막대·탭과 모든 기능의 연결."""
import errno
import os
import shutil
import sys
import time

import pymupdf
from PySide6.QtCore import QRect, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QImage, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLineEdit, QMainWindow, QMenu,
                               QProgressDialog, QPushButton, QSplitter, QStackedWidget, QTabBar, QToolButton, QVBoxLayout, QWidget)

from core import assoc, marks, pages, redact, tables
from core import textmodel as tm
from core.paths import APP_NAME, settings
from core.session import IMAGE_EXT, PasswordNeeded, Session, discard, unfinished

from . import annots, dialogs as D, fontask, jobs, theme
from .annots import MARKUP, SHAPES
from .canvas import DocView, guarded
from .compareview import CompareWindow
from .home import Home
from .keyhints import KeyHints
from .options import OptionBar, change_char, change_para, change_run
from .panes import Panes
from .sidebar import Sidebar
from .widgets import Sheet, Toast, ask, button, choose, fit_screen, label, rule, tell

PERM_TEXT = {"modify": "편집", "copy": "복사", "print": "인쇄", "annotate": "주석 추가", "assemble": "페이지 구성 변경"}


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(theme.app_icon())
        self.setAcceptDrops(True)
        self.setMinimumSize(860, 480)             # FHD 150% 노트북(1280×720)과 그보다 작은 화면에도 다 들어가게
        self.views = []
        self.style_ = {"stroke": "#ff3b30", "fill": "", "width": 2.0, "opacity": 1.0, "highlight": "#ffe45c", "underline": "#0a7aff", "strike": "#ff3b30",
                       "mark_opacity": 1.0, "run": {"f": ["Malgun Gothic"], "z": 12.0, "c": "#000000"}}
        self.style_.update(settings.get("style", {}))
        self._build()
        self._menus()
        g = settings.get("window")
        if g:
            fit_screen(self, *g[:2])
            if g[2]:
                self.setWindowState(Qt.WindowMaximized)
        else:
            fit_screen(self, 1440, 920)
        self._refresh()

    # ── 화면 구성 ──
    def _build(self):
        root = QWidget()
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("toolbar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(12, 6, 12, 6)
        h.setSpacing(2)
        self.tb = {}

        def add(key, ic, text, tip, slot, check=False):
            b = button(ic, tip, slot, check, text, 25)
            b.setMinimumWidth(62)
            self.tb[key] = b
            h.addWidget(b)
            return b

        def gap():
            h.addSpacing(5)
            h.addWidget(rule(True))
            h.addSpacing(5)
        add("side", "sidebar", "패널", "왼쪽 패널 보이기/숨기기 (F4)", lambda: self.toggle_side(), True)
        add("open", "open", "열기", "PDF 열기 (Ctrl+O)", self.open_dialog)
        add("save", "save", "저장", "저장 (Ctrl+S)", self.save)
        gap()
        add("undo", "undo", "되돌리기", "실행 취소 (Ctrl+Z)", self.undo)
        add("redo", "redo", "다시 실행", "다시 실행 (Ctrl+Y)", self.redo)
        gap()
        self.tools = {}
        for k, ic, t, tip in (("select", "cursor", "선택", "텍스트 선택·복사 (V)"), ("edit", "edit", "편집", "글자·이미지 편집 (E)"), ("addtext", "textbox", "글상자", "글상자 추가 (T)")):
            self.tools[k] = add(k, ic, t, tip, lambda _=0, k=k: self.set_tool(k), True)
        self.mark_kind, self.shape_kind = "highlight", "rect"
        add("mark", "highlight", "형광펜", "형광펜·밑줄·취소선 (H)", lambda: self.set_tool(self.mark_kind), True)
        add("shape", "shape", "도형", "도형·선·화살표·펜 (R)", lambda: self.set_tool(self.shape_kind), True)
        add("image", "image", "이미지", "이미지 넣기 (I)", self.insert_image)
        add("sign", "sign", "서명", "서명·도장 넣기 (G)", self.sign)
        self.tools["redact"] = add("redact", "redact", "민감 정보 제거", "민감한 정보 제거 (D)", lambda: self.set_tool("redact"), True)
        self.tools["table"] = add("table", "table", "표 추출", "표를 골라 엑셀로 저장하거나 복사 (B)", lambda: self.set_tool("table"), True)
        h.addStretch(1)
        pb = add("panes", "panes", "분할", "문서를 최대 3개까지 한 화면에 띄우기", None)
        pb.setPopupMode(QToolButton.InstantPopup)
        self.panes_menu = QMenu(pb)
        pb.setMenu(self.panes_menu)
        add("find", "search", "찾기", "찾기 및 바꾸기 (Ctrl+F)", self.find)
        v.addWidget(bar)
        self.opts = OptionBar()
        v.addWidget(self.opts)
        self.tabs = QTabBar()
        self.tabs.setTabsClosable(False)
        self.tabs.setMovable(False)
        self.tabs.setExpanding(False)
        self.tabs.setElideMode(Qt.ElideMiddle)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.currentChanged.connect(self._tab)
        self.tabs.hide()
        v.addWidget(self.tabs)
        self.split = QSplitter()
        self.split.setHandleWidth(7)
        self.split.setMinimumHeight(190)
        self.split.setChildrenCollapsible(False)
        self.side = Sidebar()
        self.side.setMinimumWidth(246)
        self.stack = QStackedWidget()
        self.welcome = Home(self)
        self.stack.addWidget(self.welcome)
        self.panes = Panes(self)
        self.stack.addWidget(self.panes)
        self.panes.counted.connect(self._counted)
        self.toast = Toast(root, self.stack)
        for w in (self.side, self.stack):
            self.split.addWidget(w)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([settings.get("side_w", 252), 1000])
        self.split.splitterMoved.connect(self._keep_widths)
        v.addWidget(self.split, 1)
        st = QFrame()
        st.setObjectName("statusbar")
        h = QHBoxLayout(st)
        h.setContentsMargins(16, 4, 12, 4)
        self.msg = label("", "sub")
        h.addWidget(self.msg, 1)
        self.page_box = QLineEdit()
        self.page_box.setFixedWidth(56)
        self.page_box.setAlignment(Qt.AlignCenter)
        self.page_box.setToolTip("페이지 번호를 입력해 이동")
        self.page_box.setAccessibleName("페이지 번호")
        self.page_box.returnPressed.connect(self._go_page)
        self.page_n = label("", "sub")
        self.zoom_box = QComboBox()
        self.zoom_box.setEditable(True)
        self.zoom_box.setFixedWidth(122)
        self.zoom_box.setToolTip("확대 비율")
        self.zoom_box.addItems(["너비에 맞춤", "페이지에 맞춤", "50%", "75%", "100%", "125%", "150%", "200%", "400%"])
        self.zoom_box.activated.connect(lambda _: self._zoom_text())
        self.zoom_box.lineEdit().returnPressed.connect(self._zoom_text)
        self.nav = [button("left", "이전 페이지 (Ctrl+PgUp)", lambda: self._move_page(-1), size=20), self.page_box, self.page_n, button("right", "다음 페이지 (Ctrl+PgDn)", lambda: self._move_page(1), size=20),
                    button("minus", "축소 (Ctrl+-)", lambda: self._zoom(1 / 1.2), size=20), self.zoom_box, button("plus", "확대 (Ctrl++)", lambda: self._zoom(1.2), size=20)]
        for w in self.nav:
            h.addWidget(w)
        v.addWidget(st)
        self._msg_timer = QTimer(self, singleShot=True, interval=6000)
        self._msg_timer.timeout.connect(lambda: self.msg.setText(""))
        s = self.side
        s.go.connect(self._go)
        s.changed.connect(lambda n: self._changed(n))
        s.restore.connect(self.restore)
        s.want.connect(self._want)
        s.page_menu.connect(self.page_menu)
        s.pages.moved.connect(self.move_pages)
        s.pages.dropped_files.connect(lambda f, at: self.insert_files(f, at))
        i = self.opts
        i.char.connect(self._char)
        i.para.connect(self._para)
        i.boxed.connect(self._boxed)
        i.style.connect(self._style)
        i.action.connect(self._action)
        i.kind.connect(self._kind)
        self.side_on = settings.get("side", True)

    def _keep_widths(self, *_):
        """끌어서 바꾼 패널 폭을 기억한다(끄는 동안 파일에 계속 쓰지 않도록 잠시 모아서)."""
        if not hasattr(self, "_wide"):
            self._wide = QTimer(self, singleShot=True, interval=400)
            self._wide.timeout.connect(lambda: settings.set("side_w", self.side.width()) if self.side.isVisible() else None)
        self._wide.start()

    def _kind(self, k):
        """설정 막대에서 형광펜·밑줄·취소선이나 도형 종류를 바꾼다."""
        if k in MARKUP:
            self.mark_kind = k
            self._swap(self.tb["mark"], k, MARKUP[k])
        else:
            self.shape_kind = k
            self._swap(self.tb["shape"], k, SHAPES[k])
        self.set_tool(k)

    @staticmethod
    def _swap(b, ic, text):
        b.setProperty("iconName", ic)
        b.setIcon(theme.icon(ic, size=25))
        b.setText(text)

    def _menus(self):
        mb = self.menuBar()
        self.acts = {}

        def menu(title, *items, into=None):
            m = into or mb.addMenu(title)
            for it in items:
                if it is None:
                    m.addSeparator()
                    continue
                key, text, slot, *sc = it
                if key in self.acts:
                    m.addAction(self.acts[key])
                    continue
                a = QAction(text, self)
                if sc:
                    a.setShortcuts([QKeySequence(x) for x in sc])
                a.triggered.connect(lambda _=0, f=slot: f())
                self.acts[key] = a
                m.addAction(a)
            return m
        f = menu("파일(&F)", ("new", "새 문서", self.new, "Ctrl+N"), ("open", "열기…", self.open_dialog, "Ctrl+O"))
        self.recent_menu = f.addMenu("최근 문서")
        self.recent_menu.aboutToShow.connect(self._recent)
        menu("", None, ("save", "저장", self.save, "Ctrl+S"), ("saveas", "다른 이름으로 저장…", self.save_as, "Ctrl+Shift+S"), None,
             ("merge", "PDF 병합…", self.merge, "Ctrl+M"), ("split", "PDF 분할…", self.split_pdf), ("img2pdf", "이미지를 PDF로…", self.images_to_pdf, "Ctrl+G"), ("convert", "다른 형식으로 변환…", self.convert),
             ("compress", "용량 줄이기…", self.compress), None, ("folder", "파일 위치 열기", self.open_folder), ("print", "인쇄…", self.print_, "Ctrl+P"), None,
             ("close", "닫기", lambda: self.close_tab(), "Ctrl+W"), ("quit", "끝내기", self.close), into=f)
        menu("편집(&E)", ("undo", "실행 취소", self.undo, "Ctrl+Z"), ("redo", "다시 실행", self.redo, "Ctrl+Y", "Ctrl+Shift+Z"), None, ("copy", "복사", self.copy, "Ctrl+C"),
             ("all", "모두 선택", self.select_all, "Ctrl+A"), ("del", "선택 항목 삭제", self.delete_sel), None, ("find", "찾기 및 바꾸기", self.find, "Ctrl+F", "Ctrl+H"),
             ("next", "다음 찾기", lambda: self.side.step(1), "F3"), ("prev", "이전 찾기", lambda: self.side.step(-1), "Shift+F3"), None,
             ("history", "편집 이력", lambda: self.show_side("history")), ("original", "원본으로 되돌리기", lambda: self.restore(0)))
        menu("보기(&V)", ("zin", "확대", lambda: self._zoom(1.2), "Ctrl++", "Ctrl+="), ("zout", "축소", lambda: self._zoom(1 / 1.2), "Ctrl+-"), ("z100", "실제 크기", lambda: self.view and self.view.set_zoom(1), "Ctrl+1"),
                  ("zw", "너비에 맞춤", lambda: self.view and self.view.set_fit("width"), "Ctrl+2"), ("zp", "페이지에 맞춤", lambda: self.view and self.view.set_fit("page"), "Ctrl+0"), None,
                  ("pprev", "이전 페이지", lambda: self._move_page(-1), "Ctrl+PgUp"), ("pnext", "다음 페이지", lambda: self._move_page(1), "Ctrl+PgDown"))
        self.pmenu = menu("페이지(&P)", ("blank", "빈 페이지 삽입…", self.insert_blank), ("ins", "다른 PDF 페이지 삽입…", self.insert_pdf), ("rep", "페이지 교체…", self.replace_page), ("dup", "페이지 복제", self.dup_pages),
                          ("delp", "페이지 삭제", self.del_pages), None, ("rotr", "오른쪽으로 90° 회전", lambda: self.rotate(90), "Ctrl+R"), ("rotl", "왼쪽으로 90° 회전", lambda: self.rotate(-90), "Ctrl+Shift+R"),
                          None, ("crop", "페이지 자르기", lambda: self.set_tool("crop")), ("size", "페이지 크기 변경…", self.resize_pages), None, ("extract", "선택한 페이지로 새 PDF 만들기…", self.extract_pages), ("split", "", None), None,
                          ("selall", "모든 페이지 선택", lambda: self._select_pages("all")), ("selodd", "홀수 페이지 선택", lambda: self._select_pages("odd")), ("seleven", "짝수 페이지 선택", lambda: self._select_pages("even")))
        menu("", ("ocr", "글자 인식(OCR)…", self.ocr), ("table", "표 추출", lambda: self.set_tool("table")), ("compare", "차이점 찾기…", lambda: self.compare()), ("wm", "워터마크 넣기…", self.watermark), ("wmdel", "워터마크 제거", self.remove_watermark), None,
             ("sign", "서명·도장…", self.sign), None, ("mark", "북마크 추가", self.bookmark, "Ctrl+D"), ("toc", "목차 관리", lambda: self.show_side("outline")), ("notes", "주석 관리", lambda: self.show_side("annots")), None,
             ("convert", "", None), ("compress", "", None), ("merge", "", None), ("split", "", None), None, into=(tools := mb.addMenu("도구(&T)")))
        self._warn_menu(tools.addMenu("없는 글꼴 경고"))
        menu("보호(&S)", ("sec", "암호 및 권한 설정…", self.security), ("unsec", "암호와 제한 해제…", self.remove_security), ("unlock", "권한 암호 입력…", self.unlock), None,
             ("redact", "민감한 정보 제거", lambda: self.set_tool("redact")), ("rfind", "민감한 정보 자동 찾기…", self.find_sensitive))
        hm = menu("도움말(&H)", ("assoc", "PDF 연결 프로그램 설정…", self.file_assoc), ("about", "프로그램 정보", self.about), None)
        tm_ = hm.addMenu("화면 모드")
        g = QActionGroup(self)
        for k, t in (("light", "라이트 모드"), ("dark", "다크 모드"), ("auto", "윈도우 설정 따르기")):
            a = tm_.addAction(t, lambda k=k: self.set_theme(k))
            a.setCheckable(True)
            a.setChecked(settings.get("theme", "auto") == k)
            g.addAction(a)
        g = QActionGroup(self)
        self.pane_acts = []
        for n, t in ((1, "한 문서만 보기"), (2, "2개로 분할하여 보기"), (3, "3개로 분할하여 보기")):
            a = QAction(t, self)
            a.setShortcut(QKeySequence(f"Ctrl+Alt+{n}"))
            a.setCheckable(True)
            a.setChecked(n == 1)
            a.triggered.connect(lambda _=0, n=n: self.side_by_side(n))
            g.addAction(a)
            self.pane_acts.append(a)
        self.sync_act = QAction("함께 스크롤", self)
        self.sync_act.setCheckable(True)
        self.sync_act.toggled.connect(lambda on: setattr(self.panes, "sync", on))
        self.panes_menu.addActions(self.pane_acts)
        self.panes_menu.addSeparator()
        self.panes_menu.addAction(self.sync_act)
        self.addActions(self.pane_acts)
        for key, fn in (("F4", self.toggle_side), ("F11", self.fullscreen), ("F1", self.keys)):      # 메뉴에는 없지만 단축키는 그대로 쓴다
            QShortcut(QKeySequence(key), self).activated.connect(lambda f=fn: f())
        for key, t in (("V", "select"), ("E", "edit"), ("T", "addtext"), ("D", "redact"), ("B", "table")):
            self._key(key, lambda t=t: self.set_tool(t))
        self._key("H", lambda: self.set_tool(self.mark_kind))
        self._key("R", lambda: self.set_tool(self.shape_kind))
        self._key("I", self.insert_image)
        self._key("G", self.sign)
        self.hints = KeyHints(self, self._hints)
        self.need_doc = [a for k, a in self.acts.items() if k not in ("new", "open", "merge", "img2pdf", "compare", "quit", "assoc", "about")]

    def _warn_menu(self, m):
        """글꼴에 없는 글자를 고칠 때 경고할지 고른다. 경고 창에서 고른 값도 여기에 보인다."""
        g = QActionGroup(self)
        acts = {}
        for k, t in (("show", "항상 표시"), ("5min", "5분간 무시"), ("never", "항상 무시")):
            a = acts[k] = m.addAction(t, lambda k=k: fontask.mute(k))
            a.setCheckable(True)
            g.addAction(a)
        m.aboutToShow.connect(lambda: acts[fontask.muted()].setChecked(True))

    def _hints(self):
        """Alt를 누르고 있을 때 보여 줄 (단추, 단축키)."""
        t = self.tb
        out = [(t[k], s) for k, s in (("side", "F4"), ("open", "Ctrl+O"), ("save", "Ctrl+S"), ("undo", "Ctrl+Z"), ("redo", "Ctrl+Y"), ("select", "V"), ("edit", "E"), ("addtext", "T"),
                                      ("mark", "H"), ("shape", "R"), ("image", "I"), ("sign", "G"), ("redact", "D"), ("table", "B"), ("panes", "Ctrl+Alt+2"), ("find", "Ctrl+F"))]
        out += zip(self.nav, ("Ctrl+PgUp", None, None, "Ctrl+PgDn", "Ctrl+-", None, "Ctrl++"))
        return [x for x in (*out, *self.welcome.hints()) if x[1]]

    def _key(self, key, fn):
        """글자를 입력하는 중이 아닐 때만 동작하는 한 글자 단축키."""
        s = QShortcut(QKeySequence(key), self.stack)
        s.setContext(Qt.WidgetWithChildrenShortcut)

        def go():
            if self.view and not self.view.box:
                fn()
        s.activated.connect(go)
        self.keys_ = getattr(self, "keys_", []) + [s]

    # ── 현재 문서 ──
    @property
    def view(self):
        i = self.tabs.currentIndex()
        return self.views[i] if 0 <= i < len(self.views) else None

    @property
    def s(self):
        return self.view.s if self.view else None

    def say(self, t):
        self.msg.setText(t)
        self._msg_timer.start()
        self.toast.show_text(t)

    def _tab(self, i):
        for v in self.views:
            v.finish_box()
        v, old = self.view, self._last
        self._last = v
        if v:
            self.panes.show_view(v)
        self.stack.setCurrentWidget(self.panes if v or len(self.panes.list) > 1 else self.welcome)
        self.side.set_view(v)
        if v:
            keep = old in self.views and old is not v and self.panes.pane_of(old) and old.tool in ("edit", *MARKUP, *SHAPES)
            self.set_tool(old.tool if keep else "select")
            v.setFocus()
        self._refresh()

    _last = None

    # ── 화면 분할 ──
    def pick_view(self, v):
        """분할 화면에서 누른 문서를 작업할 문서로 삼는다."""
        if v in self.views and v is not self.view:
            self.tabs.setCurrentIndex(self.views.index(v))

    def side_by_side(self, n):
        for v in self.views:
            v.finish_box()
        self.panes.set_count(n)
        self._tab(self.tabs.currentIndex())

    def _counted(self, n):
        self.pane_acts[n - 1].setChecked(True)
        self._refresh()

    def _add(self, session):
        v = DocView(session, self.style_)
        v.page_changed.connect(self._page)
        v.zoom_changed.connect(self._zoomed)
        v.selection_changed.connect(self._inspect)
        v.committed.connect(self._changed_view)
        v.status.connect(self.say)
        v.tool_done.connect(lambda: self.set_tool("select" if self.view.tool in (*SHAPES, "stamp") else "edit" if self.view.tool == "addtext" else "select", True))
        v.context.connect(self._context)
        v.focused.connect(lambda: self.pick_view(v))
        v.scrolled.connect(lambda a, b: self.panes.scrolled(v, a, b))
        v.blocked.connect(self.denied)
        v.table.connect(self.extract_table)
        self.views.append(v)
        v.setParent(self.panes.shelf)
        i = self.tabs.addTab(session.name)
        x = button("close", "탭 닫기 (Ctrl+W)", lambda: self.close_tab(self.views.index(v)), size=14)
        x.setFixedSize(26, 26)
        self.tabs.setTabButton(i, QTabBar.RightSide, x)
        self.tabs.setCurrentIndex(i)
        if len(self.views) == 1:
            self._tab(0)
        QTimer.singleShot(0, v.apply_fit)
        return v

    def _refresh(self):
        """단추·메뉴·제목을 현재 상태에 맞춘다."""
        v, s = self.view, self.s
        on = v is not None
        self.tabs.setVisible(len(self.views) > 0)
        for i, w in enumerate(self.views):
            self.tabs.setTabText(i, ("● " if w.s.dirty else "") + w.s.name)
            self.tabs.setTabToolTip(i, w.s.path or "아직 저장하지 않은 문서")
        self.panes.refresh()
        self.setWindowTitle(f"{s.name} - {APP_NAME}" if s else APP_NAME)
        for a in self.need_doc:
            a.setEnabled(on)
        for k, b in self.tb.items():
            if k != "open":
                b.setEnabled(on or k == "panes" and len(self.panes.list) > 1)      # 빈 분할 화면에서는 한 화면으로 돌아갈 수 있어야 한다
            if not on and b.isCheckable():
                b.setChecked(False)
        self.side.setVisible(on and self.side_on)
        self.opts.setVisible(on)
        self.tb["side"].setChecked(on and self.side_on)       # 문서를 열면 지난번 상태를 따른다
        for w in self.nav:
            w.setVisible(on)
        if on:
            for k, ok in (("undo", s.can_undo or bool(v.box)), ("redo", s.can_redo)):
                self.acts[k].setEnabled(ok)
                self.tb[k].setEnabled(ok)
            for k, ok in (("save", s.dirty or not s.path), ):
                self.tb[k].setEnabled(ok)
            self.acts["unsec"].setEnabled(s.encrypted)
            self.acts["unlock"].setEnabled(not s.full_access)
            self.acts["folder"].setEnabled(bool(s.path))
            self._page(v.current)
            self._zoomed(v.zoom)
        elif self.stack.currentWidget() is self.welcome:
            self.welcome.setFocus()                 # 단추 하나가 이유 없이 강조되어 보이지 않게 한다
        self._inspect()

    def _page(self, n):
        v = self.view
        if v:
            self.page_box.setText(str(v.current + 1))
            self.page_n.setText(f"/ {v.s.doc.page_count}")
            self.side.pages.set_current(v.current)

    def _zoomed(self, z):
        if self.view:
            self.zoom_box.setEditText(f"{self.view.zoom * 100:.0f}%")

    def _go_page(self):
        if self.view and self.page_box.text().strip().isdigit():
            self.view.go_to(max(0, min(int(self.page_box.text()) - 1, self.s.doc.page_count - 1)))
        self._page(0)

    def _move_page(self, d):
        self.view.go_to(self.view.current + d)

    def _zoom(self, f):
        if self.view:
            self.view.set_zoom(self.view.zoom * f)

    def _zoom_text(self):
        t = self.zoom_box.currentText()
        if self.view:
            if "너비" in t or "페이지" in t:
                self.view.set_fit("width" if "너비" in t else "page")
            else:
                try:
                    self.view.set_zoom(float(t.strip(" %")) / 100)
                except ValueError:
                    pass
            self._zoomed(0)

    def _go(self, n, r):
        if self.view:
            self.view.show_rect(n, r) if r is not None else self.view.go_to(n)

    def _changed_view(self, name):
        self.side.refresh()
        self._refresh()

    def _changed(self, name="", structure=False):
        """캔버스 밖에서 문서가 바뀐 뒤 화면 전체를 갱신한다."""
        self.view.reload(structure)
        self.side.refresh()
        self._refresh()
        if name:
            self.say(name)

    # ── 도구와 속성 패널 ──
    def set_tool(self, k, quiet=False):
        v = self.view
        if not v:
            return
        if k in ("edit", "addtext", "redact") and not quiet and not self.allow("modify"):
            k = "select"
        elif k in (*MARKUP, *SHAPES) and not quiet and not self.allow("annotate"):
            k = "select"
        elif k == "crop" and not self.allow("assemble") or k == "table" and not quiet and not self.allow("copy"):
            k = "select"
        if k in MARKUP and v.text_sel:          # 이미 선택한 글이 있으면 바로 표시
            v.markup(k)
            k = "select"
        if v.tool != k or not quiet:
            if quiet and (v.obj or v.box):      # 방금 넣은 것을 고른 채로 도구만 바꾼다
                v.tool = k
                v.viewport().setCursor(v._tool_cursor())
            else:
                v.set_tool(k)
        for n, b in self.tools.items():
            b.setChecked(n == k)
        self.tb["mark"].setChecked(k in MARKUP)
        self.tb["shape"].setChecked(k in SHAPES)
        self._inspect()

    def _inspect(self):
        v = self.view
        if not v or not v.s.doc:
            return
        i, o = self.opts, v.obj
        if v.box:
            b = v.box
            r = b.result()
            i.show_text(b.current_run(), b.current_para(), r, words=tm.box_text(r))
        elif v.sel:
            b = v.sel[0][1]
            i.show_text(b["paras"][0]["runs"][0], b["paras"][0], b if len(v.sel) == 1 else None, words="  /  ".join(tm.box_text(x[1]) for x in v.sel))
        elif o and o["kind"] == "image":
            i.show_image(o["ref"].bbox, self._image_info(o["ref"]))
        elif o:
            pg = v.s.doc[o["page"]]
            a = annots.by_xref(pg, o["xref"])
            if a:
                st = annots.style_of(a)
                i.show_shape(o["type"], st, True)
        elif v.crop or v.tool == "crop":
            i.show_crop(bool(v.crop))
        elif v.tool == "redact":
            i.show_redact(v.marks)
        elif v.tool == "table":
            i.show_table(len(v._grids.get(v.current, (0, ()))[1]))
        elif v.tool == "stamp":
            i.show_page("stamp")
        elif v.tool == "addtext":
            i.show_text(tm.new_run(**self.style_["run"]), tm.new_para(lh=1.4), None, "글자를 넣을 곳을 누르거나, 끌어서 글상자 크기를 정하세요.", editing=False)
        elif v.tool in SHAPES:
            i.show_shape(v.tool, self.style_, False)
        elif v.tool in MARKUP:
            i.show_shape(v.tool, {"stroke": self.style_[v.tool], "fill": "", "width": 1, "opacity": self.style_["mark_opacity"]}, False)
        else:
            i.show_doc(self._doc_info(), not v.s.full_access, v.text_sel["text"] if v.text_sel else "")

    def _doc_info(self):
        s, v = self.s, self.view
        p = s.doc[v.current].rect
        lines = [f"{s.doc.page_count}쪽", D.size_text(s.states[s.index].size), f"{p.width * 25.4 / 72:.0f} × {p.height * 25.4 / 72:.0f} mm"]
        if s.encrypted:
            lines.append("암호로 보호됨")
        if not s.full_access:
            no = [t for k, t in PERM_TEXT.items() if not s.allowed(k)]
            if no:
                lines.append("제한된 기능: " + ", ".join(no))
        return "  ·  ".join(lines)

    def _image_info(self, ref):
        try:
            d = self.s.doc.extract_image(ref.xref)
            return f"{d['width']} × {d['height']}px · {d['ext'].upper()} · {D.size_text(len(d['image']))} · {d['width'] * 72 / max(ref.bbox.width, .1):.0f} DPI"
        except Exception:
            return ""

    def _char(self, key, val):
        v = self.view
        if v.box:
            v.box.each_format(lambda f: change_char(f, key, val))
            self._keep_focus()
        elif v.sel:
            def fn(b):
                for p in b["paras"]:
                    for r in p["runs"]:
                        change_run(r, key, val)
            v.apply_multi(fn, "글자 서식 변경")
        elif v.tool == "addtext":
            r = tm.new_run(**self.style_["run"])
            change_run(r, key, val)
            r.pop("t")
            self.style_["run"] = r
            self._save_style()
        self._inspect()

    def _keep_focus(self):
        """속성 단추를 누른 뒤에도 바로 이어서 입력할 수 있게 한다."""
        w = QApplication.focusWidget()
        if not isinstance(w, (QLineEdit, QComboBox)) and not w or isinstance(w, QToolButton):
            self.view.setFocus()
            self.view.box.text.setFocus()

    def _para(self, key, val):
        v = self.view
        if v.box:
            v.box.each_para(lambda f: change_para(f, key, val))
            self._keep_focus()
        elif v.sel:
            v.apply_multi(lambda b: [p.update({key: val}) for p in b["paras"]], "문단 서식 변경")
        self._inspect()

    def _boxed(self, key, val):
        v = self.view
        if v.box:
            b = v.box
            if key in ("x", "y"):
                b.setX(val) if key == "x" else b.setY(val)
            elif key == "w":
                b.resized(val, b.h, "e")
            elif key == "h":
                b.resized(b.w, val, "s")
            elif key == "angle":
                b.set_angle(val)
            else:
                if key == "valign" and val != "top" and b.lay.min_h < b.lay.content_h:
                    b.lay.min_h = max(b.h, b.box["h"]) * tm.K
                setattr(b.lay, key, bool(val) if key == "word" else val)
                b.lay.relayout()
                b._geom()
            b.update()
        elif v.sel:
            v.apply_multi(lambda b: (b.update({key: val}), key == "w" and b.pop("grow", None)), "글상자 조절")
        self._inspect()

    def _style(self, key, val):
        v = self.view
        if v.obj and v.obj["kind"] == "annot":
            if self.allow("annotate"):
                v.style_annot(**{key: val})
            return
        if v.tool in MARKUP and key == "stroke":
            self.style_[v.tool] = val or self.style_[v.tool]
        elif v.tool in MARKUP and key == "opacity":
            self.style_["mark_opacity"] = val
        elif key in self.style_:
            self.style_[key] = val
        self._save_style()

    def _save_style(self):
        settings.set("style", dict(self.style_))

    def _action(self, k):
        v = self.view
        if k == "delete":
            v.delete_box() if v.box else v.delete_selection()
        elif k.startswith("img:"):
            _, key, x = k.split(":")
            x, r = float(x), pymupdf.Rect(v.obj["ref"].bbox)
            if key == "x":
                r = r + (x - r.x0, 0, x - r.x0, 0)
            elif key == "y":
                r = r + (0, x - r.y0, 0, x - r.y0)
            else:
                f = x / (r.width if key == "w" else r.height)
                keep = self.opts.im_keep.isChecked()
                r.x1 = r.x0 + r.width * (f if key == "w" or keep else 1)
                r.y1 = r.y0 + r.height * (f if key == "h" or keep else 1)
            v.set_object_rect(r)
        elif k == "img_replace":
            f = self._pick_image("교체할 이미지")
            if f:
                v.replace_image(f)
        elif k == "img_save":
            self._save_image(v.obj["ref"])
        elif k == "table_page":
            self._tables_of([v.current])
        elif k == "table_all":
            self._tables_of(range(v.s.doc.page_count))
        elif k == "crop_apply":
            self.apply_crop()
        elif k == "crop_reset":
            pages.crop(self.s.doc, self._scope(self.opts.c_scope.currentData()))
            self.s.commit("자르기 되돌리기")
            self._changed("자른 페이지를 되돌렸습니다.", True)
        elif k == "unlock":
            self.unlock()
        else:
            {"redact_find": self.find_sensitive, "redact_undo": v.undo_mark, "redact_clear": v.clear_marks, "redact_apply": self.apply_redact}[k]()

    def _want(self, k):
        {"blank": self.insert_blank, "dup": self.dup_pages, "rotr": lambda: self.rotate(90), "delpages": self.del_pages, "unlock": lambda: self.denied("modify"),
         "redact_tool": lambda: self.set_tool("redact")}[k]()

    # ── 권한 ──
    def allow(self, what):
        if self.s.allowed(what):
            return True
        self.denied(what)
        return False

    def denied(self, what):
        if ask(self, f"이 문서는 {PERM_TEXT.get(what, what)} 기능이 막혀 있습니다", "문서를 만든 사람이 사용을 제한했습니다. 권한 암호를 알고 있으면 제한을 풀 수 있습니다.", "권한 암호 입력"):
            self.unlock()

    def unlock(self):
        wrong = False
        while True:
            pw = D.Password.get(self, "권한 암호 입력", "권한 암호를 입력하면 이 문서의 모든 기능을 쓸 수 있습니다.", wrong)
            if pw is None:
                return False
            if self.s.unlock(pw):
                self._refresh()
                self.say("제한을 풀었습니다. 보호 메뉴에서 암호를 없애거나 바꿀 수 있습니다.")
                return True
            wrong = True

    # ── 파일 ──
    def new(self):
        self._add(Session())

    def open_dialog(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "열기", settings.get("dir", ""), f"PDF·이미지 (*.pdf {' '.join('*' + e for e in IMAGE_EXT)});;{D.PDF}")
        for f in fs:
            self.open_file(f)

    def load(self, path):
        """암호를 물어 가며 문서를 연다. 취소하거나 실패하면 None."""
        pw, wrong = "", False
        while True:
            try:
                return Session(path, pw)
            except PasswordNeeded:
                pw = D.Password.get(self, "암호가 필요한 문서입니다", f"문서를 열려면 암호를 입력해 주세요.\n파일: {os.path.basename(path)}", wrong)
                if pw is None:
                    return None
                wrong = True
            except FileNotFoundError:
                return tell(self, "파일을 찾을 수 없습니다", "파일이 옮겨졌거나 이름이 바뀌었는지 확인해 주세요.", path)
            except PermissionError:
                return tell(self, "파일을 읽을 수 없습니다", "다른 프로그램이 쓰고 있거나 읽을 권한이 없는 파일입니다.", path)
            except OSError as e:
                if e.errno in (errno.ENOSPC, errno.EFBIG):
                    return tell(self, "저장 공간이 부족합니다", "문서를 열려면 윈도우가 설치된 드라이브에 문서 크기만큼 빈 공간이 필요합니다.", os.path.basename(path))
                return tell(self, "파일을 읽을 수 없습니다", "드라이브나 네트워크 연결을 확인해 주세요.", f"{path}\n{e}")
            except Exception as e:
                return tell(self, "문서를 열 수 없습니다", "파일이 손상되었거나 지원하지 않는 형식입니다.", f"{os.path.basename(path)}\n{e}")

    def open_file(self, path):
        path = os.path.abspath(path)
        for i, v in enumerate(self.views):
            if v.s.path and os.path.normcase(v.s.path) == os.path.normcase(path):
                self.tabs.setCurrentIndex(i)
                return v
        QApplication.setOverrideCursor(Qt.WaitCursor)
        QTimer.singleShot(0, QApplication.restoreOverrideCursor)
        s = self.load(path)
        if s:
            self._remember(path)
            return self._add(s)

    def _remember(self, path):
        settings.set("dir", os.path.dirname(path))
        if path.lower().endswith(".pdf"):
            r = [f for f in settings.get("recent", []) if os.path.normcase(f) != os.path.normcase(path)]
            settings.set("recent", [path, *r][:12])

    def _recent(self):
        m = self.recent_menu
        m.clear()
        for f in settings.get("recent", []):
            m.addAction(os.path.basename(f), lambda f=f: self.open_file(f)).setToolTip(f)
        m.addSeparator()
        m.addAction("목록 지우기", lambda: settings.set("recent", []))

    def save(self):
        if not self.view:
            return False
        self.view.finish_box()
        s = self.s
        if not s.path:
            return self.save_as()
        return self._write(s.path)

    def save_as(self):
        self.view.finish_box()
        s = self.s
        start = s.path or os.path.join(settings.get("dir", ""), s.name)
        f, _ = QFileDialog.getSaveFileName(self, "다른 이름으로 저장", start, D.PDF)
        if not f:
            return False
        return self._write(f if f.lower().endswith(".pdf") else f + ".pdf")

    def _write(self, path):
        if self.view.marks and not ask(self, "아직 제거하지 않은 정보가 있습니다", "민감한 정보를 표시만 하고 '표시한 곳 제거'를 누르지 않았습니다. 이대로 저장하면 내용이 그대로 남습니다.", "그대로 저장"):
            return False
        try:
            QApplication.setOverrideCursor(Qt.WaitCursor)
            self.s.save(path)
        except OSError:
            QApplication.restoreOverrideCursor()
            tell(self, "저장하지 못했습니다", "다른 프로그램에서 열려 있거나 쓰기 권한이 없는 위치입니다. 다른 이름으로 저장해 보세요.")
            return False
        except Exception as e:
            QApplication.restoreOverrideCursor()
            tell(self, "저장하지 못했습니다", "저장할 위치와 남은 용량을 확인해 주세요.", str(e))
            return False
        QApplication.restoreOverrideCursor()
        self._remember(path)
        self._refresh()
        self.side.refresh()
        self.say(f"저장했습니다: {path}")
        return True

    def close_tab(self, i=None):
        i = self.tabs.currentIndex() if i is None else i
        if not 0 <= i < len(self.views):
            return True
        v = self.views[i]
        self.tabs.setCurrentIndex(i)
        v.finish_box()
        if v.s.dirty:
            c = choose(self, "변경 내용을 저장할까요?", "저장하지 않으면 마지막으로 저장한 뒤에 바꾼 내용이 사라집니다.",
                       [("취소", "cancel", ""), ("저장 안 함", "no", "danger"), ("저장", "yes", "primary")], detail=v.s.name)
            if c == "yes":
                if not self.save():
                    return False
            elif c != "no":
                return False
        self.views.pop(i)
        v._timer.stop()
        self.side.set_view(None)
        self.panes.forget(v)
        self.tabs.removeTab(i)
        v.s.close()
        v.deleteLater()
        if not self.views:
            self.panes.set_count(1)
        self._tab(self.tabs.currentIndex())
        return True

    def closeEvent(self, e):
        while self.views:
            if not self.close_tab(self.tabs.currentIndex()):
                return e.ignore()
        g = self.normalGeometry()
        settings.set("window", [g.width(), g.height(), self.isMaximized()])
        e.accept()

    def resizeEvent(self, e):
        """창이 좁으면 도구 이름을 숨겨 단추가 잘리지 않게 한다."""
        super().resizeEvent(e)
        if not hasattr(self, "full_bar"):
            self.full_bar = sum(b.sizeHint().width() + 3 for b in self.tb.values()) + 80
        small = self.width() < self.full_bar
        if small != getattr(self, "small_bar", False):
            self.small_bar = small
            for b in self.tb.values():
                b.setToolButtonStyle(Qt.ToolButtonIconOnly if small else Qt.ToolButtonTextUnderIcon)
                b.setMinimumWidth(42 if small else 62)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        fs = [u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile().lower().endswith((".pdf", *IMAGE_EXT))]
        e.acceptProposedAction()
        if self.view and fs and all(f.lower().endswith(IMAGE_EXT) for f in fs):
            for f in fs:
                self._insert_image_file(f)
        else:
            for f in fs:
                QTimer.singleShot(0, lambda f=f: self.open_file(f))

    def open_folder(self):
        self.show_in_folder(self.s.path)

    @staticmethod
    def show_in_folder(path):
        import subprocess
        if sys.platform == "win32":
            subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')

    def print_(self):
        if not self.allow("print"):
            return
        from PySide6.QtGui import QPageLayout, QPageSize
        from PySide6.QtPrintSupport import QPrintDialog, QPrinter
        self.view.finish_box()
        doc = self.s.doc
        pr = QPrinter(QPrinter.HighResolution)
        pr.setDocName(self.s.name)
        pr.setFromTo(1, doc.page_count)
        r = doc[0].rect
        pr.setPageSize(QPageSize(QSize(round(min(r.width, r.height)), round(max(r.width, r.height)))))
        pr.setPageOrientation(QPageLayout.Landscape if r.width > r.height else QPageLayout.Portrait)
        d = QPrintDialog(pr, self)
        d.setOption(QPrintDialog.PrintPageRange)
        d.setMinMax(1, doc.page_count)
        ok = d.exec() == QPrintDialog.Accepted
        d.deleteLater()
        if not ok:
            return
        a, b = (pr.fromPage() or 1, pr.toPage() or doc.page_count) if pr.printRange() == QPrinter.PageRange else (1, doc.page_count)
        order = list(range(a - 1, min(b, doc.page_count)))
        if pr.pageOrder() == QPrinter.LastPageFirst:
            order.reverse()
        p = QPainter()
        if not p.begin(pr):
            return tell(self, "인쇄하지 못했습니다", "프린터 상태를 확인해 주세요.")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for i, n in enumerate(order):
                if i:
                    pr.newPage()
                pg = doc[n]
                vp = p.viewport()
                z = min(vp.width() / pg.rect.width, vp.height() / pg.rect.height)
                k = min(z, 300 / 72)
                px = pg.get_pixmap(matrix=pymupdf.Matrix(k, k))
                im = QImage(px.samples_mv, px.width, px.height, px.stride, QImage.Format_RGB888)
                w, h = pg.rect.width * z, pg.rect.height * z
                p.drawImage(_center(vp, w, h), im)
                self.say(f"인쇄 중 {i + 1}/{len(order)}")
                QApplication.processEvents()
        finally:
            p.end()
            QApplication.restoreOverrideCursor()
        self.say("인쇄를 보냈습니다.")

    # ── 편집 ──
    def undo(self):
        v = self.view
        if not v:
            return
        if v.box:
            if v.box.doc.isUndoAvailable():
                return v.box.doc.undo()
            v.finish_box()
            return
        if v.tool == "redact" and v.marks:
            return v.undo_mark()
        if self.s.can_undo:
            name = self.s.states[self.s.index].label
            self._goto(self.s.index - 1, f"실행 취소: {name}")

    def redo(self):
        v = self.view
        if not v:
            return
        if v.box:
            return v.box.doc.redo()
        if self.s.can_redo:
            self._goto(self.s.index + 1, f"다시 실행: {self.s.states[self.s.index + 1].label}")

    def _goto(self, i, msg):
        self.view.cancel_box()
        self.s.goto(i)
        self._changed(msg)

    def restore(self, i):
        self.view.finish_box()
        if i != self.s.index:
            self._goto(i, f"'{self.s.states[i].label}' 시점으로 돌아갔습니다.")

    def copy(self):
        w = QApplication.focusWidget()
        if isinstance(w, QLineEdit) or hasattr(w, "copy") and not isinstance(w, DocView):
            w.copy()
        elif self.view:
            self.view.copy()

    def select_all(self):
        v, w = self.view, QApplication.focusWidget()
        if hasattr(w, "selectAll") and not isinstance(w, DocView):
            w.selectAll()
        elif v and v.box:
            c = v.box.cursor()
            c.select(c.SelectionType.Document)
            v.box.text.setTextCursor(c)
        elif v:
            v.select_all_text()

    def delete_sel(self):
        self._action("delete")

    def find(self):
        if self.view:
            if self.view.text_sel and len(self.view.text_sel["text"]) < 60:
                self.side.query.setText(self.view.text_sel["text"].replace("\n", " "))
            self.show_side("search")

    def show_side(self, k):
        self._side(True)
        self.side.show_tab(k)

    def _side(self, on):
        self.side_on = on
        settings.set("side", on)
        self._refresh()

    def toggle_side(self):
        if self.view:
            self._side(not self.side_on)
        else:
            self._refresh()

    def fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def set_theme(self, k):
        settings.set("theme", k)
        theme.apply(QApplication.instance(), k)
        theme.refresh_icons(self)
        for v in self.views:
            v.setBackgroundBrush(theme.QColor(theme.C["canvas"]))
        self.side.refresh()
        self.welcome.refresh()

    def bookmark(self):
        self.show_side("outline")
        self.side.add_bookmark()

    # ── 페이지 ──
    def _pages(self):
        """작업할 페이지: 썸네일에서 고른 페이지, 없으면 현재 페이지."""
        p = self.side.pages.pages() if self.side.isVisible() and self.side.tab == "pages" else []
        return p or [self.view.current]

    def _scope(self, k):
        n = self.s.doc.page_count
        return {"one": [self.view.crop["page"] if self.view.crop else self.view.current], "sel": self._pages(), "all": list(range(n)), "odd": list(range(0, n, 2)), "even": list(range(1, n, 2))}[k]

    def _scope_box(self, default="all"):
        sel = self.side.pages.pages()
        return D.PageScope(self.s.doc.page_count, self.view.current, sel, "sel" if len(sel) > 1 else default)

    def recover(self):
        """하던 작업이 실패하면 고치기 전 문서로 되돌린다(guarded가 부른다)."""
        if self.view:
            self.view.recover()

    @guarded
    def _page_op(self, name, fn, structure=True, select=None):
        if not self.allow("assemble"):
            return
        self.view.finish_box()
        try:
            if fn() is False:
                return
        except ValueError as e:
            self.s.revert()
            self.view.reload(True)
            return tell(self, "실행할 수 없습니다", "입력한 내용을 확인한 뒤 다시 시도해 주세요.", str(e))
        self.s.commit(name)
        self._changed(name, structure)
        if select is not None:
            self.side.pages.select(select)
            if select:
                self.view.go_to(select[0])

    def _select_pages(self, k):
        self.show_side("pages")
        self.side.pages.select(self._scope(k))

    def page_menu(self, pos):
        self.pmenu.exec(pos)

    def move_pages(self, sel, at):
        first = sum(1 for p in range(at) if p not in sel)
        self._page_op(f"{len(sel)}개 페이지 이동", lambda: pages.move(self.s.doc, sel, at), select=list(range(first, first + len(sel))))

    def rotate(self, deg):
        p = self._pages()
        self._page_op(f"{len(p)}개 페이지 회전", lambda: pages.rotate(self.s.doc, p, deg), select=p)

    def del_pages(self):
        p = self._pages()
        self._page_op(f"{len(p)}개 페이지 삭제", lambda: pages.delete(self.s.doc, p), select=[])

    def dup_pages(self):
        p = self._pages()
        self._page_op(f"{len(p)}개 페이지 복제", lambda: pages.duplicate(self.s.doc, p), select=[p[0] + 1])

    def insert_blank(self):
        r = self.s.doc[self.view.current].rect
        d = D.Blank(self, r.width, r.height)
        if d.exec():
            w = d.where.currentData()
            at = self.s.doc.page_count if w == 9 else self.view.current + w
            n = int(d.n.value())
            self._page_op("빈 페이지 삽입", lambda: pages.insert_blank(self.s.doc, at, *d.kind.currentData(), n), select=list(range(at, at + n)))

    def insert_pdf(self):
        f, _ = QFileDialog.getOpenFileName(self, "페이지를 가져올 PDF", settings.get("dir", ""), D.PDF)
        if f:
            self.insert_files([f], self.view.current + 1, choose=True)

    def insert_files(self, files, at, choose=False):
        if not self.allow("assemble"):
            return
        n = 0
        for f in files:
            if not f.lower().endswith((".pdf", *IMAGE_EXT)):
                continue
            src = self.load(f)
            if not src:
                continue
            try:
                if not src.allowed("copy"):
                    tell(self, "페이지를 가져올 수 없습니다", "복사가 제한된 문서입니다. 먼저 열어서 권한 암호로 제한을 풀어 주세요.", src.name)
                    continue
                sel = None
                if choose:
                    d = D.PickPage(self, "다른 PDF 페이지 삽입", src.name, src.doc.page_count)
                    if not d.exec():
                        continue
                    sel = d.pages
                n += pages.insert_from(self.s.doc, src.doc, at + n, sel)
            finally:
                src.close()
        if n:
            self.s.commit(f"{n}개 페이지 삽입")
            self._changed(f"{n}개 페이지를 삽입했습니다.", True)
            self.side.pages.select(list(range(at, at + n)))
            self.view.go_to(at)

    def replace_page(self):
        cur = self._pages()[0]
        f, _ = QFileDialog.getOpenFileName(self, f"{cur + 1}페이지와 바꿀 PDF", settings.get("dir", ""), D.PDF)
        src = self.load(f) if f else None
        if not src:
            return
        try:
            if not src.allowed("copy"):
                return tell(self, "페이지를 가져올 수 없습니다", "복사가 제한된 문서입니다. 먼저 열어서 권한 암호로 제한을 풀어 주세요.", src.name)
            d = D.PickPage(self, f"{cur + 1}페이지 교체", src.name, src.doc.page_count, True)
            if d.exec():
                self._page_op(f"{cur + 1}페이지 교체", lambda: pages.replace(self.s.doc, cur, src.doc, d.pages[0]), select=[cur])
        finally:
            src.close()

    def resize_pages(self):
        r = self.s.doc[self.view.current].rect
        d = D.Resize(self, self._scope_box(), r.width, r.height)
        if d.exec():
            self._page_op(f"{len(d.pages)}개 페이지 크기 변경", lambda: pages.resize(self.s.doc, d.pages, *d.size, d.fit.isChecked()))

    def apply_crop(self):
        r, sel = self.view.crop_rect(), self._scope(self.opts.c_scope.currentData())
        self._page_op(f"{len(sel)}개 페이지 자르기", lambda: pages.crop(self.s.doc, sel, r))
        self.set_tool("select")

    def extract_pages(self):
        if not self.allow("copy"):
            return
        self.view.finish_box()
        p = self._pages()
        stem = os.path.splitext(self.s.name)[0]
        f, _ = QFileDialog.getSaveFileName(self, f"{len(p)}개 페이지로 새 PDF 만들기", os.path.join(settings.get("dir", ""), f"{stem}_추출.pdf"), D.PDF)
        if f:
            try:
                pages.extract(self.s.doc, p, f)
            except Exception as e:
                return tell(self, "추출하지 못했습니다", "저장할 위치와 남은 용량을 확인해 주세요.", str(e))
            self._made([f], f"{len(p)}개 페이지를 새 PDF로 저장했습니다.")

    # ── 만들기·변환 ──
    def _env(self):
        return {"PE_PW": self.s.password}

    def _made(self, files, text):
        """만든 파일을 바로 열거나 폴더를 볼 수 있게 묻는다."""
        self.say(text)
        one = len(files) == 1
        c = choose(self, text, "", [("닫기", 0, ""), ("폴더 보기", "dir", "" if one else "primary"), *([("열기", "open", "primary")] if one else [])], "info",
                   "\n".join(os.path.basename(f) for f in files[:6]) + (f"\n외 {len(files) - 6}개" if len(files) > 6 else ""))
        if c == "open":
            if files[0].lower().endswith(".pdf"):
                self.open_file(files[0])
            else:
                QDesktopServices.openUrl(_url(files[0]))
        elif c == "dir":
            QDesktopServices.openUrl(_url(os.path.dirname(files[0])))

    def merge(self):
        d = D.Files(self, "merge", [self.s.path] if self.s and self.s.path else [])
        if not d.exec():
            return
        import json
        files = []
        for f in d.list.files():
            pw = ""
            if f.lower().endswith(".pdf"):
                s = self.load(f)
                if not s:
                    return
                pw, ok = s.password, s.allowed("copy")
                s.close()
                if not ok:
                    return tell(self, "병합할 수 없습니다", "복사가 제한된 문서가 있습니다. 먼저 열어서 권한 암호로 제한을 풀어 주세요.", os.path.basename(f))
            files.append([f, pw])
        out, _ = QFileDialog.getSaveFileName(self, "병합한 PDF 저장", os.path.join(os.path.dirname(files[0][0]), "병합 문서.pdf"), D.PDF)
        if out:
            r = jobs.run(self, "PDF 병합", {"job": "merge", "files": [], "target": out}, PE_FILES=json.dumps(files))
            if r:
                self._made(r, f"{len(files)}개 파일을 병합했습니다.")

    def images_to_pdf(self, files=()):
        d = D.Files(self, "images", files)
        if not d.exec():
            return
        fs = d.list.files()
        out, _ = QFileDialog.getSaveFileName(self, "PDF 저장", os.path.splitext(fs[0])[0] + ".pdf", D.PDF)
        if out:
            from core.convert import images_to_pdf
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                images_to_pdf(fs, out, d.size.currentData(), d.margin.value() * 72 / 25.4)
            except Exception as e:
                QApplication.restoreOverrideCursor()
                return tell(self, "만들지 못했습니다", "이미지 파일과 저장할 위치를 확인해 주세요.", str(e))
            QApplication.restoreOverrideCursor()
            self._made([out], f"이미지 {len(fs)}개를 PDF로 만들었습니다.")

    def split_pdf(self):
        if not self.allow("copy"):
            return
        self.view.finish_box()
        d = D.Split(self, self.s.doc.page_count)
        if d.exec():
            out = QFileDialog.getExistingDirectory(self, "나눈 파일을 저장할 폴더", settings.get("dir", ""))
            if out:
                r = jobs.run(self, "PDF 분할", {"job": "split", "file": self.s.state_file, "groups": d.groups, "names": d.names, "target": out, "stem": os.path.splitext(self.s.name)[0]}, **self._env())
                if r:
                    self._made(r, f"{len(r)}개 파일로 나눴습니다.")

    def convert(self, fmt=None):
        if not self.allow("copy"):
            return
        self.view.finish_box()
        d = D.Convert(self, self._scope_box(), fmt)
        if not d.exec():
            return
        f, stem = d.fmt.currentData(), os.path.splitext(self.s.name)[0]
        if f in ("jpg", "png", "webp"):
            out = QFileDialog.getExistingDirectory(self, "이미지를 저장할 폴더", settings.get("dir", ""))
        else:
            out, _ = QFileDialog.getSaveFileName(self, "변환한 파일 저장", os.path.join(settings.get("dir", ""), f"{stem}.{f}"), f"{f.upper()} (*.{f})")
        if out:
            r = jobs.run(self, "PDF 변환", {"job": "convert", "file": self.s.state_file, "pages": d.pages, "format": f, "target": out, "stem": stem, "dpi": int(d.dpi.value()), "quality": int(d.q.value())}, **self._env())
            if r:
                self._made(r, "변환을 마쳤습니다.")

    def compress(self):
        if not self.allow("modify"):
            return
        self.view.finish_box()
        s = self.s
        base = str(s.dir / "base.tmp")
        s.write_copy(base)
        size = os.path.getsize(s.path) if s.path and not s.dirty else os.path.getsize(base)
        d = D.Compress(self, size)
        if d.exec():
            out = str(s.dir / "small.tmp")
            r = jobs.run(self, "용량 줄이기", {"job": "compress", "file": base, "target": out, "options": d.options()}, **self._env())
            if r:
                r["before"] = max(size, r["before"])
                r["kept"] = r["after"] >= r["before"]
                k = D.Compressed(self, r).exec()
                if k == 1:
                    f, _ = QFileDialog.getSaveFileName(self, "압축한 PDF 저장", os.path.join(settings.get("dir", ""), os.path.splitext(s.name)[0] + "_압축.pdf"), D.PDF)
                    if f:
                        shutil.copyfile(out, f)
                        self.say(f"저장했습니다: {f}")
                elif k == 2:
                    s.commit_file(out, "용량 줄이기")
                    self._changed("압축한 결과를 문서에 적용했습니다. 저장하면 파일에 반영됩니다.")
        for f in ("base.tmp", "small.tmp"):
            if (s.dir / f).exists():
                try:
                    os.remove(s.dir / f)
                except OSError:
                    pass

    @guarded
    def ocr(self):
        if not self.allow("modify"):
            return
        self.view.finish_box()
        d = D.Ocr(self, self._scope_box())
        if not d.exec():
            return
        from core import ocr
        todo = [p for p in d.pages if not (d.skip.isChecked() and ocr.has_text(self.s.doc[p]))]
        if not todo:
            return tell(self, "인식할 페이지가 없습니다", "선택한 페이지에 이미 글자가 있습니다. 그래도 인식하려면 '건너뛰기'를 해제하세요.")
        r = jobs.run(self, "글자 인식", {"job": "ocr", "file": self.s.state_file, "pages": todo, "mode": d.lang.currentData()}, **self._env())
        if r is None:
            return
        res = {int(k): v for k, v in r.items() if v}
        n = sum(map(len, res.values()))
        if not n:
            return tell(self, "글자를 찾지 못했습니다", "이미지가 너무 흐리거나 글자가 없는 페이지입니다.")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            if d.edit.isChecked():
                from core.ocrtext import write_editable
                write_editable(self.s, res)
            else:
                ocr.write_layer(self.s.doc, res)
        finally:
            QApplication.restoreOverrideCursor()
        self.s.commit("글자 인식(OCR)")
        self._changed(f"{len(res)}페이지에서 {n}줄을 인식했습니다.")
        low = sum(ln["conf"] < .85 for v in res.values() for ln in v)
        if low:
            self.say(f"{len(res)}페이지에서 {n}줄을 인식했습니다. {low}줄은 정확도가 낮으니 확인해 주세요.")
        if d.edit.isChecked():
            self.set_tool("edit")

    def compare(self):
        """PDF 두 개를 골라 비교한다. 열려 있는 문서는 저장하지 않은 내용까지 포함한다."""
        for v in self.views:
            v.finish_box()
        opened = {f"doc:{i}": v.s.name for i, v in enumerate(self.views)}
        d = D.ComparePick(self, opened, f"doc:{self.tabs.currentIndex()}" if self.view else None)
        if not d.exec():
            return
        got, extra = [], []
        try:
            for f in (d.a.file, d.b.file):
                if f in opened:
                    got.append(self.views[int(f[4:])].s)
                else:
                    s = self.load(f)
                    if not s:
                        return
                    extra.append(s)
                    got.append(s)
            a, b = got
            r = jobs.run(self, "문서 비교", {"job": "compare", "file": a.state_file, "other": b.state_file}, PE_PW=a.password, PE_PW2=b.password)
            if r is not None:
                CompareWindow(self, a.state_file, b.state_file, (a.name, b.name), r, (a.password, b.password)).exec()
        finally:
            for s in extra:
                s.close()

    @guarded
    def watermark(self):
        if not self.allow("modify"):
            return
        self.view.finish_box()
        pg = self.s.doc[self.view.current]
        px = pg.get_pixmap(dpi=72)
        pm = QPixmap.fromImage(QImage(px.samples_mv, px.width, px.height, px.stride, QImage.Format_RGB888))
        d = D.Watermark(self, self._scope_box(), pm, (pg.rect.width, pg.rect.height))
        if d.exec():
            QApplication.setOverrideCursor(Qt.WaitCursor)
            try:
                marks.watermark(self.s.doc, self.s.pool, d.pages, d.options())
            finally:
                QApplication.restoreOverrideCursor()
            self.s.commit("워터마크")
            self._changed(f"{len(d.pages)}개 페이지에 워터마크를 넣었습니다.")

    @guarded
    def remove_watermark(self):
        if not self.allow("modify"):
            return
        self.view.finish_box()
        n = marks.remove_watermarks(self.s.doc)
        if n:
            self.s.commit("워터마크 제거")
            self._changed("워터마크를 제거했습니다.")
        else:
            tell(self, "제거할 워터마크가 없습니다", "이 프로그램으로 넣은 워터마크만 한 번에 제거할 수 있습니다. 다른 워터마크는 편집 도구로 눌러 삭제해 보세요.")

    @guarded
    # ── 넣기 ──
    def _pick_image(self, title):
        f, _ = QFileDialog.getOpenFileName(self, title, settings.get("dir", ""), D.IMAGES)
        return self._read_image(f) if f else None

    def _read_image(self, f):
        """PDF에 넣을 수 있는 형식으로 읽는다(JPG·PNG는 원본 그대로)."""
        try:
            with open(f, "rb") as h:
                data = h.read()
            if data[:3] == b"\xff\xd8\xff" or data[:4] == b"\x89PNG":
                pymupdf.Pixmap(data)
                return data
            import io

            from PIL import Image, ImageOps
            b = io.BytesIO()
            ImageOps.exif_transpose(Image.open(f)).convert("RGBA").save(b, "PNG")
            return b.getvalue()
        except Exception:
            tell(self, "이미지를 열 수 없습니다", "파일이 손상되었거나 지원하지 않는 형식입니다.", os.path.basename(f))

    def _insert_image_file(self, f):
        data = self._read_image(f)
        if data and self.allow("modify"):
            self.set_tool("edit")
            self.view.add_image(data)

    def insert_image(self):
        if self.allow("modify"):
            f, _ = QFileDialog.getOpenFileName(self, "넣을 이미지", settings.get("dir", ""), D.IMAGES)
            if f:
                settings.set("dir", os.path.dirname(f))
                self._insert_image_file(f)

    def _save_image(self, ref):
        if not self.allow("copy"):
            return
        d = self.s.doc.extract_image(ref.xref)
        f, _ = QFileDialog.getSaveFileName(self, "이미지 저장", os.path.join(settings.get("dir", ""), f"이미지.{d['ext']}"), f"{d['ext'].upper()} (*.{d['ext']})")
        if f:
            with open(f, "wb") as h:
                h.write(d["image"])
            self.say(f"저장했습니다: {f}")

    def sign(self):
        if not self.allow("annotate"):
            return
        d = D.Signature(self)
        if d.exec():
            self.set_tool("stamp")
            self.view.stamp = (d.data, d.w, d.label)

    def security(self):
        if not self.s.full_access and not (ask(self, "권한 암호가 필요합니다", "암호와 권한을 바꾸려면 먼저 권한 암호를 입력해야 합니다.", "권한 암호 입력") and self.unlock()):
            return
        self.view.finish_box()
        d = D.Security(self, self.s)
        r = d.exec()
        if r == 2:
            self.remove_security()
        elif r:
            self.s.set_security(*d.result_)
            self._changed("보안 설정을 적용했습니다. 저장하면 파일에 반영됩니다.")

    def remove_security(self):
        if not self.s.full_access and not (ask(self, "권한 암호가 필요합니다", "제한을 풀려면 권한 암호를 입력해야 합니다.", "권한 암호 입력") and self.unlock()):
            return
        self.view.finish_box()
        self.s.set_security()
        self._changed("암호와 제한을 모두 풀었습니다. 저장하면 암호 없는 PDF가 됩니다.")

    def find_sensitive(self):
        if not self.allow("modify"):
            return
        self.set_tool("redact")
        d = D.FindSensitive(self, self.s.doc, self._scope_box())
        if d.exec():
            v = self.view
            for h in d.chosen:
                v.marks.setdefault(h.page, []).extend(h.rects)
            v.words = getattr(v, "words", set()) | {h.text for h in d.chosen}
            v.show_marks()
            self._inspect()
            v.show_rect(d.chosen[0].page, d.chosen[0].rects[0])

    @guarded
    def apply_redact(self):
        v = self.view
        n = sum(map(len, v.marks.values()))
        if not ask(self, f"표시한 {n}곳을 제거할까요?", "글자, 이미지, 선이 파일에서 실제로 사라집니다. 저장하면 되살릴 수 없습니다.\n저장하기 전까지는 실행 취소할 수 있습니다.", "제거", danger=True):
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            left = redact.apply(self.s.doc, v.marks, (0, 0, 0) if self.opts.r_box.isChecked() else None, getattr(v, "words", ()), self.opts.r_meta.isChecked())
        finally:
            QApplication.restoreOverrideCursor()
        v.marks, v.words = {}, set()
        self.s.commit(f"민감한 정보 {n}곳 제거")
        self._changed()
        if left:
            tell(self, "일부 글자가 남아 있습니다", "표시한 영역에 걸친 글자가 남았습니다. 조금 더 넓게 표시해 다시 적용해 주세요.")
        else:
            self.say(f"{n}곳을 제거하고, 남은 글자가 없는지 확인했습니다. 저장하면 확정됩니다.")

    # ── 표 추출 ──
    def extract_table(self, n, area):
        """고른 영역의 표를 뽑아 확인 창을 띄운다."""
        from .tableview import TableView
        pg = self.s.doc[n]
        with tm.unrotated(pg):
            rows = tables.extract(pg, area)
        if not rows:
            return tell(self, "글자를 찾지 못했습니다", "고른 부분에 글자가 없습니다. 스캔한 문서라면 도구 > 글자 인식(OCR)을 먼저 실행해 주세요.")
        d = TableView(self, rows, os.path.splitext(self.s.name)[0], n + 1)
        if d.exec():
            self.say(f"표를 저장했습니다: {d.saved}")

    def _tables_of(self, pages_):
        """여러 표를 한 엑셀 파일에 표마다 시트 하나로 저장한다."""
        from .tableview import ask_file, write
        v, out, p = self.view, [], QProgressDialog("표를 찾는 중…", "취소", 0, len(pages_), self)
        p.setWindowTitle(APP_NAME)
        p.setWindowModality(Qt.WindowModal)
        p.setMinimumDuration(500)
        for i, n in enumerate(pages_):
            p.setValue(i)
            if p.wasCanceled():
                return
            pg = v.s.doc[n]
            with tm.unrotated(pg):
                got = [tables.extract(pg, r) for r in (v.tables_on(n) if n == v.current else tables.find(pg))]
            got = [r for r in got if r]
            out += [(f"{n + 1}쪽" + (f" 표 {k}" if len(got) > 1 else ""), r) for k, r in enumerate(got, 1)]
        p.setValue(len(pages_))
        if not out:
            return tell(self, "표를 찾지 못했습니다", "선으로 그린 표가 없습니다. 표 부분을 직접 끌어서 지정하면 선이 없는 표도 추출할 수 있습니다.")
        f = ask_file(self, f"{os.path.splitext(v.s.name)[0]} 표", "xlsx")
        if f and write(self, f, lambda: tables.save_xlsx(out, f)):
            self.say(f"표 {len(out)}개를 저장했습니다: {f}")

    # ── 시작할 때 ──
    def greet(self):
        """갑자기 꺼져서 저장하지 못한 문서가 있으면 되살릴지 묻고, 새 버전이 있는지 확인한다."""
        self.offer_recovery()
        self.check_update()

    def offer_recovery(self):
        left = unfinished()
        if not left:
            return
        names = "\n".join(f"{x['name']}  ·  {time.strftime('%m월 %d일 %H:%M', time.localtime(x['time']))}까지 작업" for x in left)
        c = choose(self, "저장하지 못한 문서를 복구할까요?", "지난번에 프로그램이 갑자기 꺼져 저장하지 못한 작업이 남아 있습니다. 복구해도 원본 파일은 저장하기 전까지 바뀌지 않습니다.",
                   [("나중에", "later", ""), ("버리기", "drop", "danger"), ("복구", "yes", "primary")], detail=names)
        if c == "drop":
            for x in left:
                discard(x["dir"])
        elif c == "yes":
            n = sum(self._recover(x) for x in left)
            if n:
                self.say(f"문서 {n}개를 복구했습니다. 확인한 뒤 저장해 주세요.")

    def _recover(self, x):
        pw = ""
        while True:
            try:
                self._add(Session.recover(x["dir"], pw))
                return True
            except PasswordNeeded:
                pw = D.Password.get(self, "암호가 필요한 문서입니다", f"복구하려면 암호를 입력해 주세요.\n파일: {x['name']}", bool(pw))
                if pw is None:
                    return False
            except Exception as e:
                tell(self, "복구하지 못했습니다", "작업 파일이 손상되었습니다.", f"{x['name']}\n{e}")
                discard(x["dir"])
                return False

    def check_update(self):
        """깃허브 릴리즈를 확인한다. 새 정식 버전이 있으면 켤 때마다 업데이트할지 묻는다."""
        from .updater import Checker, offer
        self._checker = Checker(self)
        self._checker.found.connect(lambda r: offer(self, r) if isinstance(r, dict) else None)
        self._checker.start()

    # ── 도움말 ──
    def _context(self, pos, n):
        v = self.view
        m = QMenu(self)
        if v.text_sel:
            m.addAction("복사", self.copy)
            for k, t in MARKUP.items():
                m.addAction(theme.icon(k, size=18), t, lambda k=k: v.markup(k))
            m.addAction("찾기", self.find)
            m.addAction("제거할 곳으로 표시", lambda: (v.add_marks(v.text_sel["page"], v.text_sel["rects"]), self.set_tool("redact")))
            m.addSeparator()
        if v.obj or v.sel:
            m.addAction("삭제", lambda: self._action("delete"))
            m.addSeparator()
        if n is not None:
            for k in ("rotr", "rotl", "dup", "delp", "size"):
                m.addAction(self.acts[k])
            m.addSeparator()
        for k in ("undo", "redo"):
            m.addAction(self.acts[k])
        m.exec(pos)

    def file_assoc(self):
        if not assoc.available():
            return tell(self, "설치된 프로그램에서만 쓸 수 있습니다", f"빌드한 {APP_NAME}.exe에서 실행해 주세요.")
        d = Sheet(self, "PDF 연결 프로그램", f"윈도우에서 PDF를 이 프로그램으로 열 수 있게 등록합니다. 탐색기의 마우스 오른쪽 단추 메뉴에 '{APP_NAME}로 열기'도 생깁니다.", ok="기본 앱 설정 열기", cancel="닫기", width=470)
        on = assoc.registered()
        st = label("등록되어 있습니다. PDF를 마우스 오른쪽 단추로 눌러 바로 열 수 있습니다." if on else "아직 등록되어 있지 않습니다.", wrap=True)
        d.body.addWidget(st)
        d.body.addWidget(label("두 번 눌러 바로 열리게 하려면 아래 단추로 설정을 연 뒤 .pdf의 기본 앱으로 고침 PDF를 고르세요. 이 단계는 윈도우 정책상 직접 선택해야 합니다.", "sub", True))
        b = QPushButton("등록 해제" if on else "연결 프로그램에 등록")
        b.setAutoDefault(False)

        def flip():
            if assoc.registered():
                assoc.unregister()
                settings.set("assoc", False)
                b.setText("연결 프로그램에 등록")
                st.setText("등록을 해제했습니다.")
            else:
                assoc.register()
                settings.set("assoc", True)
                b.setText("등록 해제")
                st.setText("등록했습니다. PDF의 마우스 오른쪽 단추 메뉴와 '연결 프로그램' 목록에 나타납니다.")
        b.clicked.connect(flip)
        d.foot.insertWidget(0, b)
        if d.exec():
            os.startfile("ms-settings:defaultapps?registeredAppUser=GochimPDF")

    def keys(self):
        d = Sheet(self, "단축키", cancel=None, ok="닫기")
        for a, b in (("Alt 누르고 있기", "단추마다 단축키 보기"), ("V / E / T", "선택 / 편집 / 글상자"), ("H / R", "형광펜 / 도형"), ("I / G", "이미지 / 서명"), ("D / B", "민감 정보 제거 / 표 추출"), ("Ctrl+Z / Ctrl+Y", "실행 취소 / 다시 실행"), ("Ctrl+F / F3", "찾기 및 바꾸기 / 다음 찾기"), ("Ctrl+B · I · U", "굵게 · 기울임 · 밑줄 (글자 편집 중)"),
                     ("Ctrl+Alt+1 / 2 / 3", "한 문서만 / 2분할 / 3분할하여 보기"), ("Ctrl+휠 / Ctrl+0", "확대·축소 / 페이지에 맞춤"), ("스페이스+끌기", "화면 이동"), ("Shift+손잡이 끌기", "비율 해제, 15° 단위 회전"), ("Ctrl+클릭", "글상자 여러 개 선택"), ("Esc", "편집 마치기 / 선택 도구로")):
            d.field(a, label(b, "sub"), 150)
        d.exec()

    def about(self):
        from .about import About
        About(self).exec()


def _center(vp, w, h):
    return QRect(round((vp.width() - w) / 2), round((vp.height() - h) / 2), round(w), round(h))


def _url(p):
    return QUrl.fromLocalFile(p)

