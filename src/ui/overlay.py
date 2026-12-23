"""페이지 위에 겹치는 조작 요소: 글상자 편집기, 이동·크기 조절 틀."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QGraphicsItem, QGraphicsObject, QGraphicsTextItem

from core import fonts, textmodel as tm

ACCENT = QColor("#0a7aff")
_CUR = {"nw": Qt.SizeFDiagCursor, "se": Qt.SizeFDiagCursor, "ne": Qt.SizeBDiagCursor, "sw": Qt.SizeBDiagCursor, "n": Qt.SizeVerCursor,
        "s": Qt.SizeVerCursor, "e": Qt.SizeHorCursor, "w": Qt.SizeHorCursor, "rot": Qt.CrossCursor, "move": Qt.SizeAllCursor}


class Frame(QGraphicsObject):
    """테두리를 끌어 옮기고 손잡이로 크기·각도를 바꾸는 틀. 좌표는 부모(페이지 내용) 기준 pt."""
    changing = Signal()
    changed = Signal()

    def __init__(self, parent, rect, angle=0, resize=True, rotate=False, inside=True, keep=False):
        super().__init__(parent)
        self.w, self.h = rect.width(), rect.height()
        self.setPos(rect.topLeft())
        self.setRotation(angle)
        self.can_resize, self.can_rotate, self.inside, self.keep = resize, rotate, inside, keep
        self.setAcceptHoverEvents(True)
        self.setZValue(20)
        self._drag = None
        self.min_size = 6

    def px(self, n):
        """화면 픽셀 n개에 해당하는 pt 길이."""
        v = self.scene().views()[0] if self.scene() and self.scene().views() else None
        return n / (v.transform().m11() if v else 1)

    def handles(self):
        w, h, o = self.w, self.h, 0
        d = {}
        if self.can_resize:
            d = {"nw": (o, o), "n": (w / 2, 0), "ne": (w, 0), "e": (w, h / 2), "se": (w, h), "s": (w / 2, h), "sw": (0, h), "w": (0, h / 2)}
            if h < self.px(26):
                d.pop("e"), d.pop("w")
            if w < self.px(40):
                d.pop("n"), d.pop("s")
        if self.can_rotate:
            d["rot"] = (w / 2, -self.px(24))
        return d

    def boundingRect(self):
        m = self.px(32)
        return QRectF(-m, -m, self.w + 2 * m, self.h + 2 * m)

    def shape(self):
        p = QPainterPath()
        b = self.px(6)
        outer = QRectF(-b, -b, self.w + 2 * b, self.h + 2 * b)
        p.addRect(outer)
        if not self.inside and self.w > 2 * b and self.h > 0:
            q = QPainterPath()
            q.addRect(QRectF(0, 0, self.w, self.h))
            p = p.subtracted(q)
        r = self.px(8)
        for x, y in self.handles().values():
            c = QPainterPath()
            c.addEllipse(QPointF(x, y), r, r)
            p = p.united(c)
        return p

    def hit(self, pos):
        r = self.px(8)
        for k, (x, y) in self.handles().items():
            if abs(pos.x() - x) <= r and abs(pos.y() - y) <= r:
                return k
        return "move"

    def paint(self, p, opt, widget=None):
        p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(ACCENT, 1.3)
        pen.setCosmetic(True)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(0, 0, self.w, self.h))
        hs = self.handles()
        if "rot" in hs:
            p.drawLine(QPointF(self.w / 2, 0), QPointF(*hs["rot"]))
        p.setBrush(QColor("white"))
        r = self.px(4)
        for k, (x, y) in hs.items():
            if k == "rot":
                p.drawEllipse(QPointF(x, y), r * 1.2, r * 1.2)
            else:
                p.drawRoundedRect(QRectF(x - r, y - r, 2 * r, 2 * r), r * .5, r * .5)

    def hoverMoveEvent(self, e):
        self.setCursor(_CUR[self.hit(e.pos())])

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return e.ignore()
        self._drag = (self.hit(e.pos()), self.mapToParent(e.pos()), QPointF(self.pos()), self.w, self.h, self.rotation())
        self._moved = False

    def mouseMoveEvent(self, e):
        if not self._drag:
            return
        k, start, p0, w0, h0, a0 = self._drag
        now = self.mapToParent(e.pos())
        d = now - start
        if not self._moved and math.hypot(d.x(), d.y()) < self.px(3):
            return
        self._moved = True
        self.prepareGeometryChange()
        if k == "move":
            if e.modifiers() & Qt.ShiftModifier:
                d = QPointF(d.x(), 0) if abs(d.x()) > abs(d.y()) else QPointF(0, d.y())
            self.setPos(p0 + d)
        elif k == "rot":
            c = self.mapToParent(QPointF(self.w / 2, self.h / 2))
            a = math.degrees(math.atan2(now.y() - c.y(), now.x() - c.x())) + 90
            a = round(a / 15) * 15 if e.modifiers() & Qt.ShiftModifier else round(a) if abs(a % 90 - 45) < 42 else round(a / 90) * 90
            self.set_angle((a + 180) % 360 - 180, c)
        else:
            r = math.radians(a0)
            dx, dy = d.x() * math.cos(r) + d.y() * math.sin(r), -d.x() * math.sin(r) + d.y() * math.cos(r)
            w = w0 + (dx if "e" in k else -dx if "w" in k else 0)
            h = h0 + (dy if "s" in k else -dy if "n" in k else 0)
            w, h = max(w, self.min_size), max(h, self.min_size)
            if self.keep and len(k) == 2 and not e.modifiers() & Qt.ShiftModifier:
                s = max(w / w0, h / h0)
                w, h = w0 * s, h0 * s
            ox, oy = (w0 - w if "w" in k else 0), (h0 - h if "n" in k else 0)
            self.resized(w, h, k)
            if "n" in k:
                oy = h0 - self.h if self.h != h else oy
            self.setPos(p0 + QPointF(ox * math.cos(r) - oy * math.sin(r), ox * math.sin(r) + oy * math.cos(r)))
        self.changing.emit()
        self.update()

    def resized(self, w, h, handle):
        self.w, self.h = w, h

    def set_angle(self, a, center=None):
        c = center or self.mapToParent(QPointF(self.w / 2, self.h / 2))
        self.setRotation(a)
        r = math.radians(a)
        x, y = self.w / 2, self.h / 2
        self.setPos(c - QPointF(x * math.cos(r) - y * math.sin(r), x * math.sin(r) + y * math.cos(r)))

    def mouseReleaseEvent(self, e):
        d, self._drag = self._drag, None
        if d and self._moved:
            self.changed.emit()

    def rect(self):
        return QRectF(self.pos(), self.pos() + QPointF(self.w, self.h))


class _Text(QGraphicsTextItem):
    def __init__(self, parent):
        super().__init__(parent)
        self.setTextInteractionFlags(Qt.TextEditorInteraction)
        self.setScale(1 / tm.K)

    def keyPressEvent(self, e):
        box = self.parentItem()
        k, ctrl = e.key(), bool(e.modifiers() & Qt.ControlModifier)
        if k == Qt.Key_Escape:
            box.finished.emit()
        elif ctrl and k == Qt.Key_V or k == Qt.Key_Insert and e.modifiers() & Qt.ShiftModifier:
            t = QGuiApplication.clipboard().text().replace("\r\n", "\n")
            self.textCursor().insertText(t)     # 서식 없이 붙여 넣어 주변 글자 서식을 따른다
        elif ctrl and k in (Qt.Key_B, Qt.Key_I, Qt.Key_U):
            box.shortcut.emit({Qt.Key_B: "bold", Qt.Key_I: "i", Qt.Key_U: "u"}[k])
        elif k == Qt.Key_Tab:
            self.textCursor().insertText("    ")
        else:
            super().keyPressEvent(e)

    def paint(self, p, opt, w=None):
        opt.state &= ~opt.state.State_HasFocus        # 기본 점선 테두리를 그리지 않는다
        opt.state &= ~opt.state.State_Selected
        super().paint(p, opt, w)

    def shape(self):
        """손잡이와 겹치는 곳은 비워서 손잡이가 먼저 잡히게 한다."""
        p = QPainterPath()
        p.addRect(self.boundingRect())
        box = self.parentItem()
        r = box.px(7) * tm.K
        hole = QPainterPath()
        for x, y in box.handles().values():
            hole.addEllipse(QPointF(x * tm.K, y * tm.K), r, r)
        return p.subtracted(hole)

    def contextMenuEvent(self, e):
        self.parentItem().menu.emit(e.screenPos())

    def inputMethodEvent(self, e):
        super().inputMethodEvent(e)
        self.update()


class BoxItem(Frame):
    """워드프로세서처럼 글자를 고치는 글상자."""
    finished = Signal()
    shortcut = Signal(str)
    cursor_moved = Signal()
    menu = Signal(object)
    lacking = Signal()                  # 원본 글꼴에 없는 글자를 입력함

    def __init__(self, parent, box, plan=None):
        super().__init__(parent, QRectF(box["x"], box["y"], box["w"], max(box["h"], 4)), box["angle"], True, True, inside=False)
        self.box = box
        self.doc = tm.build_document(box)
        self.lay = self.doc._layout
        self.text = _Text(self)
        self.text.setDocument(self.doc)
        self._geom()
        self.original = self.signature()
        self.lay.documentSizeChanged.connect(self._geom)
        self.doc.cursorPositionChanged.connect(lambda _: self.cursor_moved.emit())
        self.plan = plan                # 새 글자에 맞는 글꼴을 정해 주는 함수
        self._fresh = self._last = None
        self.doc.contentsChange.connect(self._typed)

    def _typed(self, pos, removed, added):
        if added and self.plan:
            if self._fresh is None:
                QTimer.singleShot(0, self._fill_fonts)
            a, b = self._fresh or (pos, pos)
            self._fresh = (min(a, pos), max(b, pos + added))

    def _fill_fonts(self):
        """방금 입력한 글자가 이 쪽의 글꼴 조각에 없으면 다른 쪽의 같은 글꼴에서 찾고, 그래도 없으면 사용자가 고른 글꼴로 바꾼다."""
        if not self._fresh or not self.scene():     # 이미 맞췄거나, 그 사이 실행 취소 등으로 편집기가 닫힌 경우
            return
        (a, b), self._fresh = self._fresh, None
        self._last = a, b
        jobs = []
        block = self.doc.findBlock(a)
        while block.isValid() and block.position() < b:
            segs, fmts, base = [], [], block.position()
            it = block.begin()
            while not it.atEnd():
                fr = it.fragment()
                it += 1
                f = fr.charFormat()
                s = fr.position() - base
                segs.append((s, s + fr.length(), list(f.fontFamilies() or ["Malgun Gothic"]), int(f.fontWeight()) or 400, int(f.fontItalic()), f.property(tm.P_BASE) or ""))
                fmts.append(f)
            for s, e, *new in self.plan(segs, block.text()) if any(x[5] or fonts.base_of(x[2][0]) for x in segs) else ():
                for (s0, e0, *old), f in zip(segs, fmts):
                    c, d = max(s, s0), min(e, e0)
                    if c < d and new != old:
                        f = QTextCharFormat(f)
                        f.setFontFamilies(new[0])
                        f.setFontWeight(new[1])
                        f.setFontItalic(bool(new[2]))
                        f.setProperty(tm.P_BASE, new[3]) if new[3] else f.clearProperty(tm.P_BASE)
                        jobs.append((base + c, base + d, tm.finish_format(f)))
            block = block.next()
        if jobs:
            c = QTextCursor(self.doc)
            c.joinPreviousEditBlock()
            for s, e, f in jobs:
                c.setPosition(s)
                c.setPosition(e, QTextCursor.KeepAnchor)
                c.setCharFormat(f)
            c.endEditBlock()
        if self.plan.__self__.asked:
            self.lacking.emit()

    def refill(self, drop=None):
        """대신 쓸 글꼴을 정한 뒤 다시 맞춘다. drop이 있으면 방금 입력한 것 가운데 그 글자들을 뺀다."""
        a, b = self._last
        b = min(b, self.doc.characterCount() - 1)
        if drop:
            c = QTextCursor(self.doc)
            c.beginEditBlock()
            for k in range(b - 1, a - 1, -1):
                if self.doc.characterAt(k) in drop:
                    c.setPosition(k)
                    c.deleteChar()
            c.endEditBlock()
            a, b = max(a - 1, 0), a + 1         # 낱말째 바꿔 두었던 글꼴도 원래대로 돌린다
        self._fresh = a, b
        self._fill_fonts()

    def signature(self):
        b = tm.read_document(self.doc, self.box)
        return (b["paras"], round(self.pos().x(), 2), round(self.pos().y(), 2), round(self.rotation(), 2), self.lay.valign, self.lay.word,
                0 if self.lay.grow else round(self.lay.width, 1), round(self.lay.min_h, 1))

    @property
    def modified(self):
        return self.signature() != self.original

    def _geom(self, *_):
        self.prepareGeometryChange()
        s = self.lay.documentSize()
        self.w = s.width() / tm.K
        self.h = max(self.lay.content_h, self.lay.min_h) / tm.K if self.lay.valign != "top" else self.lay.content_h / tm.K
        self.update()

    def resized(self, w, h, handle):
        if handle in ("n", "s"):
            self.lay.set_geometry(self.w, h)
            if self.lay.valign == "top":
                self.lay.valign = "top"
        elif handle in ("e", "w"):
            self.lay.set_geometry(w)
        else:
            self.lay.set_geometry(w, h)
        self._geom()
        if self.lay.valign == "top":
            self.h = max(self.lay.content_h, self.lay.min_h) / tm.K

    def result(self):
        b = tm.read_document(self.doc, self.box)
        b.update(x=round(self.pos().x(), 3), y=round(self.pos().y(), 3), angle=round(self.rotation(), 2), valign=self.lay.valign,
                 word=int(self.lay.word), h=round(self.lay.min_h / tm.K if self.lay.valign != "top" else self.lay.content_h / tm.K, 3))
        if not self.lay.grow:
            b.pop("grow", None)
        return b

    # ── 서식 ──
    def cursor(self):
        return self.text.textCursor()

    def _target(self):
        c = self.cursor()
        if not c.hasSelection():
            c.select(QTextCursor.Document)
        return c

    def each_format(self, fn, whole=False):
        """선택 범위(없으면 전체)의 글자 서식을 조각마다 바꾼다."""
        keep = self.cursor()
        c = self._target()
        a, b = c.selectionStart(), c.selectionEnd()
        edit = QTextCursor(self.doc)
        edit.beginEditBlock()
        block = self.doc.findBlock(a)
        while block.isValid() and block.position() <= b:
            parts = []
            it = block.begin()
            while not it.atEnd():
                fr = it.fragment()
                s, e = max(fr.position(), a), min(fr.position() + fr.length(), b)
                if s < e:
                    parts.append((s, e, fr.charFormat()))
                it += 1
            for s, e, f in parts:
                fn(f)
                tm.finish_format(f)
                edit.setPosition(s)
                edit.setPosition(e, QTextCursor.KeepAnchor)
                edit.setCharFormat(f)
            if not block.text():
                f = block.charFormat()
                fn(f)
                tm.finish_format(f)
                edit.setPosition(block.position())
                edit.setBlockCharFormat(f)
            block = block.next()
        edit.endEditBlock()
        self.text.setTextCursor(keep)
        self.lay.relayout()

    def each_para(self, fn):
        c = self.cursor()
        a, b = (c.selectionStart(), c.selectionEnd()) if c.hasSelection() else (0, self.doc.characterCount())
        edit = QTextCursor(self.doc)
        edit.beginEditBlock()
        block = self.doc.findBlock(a)
        while block.isValid() and block.position() <= b:
            f = block.blockFormat()
            fn(f)
            edit.setPosition(block.position())
            edit.setBlockFormat(f)
            block = block.next()
        edit.endEditBlock()
        self.lay.relayout()

    def current_run(self):
        c = self.cursor()
        if c.hasSelection():
            p = c.selectionStart()
            c = QTextCursor(self.doc)
            c.setPosition(p + 1)
        elif c.position() == 0 and self.doc.characterCount() > 1:
            c = QTextCursor(self.doc)
            c.setPosition(1)
        return tm.format_run(c.charFormat())

    def current_para(self):
        return tm.format_para(self.cursor().blockFormat())


class Mark(QGraphicsItem):
    """검색 결과·민감한 정보·비교 결과처럼 색만 칠하는 영역 모음."""

    def __init__(self, parent, rects, fill, border=None, z=5, multiply=True):
        super().__init__(parent)
        self.rects = [QRectF(r[0], r[1], r[2] - r[0], r[3] - r[1]) for r in rects]
        self.fill, self.border, self.multiply = QColor(fill), border and QColor(border), multiply
        self.setZValue(z)
        self.setAcceptedMouseButtons(Qt.NoButton)
        self._b = QRectF()
        for r in self.rects:
            self._b = self._b.united(r)

    def boundingRect(self):
        return self._b.adjusted(-2, -2, 2, 2)

    def paint(self, p, opt, w=None):
        if self.border:
            pen = QPen(self.border, 1.3)
            pen.setCosmetic(True)
            p.setPen(pen)
        else:
            p.setPen(Qt.NoPen)
        p.setBrush(self.fill)
        if self.multiply:
            p.setCompositionMode(QPainter.CompositionMode_Multiply)
        for r in self.rects:
            p.drawRect(r)
