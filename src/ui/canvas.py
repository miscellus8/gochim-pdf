"""문서 화면: 페이지 표시, 도구별 마우스 동작, 직접 편집."""
import functools
import math
import sys
from collections import OrderedDict

import pymupdf
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QGuiApplication, QImage, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PySide6.QtWidgets import QGraphicsItem, QGraphicsPathItem, QGraphicsRectItem, QGraphicsScene, QGraphicsView, QMenu

from core import content, search, tables
from core import textmodel as tm

from . import annots, theme
from .annots import MARKUP, SHAPES
from .fontask import gather, settle
from .overlay import ACCENT, BoxItem, Frame, Mark

GAP = 16
CACHE_BYTES = 80_000_000                # 그려 둔 쪽 그림
FULL_PIXELS = 9_000_000


def rectf(r):
    return QRectF(r[0], r[1], r[2] - r[0], r[3] - r[1])


def guarded(fn):
    """문서를 고치다가 예상하지 못한 오류가 나면 기록을 남기고, 고치기 전으로 되돌린다."""
    @functools.wraps(fn)
    def run(self, *a, **k):
        try:
            return fn(self, *a, **k)
        except Exception:
            sys.excepthook(*sys.exc_info())
            self.recover()
    return run


class PageItem(QGraphicsItem):
    def __init__(self, view, no, w, h):
        super().__init__()
        self.view, self.no, self.w, self.h = view, no, w, h
        self.pm = self.clip = None
        self.scale_ = 0
        self.rev = -1
        self.setFlag(QGraphicsItem.ItemUsesExtendedStyleOption)
        self.local = QGraphicsRectItem(self)       # 회전하지 않은 페이지 좌표계
        self.local.setPen(Qt.NoPen)
        self.local.setFlag(QGraphicsItem.ItemHasNoContents)

    def boundingRect(self):
        return QRectF(0, 0, self.w, self.h)

    def paint(self, p, opt, widget=None):
        p.fillRect(self.boundingRect(), Qt.white)
        if self.pm:
            p.setRenderHint(QPainter.SmoothPixmapTransform, abs(self.scale_ - self.view.device_scale()) > 1e-3)
            p.drawPixmap(self.clip, self.pm, QRectF(self.pm.rect()))
        pen = QPen(QColor(theme.C["line"]), 1)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRect(self.boundingRect())
        self.view.need(self)


class DocView(QGraphicsView):
    page_changed = Signal(int)
    zoom_changed = Signal(float)
    selection_changed = Signal()            # 선택 대상(글상자·이미지·주석)이 바뀜
    committed = Signal(str)                 # 문서가 바뀌어 이력에 기록됨
    status = Signal(str)
    tool_done = Signal()
    context = Signal(object, object)
    blocked = Signal(str)
    focused = Signal()                      # 분할 화면에서 이 문서를 눌렀을 때
    scrolled = Signal(int, int)
    table = Signal(int, object)             # 표로 추출할 영역을 고름(페이지, Rect)

    def __init__(self, session, style):
        super().__init__()
        self.s = session
        self.style_ = style                 # 도구별 기본 색·굵기
        self.setScene(QGraphicsScene(self))
        # 조절 틀은 확대 비율에 따라 크기가 달라져, 위치 색인을 쓰면 지운 항목이 색인에 남아 프로그램이 꺼질 수 있다
        self.scene().setItemIndexMethod(QGraphicsScene.NoIndex)
        self.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setViewportUpdateMode(QGraphicsView.SmartViewportUpdate)
        self.setBackgroundBrush(QColor(theme.C["canvas"]))
        self.setMouseTracking(True)
        self.setAcceptDrops(False)
        self.setFocusPolicy(Qt.StrongFocus)
        self.zoom = 1.0
        self.fit = "width"
        self.tool = "select"
        self.items_ = []
        self.box = None                     # 편집 중인 글상자
        self.sel = []                       # 여러 개 선택한 글상자 [(페이지, box, Mark)]
        self.obj = None                     # 선택한 이미지/주석 {"kind","page","ref","frame"}
        self.text_sel = None                # 선택한 본문 {"page","rects","text"}
        self.marks = {}                     # 민감한 정보 표시 {페이지: [Rect]}
        self.stamp = None
        self.crop = None
        self._mark_items, self._hit_items, self._grid_items = [], [], []
        self._grids = {}                    # 쪽에서 찾은 표 {페이지: (바뀐 번호, [Rect])}
        self._cache = OrderedDict()
        self._queue = set()
        self._timer = QTimer(self, singleShot=True, interval=0)
        self._timer.timeout.connect(self._render_next)
        self._resizing = QTimer(self, singleShot=True, interval=130)   # 창·패널 크기를 바꾸는 동안 켜져 있다
        self._resizing.timeout.connect(self._render_next)
        self._ahead = QTimer(self, singleShot=True, interval=250)
        self._ahead.timeout.connect(self._render_ahead)
        self._rest = QTimer(self, singleShot=True, interval=4000)      # 한동안 쉬면 PDF 엔진이 풀어 둔 이미지를 메모리에서 비운다
        self._rest.timeout.connect(lambda: pymupdf.TOOLS.store_shrink(100))
        self._keep = QTimer(self, interval=3000)                       # 고치는 중인 글도 갑자기 꺼졌을 때 되살릴 수 있게 적어 둔다
        self._keep.timeout.connect(self._keep_draft)
        self._spot = QTimer(self, singleShot=True, interval=140)
        self._spot.timeout.connect(self._spot_tables)
        self._chars, self._outlines, self._links = {}, {}, {}
        self._hover = None
        self._press = None
        self._rubber = None
        self._current = 0
        self._pan = None
        self.verticalScrollBar().valueChanged.connect(self._scrolled)
        self._last_y = 0
        self.rebuild()

    # ── 페이지 배치 ──
    def rebuild(self):
        """페이지 수·크기가 바뀐 뒤 화면을 다시 구성한다."""
        self._current = max(0, min(self._current, self.s.doc.page_count - 1))   # 마지막 쪽을 지운 경우
        self._drop_overlays()
        self.scene().clear()
        self.items_, self._mark_items, self._hit_items, self._grid_items, self._hover = [], [], [], [], None
        self._cache.clear()
        self._queue.clear()
        self._forget()
        y, wide = 0, 0
        for p in self.s.doc:
            r = p.rect
            it = PageItem(self, p.number, r.width, r.height)
            it.local.setTransform(QTransform(*p.rotation_matrix))
            it.setPos(-r.width / 2, y)
            self.scene().addItem(it)
            self.items_.append(it)
            y += r.height + GAP
            wide = max(wide, r.width)
        self.scene().setSceneRect(-wide / 2 - 14, -14, wide + 28, max(y - GAP, 1) + 28)
        self.show_marks()

    def _forget(self):
        self._chars.clear()
        self._outlines.clear()
        self._links.clear()

    def reload(self, structure=False, keep=True):
        """문서가 바뀐 뒤 다시 그린다. structure면 페이지 배치도 새로 만든다."""
        doc = self.s.doc
        same = len(self.items_) == doc.page_count and not structure and all(
            abs(i.w - doc[i.no].rect.width) < .1 and abs(i.h - doc[i.no].rect.height) < .1 for i in self.items_)
        if same:
            self._drop_overlays()
            self._forget()
            for i in self.items_:
                i.local.setTransform(QTransform(*doc[i.no].rotation_matrix))
                i.update()
            self.show_marks()
        else:
            cur = self._current
            self.rebuild()
            self.apply_fit()
            if keep:
                self.go_to(min(cur, len(self.items_) - 1))
        self.selection_changed.emit()

    def _drop_press(self):
        """끌던 것을 그만둔다. 끄는 도중 도구나 문서가 바뀌면 예전 정보로 이어서 그리지 않는다."""
        self._press = None
        self._drop_rubber()

    def _drop_overlays(self):
        self._drop_press()
        self.cancel_box()
        self.clear_object()
        self.clear_multi()
        self.clear_text()
        self.end_crop()
        self._clear_hover()

    # ── 확대·이동 ──
    def device_scale(self):
        return self.zoom * 96 / 72 * self.devicePixelRatioF()

    def set_zoom(self, z, fit=None, anchor=None):
        z = max(.1, min(8.0, z))
        self.fit = fit
        self.zoom = z
        s = z * 96 / 72
        self.setTransformationAnchor(anchor or QGraphicsView.AnchorViewCenter)
        self._zooming = True                # 확대로 생긴 스크롤은 다른 칸에 전하지 않는다
        self.setTransform(QTransform.fromScale(s, s))
        self._zooming = False
        self.zoom_changed.emit(z)

    def apply_fit(self):
        if not self.fit or not self.items_:
            return
        it = self.items_[max(0, self._current)]
        vp = self.viewport().size()
        wide = max(i.w for i in self.items_) if self.fit == "width" else it.w
        z = (vp.width() - 40) / wide * 72 / 96
        if self.fit == "page":
            z = min(z, (vp.height() - 28) / it.h * 72 / 96)
        self.set_zoom(max(.1, min(z, 2.0 if self.fit == "width" else 8)), self.fit)

    def set_fit(self, mode):
        self.fit = mode
        cur = self._current
        self.apply_fit()
        self.go_to(cur)

    def resizeEvent(self, e):
        top = self.mapToScene(0, 0).y() if self.items_ else 0
        super().resizeEvent(e)
        if self.fit and self.box is None and self.items_:
            if self._settled:
                self._resizing.start()
            self.apply_fit()
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() + self.mapFromScene(QPointF(0, top)).y())   # 보던 위치를 지킨다

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.focused.emit()

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            self.set_zoom(self.zoom * (1.12 ** (e.angleDelta().y() / 120)), anchor=QGraphicsView.AnchorUnderMouse)
            e.accept()
        else:
            super().wheelEvent(e)

    def go_to(self, n, y=0):
        if not 0 <= n < len(self.items_):
            return
        it = self.items_[n]
        top = self.mapFromScene(it.mapToScene(QPointF(0, y))).y() + self.verticalScrollBar().value()
        self.verticalScrollBar().setValue(int(top - 12))
        self._current = n
        self.page_changed.emit(n)

    def show_rect(self, n, r):
        it = self.items_[n]
        self.ensureVisible(it.local.mapRectToScene(rectf(r)), 60, 120)
        self._scrolled()

    @property
    def current(self):
        return self._current

    def _scrolled(self, *_):
        y = self.verticalScrollBar().value()
        if y != self._last_y:
            before, self._last_y = self._last_y, y
            if not self._zooming:
                self.scrolled.emit(before, y)
        if not self.items_:
            return
        y = self.mapToScene(0, self.viewport().height() // 3).y()
        lo, hi = 0, len(self.items_) - 1
        while lo < hi:
            m = (lo + hi) // 2
            if self.items_[m].pos().y() + self.items_[m].h + GAP / 2 < y:
                lo = m + 1
            else:
                hi = m
        if lo != self._current:
            self._current = lo
            self.page_changed.emit(lo)
            if self.tool == "table":
                self._spot.start()

    # ── 그리기(보이는 페이지만, 한 번에 하나씩) ──
    def need(self, it):
        s = self.device_scale()
        vis = self._visible(it)
        if vis.isEmpty() or (it.pm and it.rev == self.s.stamp(it.no) and abs(it.scale_ - s) < 1e-3 and it.clip.adjusted(-.5, -.5, .5, .5).contains(vis)):
            if it.no in self._cache:
                self._cache.move_to_end(it.no)
            return
        self._queue.add(it.no)
        if self._resizing.isActive() and self._cache:
            return                              # 크기를 바꾸는 동안은 있던 그림을 늘여 보여 준다
        self._timer.start()

    def _visible(self, it):
        r = it.mapRectFromScene(self.mapToScene(self.viewport().rect()).boundingRect())
        return r.intersected(it.boundingRect())

    def _render_next(self):
        if not self._queue or not self.s.doc:
            return
        n = min(self._queue, key=lambda i: abs(i - self._current))
        self._queue.discard(n)
        if n < len(self.items_):
            it = self.items_[n]
            vis = self._visible(it)
            if not vis.isEmpty():
                self.render_page(it, vis)
                it.update()
        if self._queue:
            self._timer.start()
        else:
            self._ahead.start()

    def _render_ahead(self):
        """손을 멈춘 동안 앞뒤 쪽을 하나씩 미리 그려 두어 스크롤이 끊기지 않게 한다."""
        if self._queue or not self.s.doc or not self.isVisible() or self.box:
            return
        self._settled = True
        s = self.device_scale()
        for n in (self._current + 1, self._current + 2, self._current - 1):
            if 0 <= n < len(self.items_):
                it = self.items_[n]
                if (not it.pm or it.rev != self.s.stamp(n) or abs(it.scale_ - s) > 1e-3) and it.w * it.h * s * s <= FULL_PIXELS:
                    self.render_page(it)
                    self._ahead.start()
                    return
        if self.tool == "edit":             # 글자를 누르자마자 열리도록 이 쪽의 글꼴을 미리 준비한다
            self.s.embedded.warm(self.s.doc, self.s.doc[self._current])
        self._rest.start()

    def render_page(self, it, vis=None):
        s = self.device_scale()
        full = it.boundingRect()
        clip = full
        if it.w * it.h * s * s > FULL_PIXELS:
            vis = vis if vis is not None else self._visible(it)
            m = max(vis.width(), vis.height()) * .25
            clip = vis.adjusted(-m, -m, m, m).intersected(full)
        page = self.s.doc[it.no]
        px = page.get_pixmap(matrix=pymupdf.Matrix(s, s), clip=pymupdf.Rect(clip.left(), clip.top(), clip.right(), clip.bottom()), alpha=False)
        im = QImage(px.samples_mv, px.width, px.height, px.stride, QImage.Format_RGB888)
        it.pm = QPixmap.fromImage(im)
        it.clip = QRectF(px.x / s, px.y / s, px.width / s, px.height / s)
        it.scale_, it.rev = s, self.s.stamp(it.no)
        self._cache[it.no] = px.width * px.height * 4
        self._cache.move_to_end(it.no)
        total = sum(self._cache.values())
        while total > CACHE_BYTES and len(self._cache) > 1:
            k, v = next(iter(self._cache.items()))
            if k == it.no:
                break
            del self._cache[k]
            total -= v
            if k < len(self.items_):
                self.items_[k].pm = None

    def _refresh_now(self, n):
        """편집을 시작/끝낼 때 깜빡이지 않도록 해당 페이지를 바로 다시 그린다."""
        self._chars.pop(n, None)
        self._outlines.pop(n, None)
        it = self.items_[n]
        self.render_page(it)
        it.update()

    @property
    def busy(self):
        return bool(self._queue) or self._resizing.isActive()

    def page_image(self, n):
        """이미 그려 둔 쪽 그림. 없으면 None. 축소판을 만들 때 PDF를 다시 그리지 않으려고 쓴다."""
        it = self.items_[n] if n < len(self.items_) else None
        whole = it and it.pm and it.rev == self.s.stamp(n) and it.clip.width() > it.w - 1.5 and it.clip.height() > it.h - 1.5
        return it.pm if whole else None

    # ── 도구 ──
    def set_tool(self, tool):
        self.finish_box()
        self._drop_press()
        self.clear_object()
        self.clear_multi()
        if tool not in ("select", *MARKUP):
            self.clear_text()
        self.end_crop()
        self._clear_hover()
        self.tool = tool
        self._show_tables()
        self._spot.start() if tool == "table" else self._spot.stop()
        self.setCursor(Qt.ArrowCursor)
        self.viewport().setCursor(self._tool_cursor())
        self.selection_changed.emit()
        self._ahead.start()

    def _tool_cursor(self):
        return {"select": Qt.ArrowCursor, "edit": Qt.ArrowCursor, "addtext": Qt.CrossCursor, 
                "stamp": Qt.PointingHandCursor}.get(self.tool, Qt.IBeamCursor if self.tool in MARKUP else Qt.CrossCursor)

    def at(self, pos):
        """화면 좌표 → (페이지 항목, 회전하지 않은 페이지 좌표)"""
        sp = self.mapToScene(pos)
        for it in self.items_[max(0, self._current - 3):self._current + 12] or self.items_:
            if it.sceneBoundingRect().contains(sp):
                return it, it.local.mapFromScene(sp)
        for it in self.items_:
            if it.sceneBoundingRect().contains(sp):
                return it, it.local.mapFromScene(sp)
        return None, None

    def chars(self, n):
        if n not in self._chars:
            if len(self._chars) > 12:
                self._chars.pop(next(iter(self._chars)))
            self._chars[n] = search.page_chars(self.s.doc[n])
        return self._chars[n]

    def outlines(self, n):
        if n not in self._outlines:
            pg = self.s.doc[n]
            self._outlines[n] = (tm.outline_rects(pg), [i.bbox for i in content.list_images(self.s.doc, pg)])
        return self._outlines[n]

    # ── 마우스 ──
    def _overlay_at(self, pos):
        it = self.itemAt(pos)
        while it and not isinstance(it, Frame):
            it = it.parentItem()
        return it

    def mousePressEvent(self, e):
        self.focused.emit()
        pos = e.position().toPoint()
        if e.button() == Qt.MiddleButton or (e.button() == Qt.LeftButton and self._space):
            self._pan = pos
            self.viewport().setCursor(Qt.ClosedHandCursor)
            return
        over = self._overlay_at(pos)
        if over:
            return super().mousePressEvent(e)
        if e.button() != Qt.LeftButton:
            if self.box:
                self.finish_box()
            return
        it, p = self.at(pos)
        if self.box:
            self.finish_box()
            it, p = self.at(pos)
        if self.obj:
            self.clear_object()
        self.setFocus()
        if not it:
            self.clear_multi()
            self.clear_text()
            return
        ctrl = bool(e.modifiers() & Qt.ControlModifier)
        self._press = {"it": it, "p": p, "pos": pos, "ctrl": ctrl, "moved": False}
        t = self.tool
        if t == "select":
            a = annots.find_at(self.s.doc[it.no], p)
            if a:
                self._press = None
                return self.select_annot(it.no, a)
            self.clear_text()
        elif t in ("pen",):
            self._press["pts"] = [p]
        if t in MARKUP or t == "select":
            self._press["start"] = self._char_at(it.no, p)
        if t == "edit" and not ctrl:
            hit = self._multi_at(it.no, p)
            if hit:
                self._press["multi"] = True
            else:
                self.clear_multi()

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        if self._pan is not None:
            d = pos - self._pan
            self._pan = pos
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - d.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - d.y())
            return
        pr = self._press
        if not pr:
            super().mouseMoveEvent(e)
            if not e.buttons():
                self._hovering(pos)
            return
        if not pr["moved"] and (pos - pr["pos"]).manhattanLength() < 5:
            return
        pr["moved"] = True
        it = pr["it"]
        p = it.local.mapFromScene(self.mapToScene(pos))
        t = self.tool
        if t in MARKUP or t == "select":
            self._drag_text(it.no, pr["start"], self._char_at(it.no, p))
        elif t == "pen":
            pr["pts"].append(p)
            self._draw_path(it, pr["pts"])
        elif t in ("line", "arrow"):
            q = self._snap(pr["p"], p, e.modifiers())
            pr["end"] = q
            self._draw_path(it, [pr["p"], q])
        elif pr.get("multi"):
            d = p - pr["p"]
            for n, b, m in self.sel:
                m.setPos(d)
        else:
            q = p
            if e.modifiers() & Qt.ShiftModifier and t in ("rect", "ellipse"):
                s = max(abs(p.x() - pr["p"].x()), abs(p.y() - pr["p"].y()))
                q = pr["p"] + QPointF(math.copysign(s, p.x() - pr["p"].x()), math.copysign(s, p.y() - pr["p"].y()))
            pr["end"] = q
            self._draw_rubber(it, QRectF(pr["p"], q).normalized())

    def mouseReleaseEvent(self, e):
        if self._pan is not None:
            self._pan = None
            self.viewport().setCursor(self._tool_cursor())
            return
        pr, self._press = self._press, None
        if not pr:
            return super().mouseReleaseEvent(e)
        self._drop_rubber()
        it, n, p, t = pr["it"], pr["it"].no, pr["p"], self.tool
        end = pr.get("end", p)
        r = QRectF(p, end).normalized()
        if t == "select":
            if not pr["moved"]:
                self._follow_link(n, p)
        elif t in MARKUP:
            if self.text_sel:
                self.markup(t)
        elif t == "edit":
            self._release_edit(pr, it, n, p, r, e)
        elif t == "addtext":
            self._new_box(n, p, r if pr["moved"] and r.width() > 15 else None)
        elif t in SHAPES:
            if t == "pen" and len(pr.get("pts", ())) > 1:
                self._add_annot(n, "pen", pr["pts"])
            elif t in ("line", "arrow") and pr["moved"]:
                self._add_annot(n, t, [p, end])
            elif t in ("rect", "ellipse") and r.width() > 3 and r.height() > 3:
                self._add_annot(n, t, r)
        elif t == "redact" and r.width() > 2 and r.height() > 2:
            self.add_marks(n, [pymupdf.Rect(r.left(), r.top(), r.right(), r.bottom())])
        elif t == "table":
            if pr["moved"] and r.width() > 12 and r.height() > 8:
                self.table.emit(n, pymupdf.Rect(r.left(), r.top(), r.right(), r.bottom()))
            else:
                hit = next((x for x in self._grids.get(n, (0, ()))[1] if (p.x(), p.y()) in x), None)
                if hit:
                    self.table.emit(n, hit)
        elif t == "crop" and r.width() > 10 and r.height() > 10:
            self.start_crop(n, r)
        elif t == "stamp" and self.stamp:
            self._place_stamp(n, p)

    def mouseDoubleClickEvent(self, e):
        pos = e.position().toPoint()
        if self._overlay_at(pos):
            return super().mouseDoubleClickEvent(e)
        it, p = self.at(pos)
        if self.tool == "select" and it:
            text, rects = self.chars(it.no)
            i = self._char_at(it.no, p, exact=True)
            if i is not None:
                a = b = i
                while a > 0 and not text[a - 1].isspace():
                    a -= 1
                while b + 1 < len(text) and not text[b + 1].isspace():
                    b += 1
                self._drag_text(it.no, a, b)
        elif self.tool == "edit":
            self.mousePressEvent(e)

    def contextMenuEvent(self, e):
        it, p = self.at(e.pos())
        if self.box and self._overlay_at(e.pos()):
            return self._text_menu(e.globalPos())
        self.context.emit(e.globalPos(), it.no if it else None)

    @staticmethod
    def _snap(a, b, mods):
        if mods & Qt.ShiftModifier:
            d = b - a
            ang = round(math.atan2(d.y(), d.x()) / (math.pi / 4)) * math.pi / 4
            ln = math.hypot(d.x(), d.y())
            return a + QPointF(ln * math.cos(ang), ln * math.sin(ang))
        return b

    # ── 키보드 ──
    _space = _zooming = False
    _settled = False                        # 문서를 연 뒤 첫 화면을 다 그렸는지

    def keyPressEvent(self, e):
        if self.box and self.box.text.hasFocus():
            return super().keyPressEvent(e)
        k = e.key()
        if k == Qt.Key_Escape:
            if self.obj or self.sel or self.text_sel or self.crop:
                self.clear_object()
                self.clear_multi()
                self.clear_text()
                self.end_crop()
                self.selection_changed.emit()
            else:
                self.tool_done.emit()
        elif k in (Qt.Key_Delete, Qt.Key_Backspace) and (self.obj or self.sel):
            self.delete_selection()
        elif k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down) and (self.obj or self.sel):
            d = 10 if e.modifiers() & Qt.ShiftModifier else 1
            self.nudge({Qt.Key_Left: (-d, 0), Qt.Key_Right: (d, 0), Qt.Key_Up: (0, -d), Qt.Key_Down: (0, d)}[k])
        elif k == Qt.Key_Space and not e.isAutoRepeat():
            self._space = True
            self.viewport().setCursor(Qt.OpenHandCursor)
        elif k == Qt.Key_Home and not e.modifiers():
            self.go_to(0)
        elif k == Qt.Key_End and not e.modifiers():
            self.go_to(len(self.items_) - 1)
        elif k in (Qt.Key_PageUp, Qt.Key_PageDown) and self.fit == "page":
            self.go_to(self._current + (1 if k == Qt.Key_PageDown else -1))
        else:
            super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() == Qt.Key_Space and not e.isAutoRepeat():
            self._space = False
            self.viewport().setCursor(self._tool_cursor())
        super().keyReleaseEvent(e)

    # ── 임시 그림 ──
    def _draw_rubber(self, it, r):
        if not isinstance(self._rubber, QGraphicsRectItem) or self._rubber.parentItem() is not it.local:
            self._drop_rubber()
            self._rubber = QGraphicsRectItem(it.local)
            pen = QPen(ACCENT, 1.2, Qt.DashLine)
            pen.setCosmetic(True)
            self._rubber.setPen(pen)
            c = QColor(ACCENT)
            c.setAlpha(28)
            self._rubber.setBrush(c)
            self._rubber.setZValue(30)
        self._rubber.setRect(r)

    def _draw_path(self, it, pts):
        if not isinstance(self._rubber, QGraphicsPathItem):
            self._drop_rubber()
            self._rubber = QGraphicsPathItem(it.local)
            st = self.style_
            self._rubber.setPen(QPen(QColor(st["stroke"]), st["width"], Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            self._rubber.setZValue(30)
        path = QPainterPath(pts[0])
        for q in pts[1:]:
            path.lineTo(q)
        self._rubber.setPath(path)

    def _drop_rubber(self):
        if self._rubber:
            self.scene().removeItem(self._rubber)
            self._rubber = None

    def _clear_hover(self):
        if self._hover:
            if self._hover[1].scene():
                self.scene().removeItem(self._hover[1])
            self._hover = None

    def _hovering(self, pos):
        if self.tool == "select":
            it, p = self.at(pos)
            cur = Qt.ArrowCursor
            if it and not self._overlay_at(pos):
                if self._link_at(it.no, p):
                    cur = Qt.PointingHandCursor
                elif self._char_at(it.no, p, exact=True) is not None:
                    cur = Qt.IBeamCursor
            self.viewport().setCursor(cur)
            return
        if self.tool != "edit":
            return
        it, p = self.at(pos)
        hit = None
        if it and not self._overlay_at(pos):
            texts, imgs = self.outlines(it.no)
            q = pymupdf.Point(p.x(), p.y())
            hit = next(((it.no, tuple(r), 0) for r in texts if q in r), None) or next(((it.no, tuple(r), 1) for r in reversed(imgs) if q in r), None)
        if (self._hover[0] if self._hover else None) == hit:
            return
        self._clear_hover()
        self.viewport().setCursor(Qt.ArrowCursor if not hit else Qt.SizeAllCursor if hit[2] else Qt.IBeamCursor)
        if hit:
            c = QColor(ACCENT)
            c.setAlpha(14)
            r = pymupdf.Rect(hit[1]) + (-2, -1, 2, 1)
            self._hover = (hit, Mark(it.local, [r], c, "#7fb8ff", 4, False))

    # ── 본문 선택 ──
    def _char_at(self, n, p, exact=False):
        text, rects = self.chars(n)
        x, y = p.x(), p.y()
        best, bd = None, 1e9
        for i, r in enumerate(rects):
            if r is None:
                continue
            if r[0] <= x <= r[2] and r[1] <= y <= r[3]:
                return i
            if not exact:
                dx = max(r[0] - x, 0, x - r[2])
                dy = max(r[1] - y, 0, y - r[3])
                d = dx + dy * 6
                if d < bd:
                    best, bd = i, d
        return best

    def _drag_text(self, n, a, b):
        if a is None or b is None:
            return
        if a > b:
            a, b = b, a
        text, rects = self.chars(n)
        rs = search.merge_rects(rects[a:b + 1])
        self.clear_text()
        c = QColor(ACCENT)
        c.setAlpha(70)
        self.text_sel = {"page": n, "rects": rs, "text": text[a:b + 1].rstrip("\n"), "item": Mark(self.items_[n].local, rs, c, z=6)}
        self.selection_changed.emit()

    def clear_text(self):
        if self.text_sel:
            m = self.text_sel["item"]
            self.text_sel = None
            if m.scene():
                self.scene().removeItem(m)

    def select_all_text(self):
        n = self._current
        text, rects = self.chars(n)
        if any(rects):
            self._drag_text(n, 0, len(text) - 1)

    def copy(self):
        if self.box:
            QGuiApplication.clipboard().setText(self.box.cursor().selectedText().replace("\u2029", "\n").replace("\u2028", "\n"))
        elif self.text_sel:
            if not self.s.allowed("copy"):
                return self.blocked.emit("copy")
            QGuiApplication.clipboard().setText(self.text_sel["text"])
            self.status.emit("선택한 텍스트를 복사했습니다.")

    # ── 링크 ──
    def _link_at(self, n, p):
        if n not in self._links:
            self._links[n] = self.s.doc[n].get_links()
        q = pymupdf.Point(p.x(), p.y())
        return next((k for k in self._links[n] if q in k["from"]), None)

    def _follow_link(self, n, p):
        k = self._link_at(n, p)
        if not k:
            return
        if k["kind"] == pymupdf.LINK_GOTO:
            self.go_to(k["page"])
        elif k["kind"] == pymupdf.LINK_URI and k["uri"].lower().startswith(("http://", "https://", "mailto:")):
            m = QMenu(self)
            m.addAction(f"열기: {k['uri'][:80]}", lambda: QDesktopServices.openUrl(QUrl(k["uri"])))
            m.addAction("링크 주소 복사", lambda: QGuiApplication.clipboard().setText(k["uri"]))
            m.exec(self.cursor().pos())

    # ── 글상자 편집 ──
    def _guard(self, what="modify"):
        if self.s.allowed(what):
            return True
        self.blocked.emit(what)
        return False

    def _release_edit(self, pr, it, n, p, r, e):
        if pr.get("multi"):
            if not self.sel:                # 누르고 있는 사이 선택이 풀렸다
                return
            if pr["moved"]:
                d = self.sel[0][2].pos()
                self.apply_multi(lambda b: b.update(x=b["x"] + d.x(), y=b["y"] + d.y()), "글상자 이동")
            else:
                b = self._multi_at(n, p)
                self.clear_multi()
                self._open_at(n, p, b)
            return
        if pr["moved"]:
            if not self._guard():
                return
            area = (r.left(), r.top(), r.right(), r.bottom())
            boxes = self._readable(lambda: self._boxes(n, area))
            if boxes:
                self._set_multi(n, boxes, pr["ctrl"])
        elif pr["ctrl"]:
            b = self._readable(lambda: self._box_at(n, p))
            if b:
                self._set_multi(n, [b], True)
        else:
            self._open_at(n, p)

    def _boxes(self, n, only):
        pg = self.s.doc[n]
        self.s.chooser.asked.clear()
        with tm.unrotated(pg):
            bs = tm.page_boxes(self.s.doc, pg, self.s.chooser, only)
        ok = [b for b in bs if not tm.is_rtl(b)]
        if len(ok) < len(bs):
            self.status.emit("아랍어·히브리어처럼 오른쪽에서 왼쪽으로 쓰는 글은 고칠 수 없습니다.")
            if not ok:
                self.s.chooser.asked.clear()
        return ok

    def _readable(self, read):
        """read()로 글상자를 읽되, 읽을 수 없는 글꼴이 있으면 대신 쓸 글꼴을 물어본 뒤 다시 읽는다. 취소하면 False."""
        got = read()
        need = gather(self.s.chooser, [got] if isinstance(got, dict) else got or ())
        if not need:
            return got
        self._clear_hover()
        if not self._guard():
            return False
        if not settle(self.window(), self.s.swap, need):
            self.status.emit("글꼴이 없어 편집하지 않았습니다.")
            return False
        got = read()
        self.s.chooser.asked.clear()
        return got

    def _box_at(self, n, p):
        bs = self._boxes(n, (p.x(), p.y()))
        return min(bs, key=lambda b: b["w"] * b["h"]) if bs else None

    def _open_at(self, n, p, box=None):
        if not box:
            box = self._readable(lambda: self._box_at(n, p))
            if box is False:                # 글꼴을 정하지 않고 취소했다
                return
        if box:
            if self._guard():
                self.open_box(n, box, p)
            return
        a = annots.find_at(self.s.doc[n], p)
        if a:
            return self.select_annot(n, a)
        for ref in reversed(content.list_images(self.s.doc, self.s.doc[n])):
            if pymupdf.Point(p.x(), p.y()) in ref.bbox:
                return self.select_image(n, ref) if self._guard() else None
        self.selection_changed.emit()

    def open_box(self, n, box, p=None, new=False):
        self._clear_hover()
        if not new:
            pg = self.s.doc[n]
            with tm.unrotated(pg):
                tm.remove_box(self.s.doc, pg, box)
            pg = None                           # 붙잡고 있으면 양식 칸이 빠진 옛 쪽이 그려진다
            self.s.touch((n,))
            self._refresh_now(n)
        b = BoxItem(self.items_[n].local, box, self.s.chooser.plan)
        b.page, b.new = n, new
        b.finished.connect(self.finish_box)
        b.menu.connect(self._text_menu)
        b.cursor_moved.connect(self.selection_changed)
        b.changed.connect(self.selection_changed)
        b.lacking.connect(self._lacking)
        self.box = b
        self._keep.start()
        b.text.setFocus(Qt.MouseFocusReason)
        c = b.cursor()
        if p is not None and not new:
            pt = b.text.mapFromParent(b.mapFromParent(p))
            c.setPosition(b.lay.hitTest(pt, Qt.FuzzyHit))
        else:
            c.movePosition(c.MoveOperation.End)
        b.text.setTextCursor(c)
        self.setFocus()
        self.selection_changed.emit()

    def _lacking(self):
        """입력한 글자가 원본 글꼴에 없을 때: 대신 쓸 글꼴을 고르게 하고, 취소하면 그 글자를 뺀다."""
        b = self.box
        need = gather(self.s.chooser)
        if not b or not need:
            return
        ok = settle(self.window(), self.s.swap, need)
        if b is self.box:
            b.refill(None if ok else set().union(*need.values()))
            self.setFocus()
            b.text.setFocus()
            self.selection_changed.emit()

    def _keep_draft(self):
        b = self.box
        if b and b.modified:
            now = b.result()
            if now != self._kept:
                self._kept = now
                self.s.keep_draft(b.page, None if b.new else b.box, now)

    def cancel_box(self):
        """화면에서만 편집기를 치운다(문서는 건드리지 않음)."""
        self._keep.stop()
        self._kept = None
        if self.box:
            self.s.keep_draft(0, None, None)
            b, self.box = self.box, None
            b.blockSignals(True)
            b.setVisible(False)
            if b.scene():
                self.scene().removeItem(b)
            self._dead = b                  # 이벤트 처리 중 삭제되지 않도록 잠시 보관

    @guarded
    def finish_box(self):
        b = self.box
        if not b:
            return
        n = b.page
        empty = not tm.box_text(b.result()).strip()
        if (b.new and empty) or not b.modified and not b.new:
            self.cancel_box()
            if not b.new:
                self.s.revert(n)
                self._refresh_now(n)
            self.selection_changed.emit()
            return
        res = b.result()
        label = "텍스트 추가" if b.new else "텍스트 삭제" if empty else "텍스트 편집"
        pg = self.s.doc[n]
        with tm.unrotated(pg):
            if not empty:
                tm.write_box(self.s.doc, pg, res, self.s.pool)
        pg = None
        self.s.commit(label, n)
        self._refresh_now(n)
        self.cancel_box()
        self.selection_changed.emit()
        self.committed.emit(label)

    def recover(self):
        """고치다가 실패했을 때 문서를 고치기 전으로 돌려놓는다. 입력하던 글은 복사해 둔다."""
        b = self.box
        lost = tm.box_text(b.result()).strip() if b and b.modified else ""
        if lost:
            QGuiApplication.clipboard().setText(lost)
        self.s.revert()
        self.reload(True)
        self.status.emit("작업을 마치지 못해 이전 상태로 되돌렸습니다." + (" 입력한 글은 복사해 두었습니다." if lost else ""))

    def delete_box(self):
        b = self.box
        if b:
            c = b.cursor()
            c.select(c.SelectionType.Document)
            c.removeSelectedText()
            self.finish_box()

    def _new_box(self, n, p, r=None):
        if not self._guard():
            return
        run = tm.new_run("", **self.style_["run"])
        x, y = (r.left(), r.top()) if r else (p.x(), p.y() - run["z"] * .6)
        rot = self.s.doc[n].rotation
        box = tm.new_box(x, y, r.width() if r else 40, angle=-rot if rot else 0.0, paras=[tm.new_para(runs=[run], lh=1.4)])
        if not r:
            pr = self.s.doc[n].cropbox
            box["grow"] = max(60, pr.width - x - 12) if not rot else 400
        self.open_box(n, box, new=True)
        self.tool_done.emit()

    def _text_menu(self, gpos):
        b = self.box
        if not b:
            return
        m = QMenu(self)
        t = b.text
        has = t.textCursor().hasSelection()
        for name, fn, on in (("잘라내기", lambda: (self.copy(), t.textCursor().removeSelectedText()), has), ("복사", self.copy, has),
                             ("붙여넣기", lambda: t.textCursor().insertText(QGuiApplication.clipboard().text()), True)):
            m.addAction(name, fn).setEnabled(on)
        m.addSeparator()
        m.addAction("편집 마치기", self.finish_box)
        m.addAction("글상자 삭제", self.delete_box)
        m.exec(gpos)

    # ── 여러 글상자 ──
    def _multi_at(self, n, p):
        return next((b for k, b, _ in self.sel if k == n and pymupdf.Point(p.x(), p.y()) in tm.box_rect(b)), None)

    def _set_multi(self, n, boxes, add):
        if not add or (self.sel and self.sel[0][0] != n):
            self.clear_multi()
        for b in boxes:
            r = tuple(tm.box_rect(b))
            old = next((s for s in self.sel if tuple(tm.box_rect(s[1])) == r), None)
            if old:
                if add and len(boxes) == 1:
                    self.scene().removeItem(old[2])
                    self.sel.remove(old)
                continue
            c = QColor(ACCENT)
            c.setAlpha(22)
            self.sel.append((n, b, Mark(self.items_[n].local, [r], c, ACCENT, 7, False)))
        self.selection_changed.emit()

    def clear_multi(self):
        for _, _, m in self.sel:
            if m.scene():
                self.scene().removeItem(m)
        had, self.sel = bool(self.sel), []
        if had:
            self.selection_changed.emit()

    @guarded
    def apply_multi(self, change, label, delete=False):
        """선택한 글상자들을 한꺼번에 바꾼다. 이력에는 한 번만 남는다."""
        if not self.sel:
            return
        n = self.sel[0][0]
        boxes = [b for _, b, _ in self.sel]
        pg = self.s.doc[n]
        out = []
        with tm.unrotated(pg):
            tm.remove_boxes(self.s.doc, pg, boxes)
            for b in boxes:
                if not delete:
                    change(b)
                    w = tm.write_box(self.s.doc, pg, b, self.s.pool, flush=False)
                    if w:
                        out.append(dict(w, own=1))
            self.s.pool.flush()
        pg = None
        self.s.commit(label, n)
        self.clear_multi()
        self._refresh_now(n)
        if out:
            self._set_multi(n, out, False)
        self.committed.emit(label)

    # ── 이미지·주석 선택 ──
    def _frame(self, n, r, **kw):
        f = Frame(self.items_[n].local, rectf(r), **kw)
        return f

    def select_image(self, n, ref):
        self._clear_hover()
        self.clear_object()
        f = self._frame(n, ref.bbox, keep=True)
        self.obj = {"kind": "image", "page": n, "ref": ref, "frame": f}
        f.changed.connect(self._object_moved)
        self.selection_changed.emit()

    def select_annot(self, n, a):
        self.clear_object()
        kind = annots.kind(a)
        movable = kind not in ("highlight", "underline", "strike")
        f = self._frame(n, annots.rect(a), resize=movable and kind != "note", keep=kind in ("stamp", "pen"))
        if not movable:
            f.setAcceptedMouseButtons(Qt.NoButton)
        self.obj = {"kind": "annot", "page": n, "xref": a.xref, "type": kind, "frame": f}
        f.changed.connect(self._object_moved)
        self.selection_changed.emit()

    def clear_object(self):
        if self.obj:
            f = self.obj["frame"]
            self.obj = None
            f.blockSignals(True)
            f.setVisible(False)
            if f.scene():
                self.scene().removeItem(f)
            self._dead2 = f
            self.selection_changed.emit()

    def _object_moved(self):
        o = self.obj
        r = o["frame"].rect()
        self.set_object_rect(pymupdf.Rect(r.left(), r.top(), r.right(), r.bottom()))

    @guarded
    def set_object_rect(self, r):
        o = self.obj
        n = o["page"]
        pg = self.s.doc[n]
        if o["kind"] == "image":
            with tm.unrotated(pg):
                if not content.place_image(self.s.doc, pg, o["ref"], r):
                    return self.reload()
            self._after_object("이미지 이동·크기 조절")
            self._reselect_image(n, r)
        else:
            x = annots.set_rect(self.s.doc, pg, o["xref"], r)
            self._after_object("주석 이동·크기 조절")
            self._reselect_annot(n, x)

    def _after_object(self, label):
        n = self.obj["page"] if self.obj else self._current
        self.clear_object()
        self.s.commit(label, n)
        self._refresh_now(n)
        self.committed.emit(label)

    def _reselect_image(self, n, r):
        for ref in reversed(content.list_images(self.s.doc, self.s.doc[n])):
            if abs(ref.bbox.x0 - r.x0) < 1.5 and abs(ref.bbox.y0 - r.y0) < 1.5:
                return self.select_image(n, ref)

    def _reselect_annot(self, n, xref):
        pg = self.s.doc[n]
        a = annots.by_xref(pg, xref)
        if a:
            self.select_annot(n, a)

    @guarded
    def replace_image(self, data):
        o = self.obj
        pg = self.s.doc[o["page"]]
        with tm.unrotated(pg):
            content.replace_image(self.s.doc, pg, o["ref"], data)
        self._after_object("이미지 교체")

    @guarded
    def style_annot(self, **kw):
        o = self.obj
        n, x = o["page"], o["xref"]
        annots.restyle(self.s.doc[n], x, **kw)
        self._after_object("주석 모양 변경")
        self._reselect_annot(n, x)

    @guarded
    def delete_selection(self):
        if self.sel:
            if self._guard():
                self.apply_multi(None, "글상자 삭제", delete=True)
        elif self.obj:
            o = self.obj
            pg = self.s.doc[o["page"]]
            if o["kind"] == "image":
                with tm.unrotated(pg):
                    content.delete_image(self.s.doc, pg, o["ref"])
                self._after_object("이미지 삭제")
            elif self._guard("annotate"):
                annots.delete(pg, o["xref"])
                self._after_object("주석 삭제")

    def nudge(self, d):
        if self.sel:
            self.apply_multi(lambda b: b.update(x=b["x"] + d[0], y=b["y"] + d[1]), "글상자 이동")
        elif self.obj and self.obj["frame"].acceptedMouseButtons():
            r = self.obj["frame"].rect().translated(*d)
            self.set_object_rect(pymupdf.Rect(r.left(), r.top(), r.right(), r.bottom()))

    # ── 추가 ──
    @guarded
    def markup(self, kind):
        """선택한 본문에 형광펜·밑줄·취소선을 긋는다."""
        ts = self.text_sel
        if not ts or not self._guard("annotate"):
            return
        n = ts["page"]
        annots.add_markup(self.s.doc[n], kind, ts["rects"], self.style_[kind], ts["text"], self.style_["mark_opacity"])
        self.clear_text()
        self.s.commit(MARKUP[kind], n)
        self._refresh_now(n)
        self.committed.emit(MARKUP[kind])

    @guarded
    def _add_annot(self, n, kind, geo):
        if not self._guard("annotate"):
            return
        a = annots.add_shape(self.s.doc[n], kind, geo, self.style_)
        x = a.xref
        self.s.commit(SHAPES[kind] + " 추가", n)
        self._refresh_now(n)
        self.committed.emit(SHAPES[kind] + " 추가")
        if kind != "pen":
            self.tool_done.emit()
            self._reselect_annot(n, x)

    @guarded
    def _place_stamp(self, n, p):
        if not self._guard("annotate"):
            return
        data, w, label = self.stamp
        a = annots.add_stamp(self.s.doc[n], data, p.x(), p.y(), w, label)
        x = a.xref
        self.s.commit(label + " 넣기", n)
        self._refresh_now(n)
        self.committed.emit(label + " 넣기")
        self.stamp = None
        self.tool_done.emit()
        self._reselect_annot(n, x)

    @guarded
    def add_image(self, data):
        if not self._guard():
            return
        n = self._current
        pg = self.s.doc[n]
        px = pymupdf.Pixmap(data)
        r = pg.cropbox
        w = min(px.width * .75, r.width * .6)
        h = w * px.height / px.width
        if h > r.height * .7:
            w, h = w * r.height * .7 / h, r.height * .7
        it = self.items_[n]
        c = it.local.mapFromScene(self.mapToScene(self.viewport().rect().center()))
        x, y = max(0, min(c.x() - w / 2, r.width - w)), max(0, min(c.y() - h / 2, r.height - h))
        box = pymupdf.Rect(x, y, x + w, y + h)
        with tm.unrotated(pg):
            pg.insert_image(box, stream=data, keep_proportion=False)
        self.s.commit("이미지 추가", n)
        self._refresh_now(n)
        self.committed.emit("이미지 추가")
        self._reselect_image(n, box)

    # ── 민감한 정보 표시 ──
    def add_marks(self, n, rects):
        self.marks.setdefault(n, []).extend(rects)
        self.show_marks()
        self.selection_changed.emit()

    def clear_marks(self):
        self.marks = {}
        self.show_marks()
        self.selection_changed.emit()

    def undo_mark(self):
        if self.marks:
            n = next(reversed(self.marks))
            self.marks[n].pop()
            if not self.marks[n]:
                del self.marks[n]
            self.show_marks()
            self.selection_changed.emit()

    def show_marks(self):
        for m in self._mark_items:
            if m.scene():
                self.scene().removeItem(m)
        self._mark_items = [Mark(self.items_[n].local, rs, QColor(217, 52, 43, 60), "#d9342b", 8, False)
                            for n, rs in self.marks.items() if n < len(self.items_)]

    # ── 표 ──
    def tables_on(self, n):
        """이 쪽에서 찾은 표의 영역."""
        have = self._grids.get(n)
        if not have or have[0] != self.s.stamp(n):
            pg = self.s.doc[n]
            with tm.unrotated(pg):
                have = self._grids[n] = self.s.stamp(n), tables.find(pg)
        return have[1]

    def _spot_tables(self):
        if self.tool == "table" and self.s.doc:
            self.tables_on(self._current)
            self._show_tables()
            self.selection_changed.emit()

    def _show_tables(self):
        for m in self._grid_items:
            if m.scene():
                self.scene().removeItem(m)
        self._grid_items = []
        if self.tool == "table":
            c = QColor(ACCENT)
            c.setAlpha(36)
            self._grid_items = [Mark(self.items_[n].local, rs, c, ACCENT, 8) for n, (st, rs) in self._grids.items() if n < len(self.items_) and st == self.s.stamp(n)]

    # ── 검색 표시 ──
    def show_hits(self, hits, active=None):
        for m in self._hit_items:
            if m.scene():
                self.scene().removeItem(m)
        by = {}
        for h in hits:
            if h is not active:
                by.setdefault(h.page, []).extend(h.rects)
        self._hit_items = [Mark(self.items_[n].local, rs, "#fff08a", z=5) for n, rs in by.items() if n < len(self.items_)]
        if active and active.page < len(self.items_):
            self._hit_items.append(Mark(self.items_[active.page].local, active.rects, "#ffb340", "#e07800", 5))

    # ── 자르기 ──
    def start_crop(self, n, r):
        self.end_crop()
        f = self._frame(n, (r.left(), r.top(), r.right(), r.bottom()))
        dim = QGraphicsPathItem(self.items_[n].local)
        dim.setPen(Qt.NoPen)
        dim.setBrush(QBrush(QColor(0, 0, 0, 90)))
        dim.setZValue(15)
        self.crop = {"page": n, "frame": f, "dim": dim}
        f.changing.connect(self._crop_dim)
        self._crop_dim()
        self.selection_changed.emit()

    def _crop_dim(self):
        c = self.crop
        cb = self.s.doc[c["page"]].cropbox
        full, hole = QPainterPath(), QPainterPath()
        full.addRect(QRectF(0, 0, cb.width, cb.height))
        hole.addRect(c["frame"].rect())
        c["dim"].setPath(full.subtracted(hole))

    def crop_rect(self):
        r = self.crop["frame"].rect()
        return pymupdf.Rect(r.left(), r.top(), r.right(), r.bottom())

    def end_crop(self):
        if self.crop:
            for k in ("frame", "dim"):
                if self.crop[k].scene():
                    self.scene().removeItem(self.crop[k])
            self.crop = None
