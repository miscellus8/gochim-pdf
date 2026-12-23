"""도구 모음 아래의 설정 막대: 고른 도구나 대상에 맞는 설정만 가로로 보여 준다."""
from PySide6.QtCore import QRect, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontDatabase, QFontMetrics, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QCompleter, QFrame, QGridLayout, QListView, QPushButton, QSizePolicy, QStackedWidget,
                               QStyle, QStyledItemDelegate, QToolButton, QWidget)

from core import fonts, textmodel as tm

from . import annots, theme
from .annots import MARKUP, SHAPES
from .colors import ColorButton, Panel, Swatches
from .widgets import ElidedLabel, NoWheel, Segment, Spin, button, label, row, rule

WEIGHTS = [(100, "아주 얇게"), (200, "더 얇게"), (300, "얇게"), (400, "보통"), (500, "중간"), (600, "약간 굵게"), (700, "굵게"), (800, "더 굵게"), (900, "아주 굵게")]


class _FontRow(QStyledItemDelegate):
    """글꼴 이름을 그 글꼴로 그린다. 보이는 줄의 글꼴만 읽으므로 목록이 길어도 바로 열린다."""
    H, W = 36, 330
    _fonts = {}

    def sizeHint(self, o, i):
        return QSize(self.W, self.H)

    @classmethod
    def _font(cls, fam, name):
        """(이름을 그릴 글꼴, 견본을 따로 보여 줄지). 기호 글꼴처럼 이름을 쓸 수 없으면 기본 글꼴로 쓰고 견본을 붙인다."""
        if fam not in cls._fonts:
            sym = QFontDatabase.writingSystems(fam) == [QFontDatabase.Symbol]
            ok = not sym and all(fonts.index.draws(fam, c) for c in set(name) if not c.isspace())
            f = QFont(fam if ok else QApplication.font().families()[0])
            f.setPixelSize(17 if ok else 14)
            if ok:                                  # 위아래로 유난히 큰 글꼴도 한 줄에 들어오게 맞춘다
                h = QFontMetrics(f).tightBoundingRect(name).height()
                if h > 24:
                    f.setPixelSize(max(11, 17 * 24 // h))
            cls._fonts[fam] = f, not ok
        return cls._fonts[fam]

    def paint(self, p, o, i):
        p.save()
        on = bool(o.state & (QStyle.State_Selected | QStyle.State_MouseOver))
        if on:
            p.fillRect(o.rect, QColor(theme.C["accent"]))
        name, fam = i.data(Qt.DisplayRole) or "", i.data(Qt.UserRole) or ""
        f, extra = self._font(fam, name)
        p.setFont(f)
        p.setPen(QColor("white") if on else QColor(theme.C["text"]))
        r = o.rect.adjusted(12, 0, -10, 0)
        if extra:
            s = QFont(fam)
            s.setPixelSize(17)
            p.setFont(s)
            p.drawText(QRect(r.right() - 92, r.top(), 92, r.height()), Qt.AlignRight | Qt.AlignVCenter, "Aa1")
            p.setFont(f)
            r = r.adjusted(0, 0, -98, 0)
        p.drawText(r, Qt.AlignVCenter | Qt.TextSingleLine, p.fontMetrics().elidedText(name, Qt.ElideRight, r.width()))
        p.restore()


class FontBox(QComboBox):
    """설치된 글꼴을 한글 이름으로, 그 글꼴 모양 그대로 보여 주고 입력해서 찾을 수 있는 목록."""
    picked = Signal(str)

    def __init__(self):
        super().__init__()
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setMaxVisibleItems(14)
        v = QListView()
        v.setUniformItemSizes(True)
        v.setMouseTracking(True)
        self.setView(v)
        self.row = _FontRow(self)
        self.setItemDelegate(self.row)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setToolTip("글꼴")
        self.setAccessibleName("글꼴")
        self._filled = False
        self.activated.connect(lambda i: self.picked.emit(self.itemData(i)) if self.itemData(i) else None)
        self.lineEdit().returnPressed.connect(self._typed)

    def fill(self):
        if self._filled:
            return
        self._filled = True
        names = sorted(((fonts.index.display(f), f) for f in {fonts.index.one(f) for f in fonts.index.families} if not QFontDatabase.isPrivateFamily(f)),
                       key=lambda v: (not "가" <= v[0][:1] <= "힣", v[0].lower()))
        model = QStandardItemModel(self)
        for shown, fam in names:
            it = QStandardItem(shown)
            it.setData(fam, Qt.UserRole)
            it.setToolTip(fam)
            model.appendRow(it)
        self.setModel(model)
        c = QCompleter(model, self)
        c.setFilterMode(Qt.MatchContains)
        c.setCaseSensitivity(Qt.CaseInsensitive)
        c.activated.connect(lambda t: self._typed())
        c.setMaxVisibleItems(10)
        c.popup().setItemDelegate(self.row)
        c.popup().setUniformItemSizes(True)
        c.popup().setMinimumWidth(_FontRow.W)
        self.setCompleter(c)

    def showPopup(self):
        self.fill()
        self.view().setMinimumWidth(_FontRow.W + 14)
        super().showPopup()

    def _typed(self):
        t = self.currentText().strip().lower()
        for i in range(self.count()):
            if t in (self.itemText(i).lower(), (self.itemData(i) or "").lower()):
                self.setCurrentIndex(i)
                self.picked.emit(self.itemData(i))
                return

    def show_font(self, fam):
        self.fill()
        self.blockSignals(True)
        i = self.findData(fonts.index.one(fam))
        self.setCurrentIndex(i)
        if i < 0:
            self.setEditText(fam)
        self.lineEdit().setCursorPosition(0)
        self.blockSignals(False)


def _toggle(ic, tip):
    b = QToolButton()
    b.setObjectName("tool")
    b.setCheckable(True)
    b.setProperty("iconName", ic)
    b.setProperty("iconPx", 19)
    b.setIcon(theme.icon(ic, size=19))
    b.setIconSize(QSize(19, 19))
    b.setToolTip(tip)
    b.setAccessibleName(tip)
    return b


class _Hint(ElidedLabel):
    """남는 자리가 있을 때만 보이는 안내 글."""
    least = 190

    def paintEvent(self, e):
        if self.width() > self.least:
            super().paintEvent(e)


class _Peek(_Hint):
    """고른 글이나 고치는 글상자의 내용을 한 줄로 보여 준다. 다 보이지 않으면 마우스를 올려 전체를 볼 수 있다."""
    least = 60
    mode = Qt.ElideRight

    def __init__(self):
        super().__init__("")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def show_words(self, text):
        t = " ".join(text.split())
        if t != self.text():
            self.setText(t)
            self.setToolTip(text.strip()[:700])


class Drop(QToolButton):
    """누르면 아래로 세부 설정이 펼쳐지는 단추."""

    def __init__(self, text, tip):
        super().__init__()
        self.setObjectName("drop")
        self.setText(text)
        self.setToolTip(tip)
        self.setFocusPolicy(Qt.TabFocus)
        self.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.setLayoutDirection(Qt.RightToLeft)         # 화살표를 글자 오른쪽에 둔다
        self.setProperty("iconName", "down")
        self.setProperty("iconPx", 13)
        self.setIcon(theme.icon("down", size=13))
        self.setIconSize(QSize(13, 13))
        self.box = Panel(self)
        self.grid = QGridLayout(self.box)
        self.grid.setContentsMargins(16, 14, 16, 16)
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(6)
        self.clicked.connect(self.box.popup)

    def pairs(self, r, *items):
        """이름표와 입력칸을 두 칸씩 나란히 놓는다."""
        for c, (t, w) in enumerate(items):
            self.grid.addWidget(label(t, "sub"), r, c)
            self.grid.addWidget(w, r + 1, c)
            w.setMinimumWidth(118)


class OptionBar(QFrame):
    char = Signal(str, object)          # 글자 서식 변경
    para = Signal(str, object)          # 문단 서식 변경
    boxed = Signal(str, object)         # 글상자 위치·크기·정렬
    style = Signal(str, object)         # 도형·주석 모양
    kind = Signal(str)                  # 형광펜 종류·도형 종류
    action = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("options")
        self.setFixedHeight(54)
        self.setMinimumWidth(0)
        self._nowheel, self._fitted = NoWheel(self), None
        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setLayout(row(self.stack))
        self.pages = {}
        for k in ("doc", "text", "shape", "image", "stamp", "redact", "table", "crop"):
            w = QWidget()
            w.setLayout(row(*getattr(self, "_" + k)(), spacing=7, margins=(16, 0, 14, 0)))
            for h in w.findChildren(ElidedLabel):   # 남는 자리는 안내 글이 가져간다
                w.layout().setStretchFactor(h, 1)
            self.pages[k] = w
            self.stack.addWidget(w)
        for w in self.findChildren(QComboBox):
            w.setFocusPolicy(Qt.StrongFocus)
            w.installEventFilter(self._nowheel)

    def show_page(self, k):
        self.stack.setCurrentWidget(self.pages[k])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def _fit(self):
        """창이 좁으면 글꼴 칸을 줄이고, 정렬 단추는 문단 메뉴 안으로 옮긴다. 아주 좁으면 굵기 목록도 숨긴다(굵게 단추는 남는다)."""
        key = (self.width(), self.geo.isHidden(), self.t_del.isHidden())
        if key == self._fitted:
            return
        self._fitted = key
        lay = self.pages["text"].layout()
        for align, tag, weight, font, room in ((True, True, 112, 210, 200), (True, True, 112, 150, 150), (False, True, 112, 170, 140), (False, False, 112, 130, 80), (False, False, 112, 90, 0),
                                              (False, False, 84, 90, 0), (False, False, 0, 110, 0), (False, False, 0, 80, 0)):
            self.al.setVisible(align)
            self.al2.setVisible(not align)
            self.lh_l.setVisible(tag)
            self.weight.setVisible(weight > 0)
            self.weight.setFixedWidth(weight or 112)
            self.size.setFixedWidth(92 if weight == 112 else 80)
            self.p["lh"].setFixedWidth(88 if weight == 112 else 78)
            self.font.setFixedWidth(font)
            lay.invalidate()
            if lay.minimumSize().width() + room <= self.width():        # 글 내용을 보여 줄 자리도 남긴다
                break

    def _act(self, text, key, name="", tip=""):
        b = QPushButton(text)
        b.setObjectName(name)
        b.setProperty("slim", True)
        b.setToolTip(tip)
        b.clicked.connect(lambda: self.action.emit(key))
        return b

    def _trash(self, tip):
        return button("trash", tip, lambda: self.action.emit("delete"), size=20)

    # ── 텍스트 ──
    def _text(self):
        self.font = FontBox()
        self.font.picked.connect(lambda f: self.char.emit("font", f))
        self.weight = QComboBox()
        self.weight.setFixedWidth(112)
        self.weight.setToolTip("글자 굵기")
        self.weight.setAccessibleName("글자 굵기")
        self.weight.activated.connect(lambda i: self.char.emit("w", self.weight.itemData(i)))
        self.size = Spin(1, 999, 11, 1, 1, " pt", "글자 크기", 92)
        self.size.edited.connect(lambda x: self.char.emit("z", x))
        self.color = ColorButton("#000000", "글자 색상")
        self.color.picked.connect(lambda c: self.char.emit("c", c))
        self.b = {k: _toggle(i, t) for k, i, t in (("bold", "bold", "굵게 (Ctrl+B)"), ("i", "italic", "기울임 (Ctrl+I)"), ("u", "underline", "밑줄 (Ctrl+U)"),
                                                   ("s", "strike", "취소선"), ("sup", "sup", "위 첨자"), ("sub", "sub", "아래 첨자"))}
        for k, b in self.b.items():
            b.clicked.connect(lambda on, k=k: self.char.emit(k, on))
        # 글자 세부
        more = Drop("글자", "자간·장평·투명도·첨자")
        self.ls = Spin(-20, 100, 0, .1, 2, " pt", "자간: 글자 사이 간격")
        self.hs = Spin(20, 400, 100, 5, 0, "%", "장평: 글자 가로 비율")
        self.alpha = Spin(5, 100, 100, 5, 0, "%", "글자 진함(투명도)")
        self.ls.edited.connect(lambda x: self.char.emit("ls", x))
        self.hs.edited.connect(lambda x: self.char.emit("hs", int(x)))
        self.alpha.edited.connect(lambda x: self.char.emit("a", x / 100))
        more.pairs(0, ("자간", self.ls), ("장평", self.hs))
        more.pairs(2, ("진함", self.alpha))
        more.grid.addWidget(label("첨자", "sub"), 2, 1)
        more.grid.addLayout(row(self.b["sup"], self.b["sub"], None, spacing=2), 3, 1)
        # 문단
        items = [("left", "al", "왼쪽 정렬"), ("center", "ac", "가운데 정렬"), ("right", "ar", "오른쪽 정렬"), ("justify", "aj", "양쪽 정렬")]
        self.al, self.al2 = Segment(items, 19), Segment(items, 19)
        self.al.setFixedWidth(184)
        for a in (self.al, self.al2):
            a.changed.connect(lambda k: self.para.emit("al", k))
        self.p = {"lh": Spin(.5, 10, 1.4, .1, 2, "배", "줄 간격(글자 크기의 배수)", 88), "before": Spin(-50, 500, 0, 1, 1, " pt", "문단 위 간격"),
                  "after": Spin(0, 500, 0, 1, 1, " pt", "문단 아래 간격"), "indent": Spin(-300, 300, 0, 1, 1, " pt", "첫 줄 들여쓰기(+), 내어쓰기(-)"),
                  "left": Spin(0, 500, 0, 1, 1, " pt", "문단 왼쪽 여백")}
        for k, s in self.p.items():
            s.edited.connect(lambda x, k=k: self.para.emit(k, x))
        self.lh_l = label("줄 간격", "sub")
        self.word = QComboBox()
        self.word.addItem("단어 단위", 1)
        self.word.addItem("글자 단위", 0)
        self.word.setToolTip("한글 줄 바꿈 기준")
        self.word.activated.connect(lambda i: self.boxed.emit("word", self.word.itemData(i)))
        self.val = Segment([("top", "vt", "위쪽 맞춤"), ("middle", "vm", "세로 가운데 맞춤"), ("bottom", "vb", "아래쪽 맞춤")], 19)
        self.val.changed.connect(lambda k: self.boxed.emit("valign", k))
        para = Drop("문단", "문단 간격·들여쓰기·줄 바꿈·세로 맞춤")
        para.grid.addWidget(self.al2, 0, 0, 1, 2)
        para.pairs(1, ("문단 위", self.p["before"]), ("문단 아래", self.p["after"]))
        para.pairs(3, ("첫 줄 들여쓰기", self.p["indent"]), ("왼쪽 여백", self.p["left"]))
        para.pairs(5, ("줄 바꿈", self.word), ("세로 맞춤", self.val))
        # 글상자
        self.geo = Drop("위치·크기", "글상자의 위치·크기·회전")
        self.g = {"x": Spin(-5000, 20000, 0, 1, 1, "", "왼쪽 위치(pt)"), "y": Spin(-5000, 20000, 0, 1, 1, "", "위쪽 위치(pt)"),
                  "w": Spin(4, 20000, 0, 5, 1, "", "너비(pt)"), "h": Spin(4, 20000, 0, 5, 1, "", "높이(pt)"), "angle": Spin(-180, 180, 0, 5, 1, "°", "회전 각도")}
        for k, s in self.g.items():
            s.edited.connect(lambda x, k=k: self.boxed.emit(k, x))
        self.geo.pairs(0, ("X", self.g["x"]), ("Y", self.g["y"]))
        self.geo.pairs(2, ("너비", self.g["w"]), ("높이", self.g["h"]))
        self.geo.pairs(4, ("회전", self.g["angle"]))
        self.t_del = self._trash("글상자 삭제")
        self.t_hint = _Hint("")
        self.t_hint.setObjectName("sub")
        self.t_hint.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.t_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.t_peek = _Peek()
        lay = (self.font, self.weight, self.size, self.color, *(self.b[k] for k in ("bold", "i", "u", "s")), more, _bar(), self.al, self.lh_l, self.p["lh"],
               para, _bar(), self.geo, self.t_del, 2, self.t_peek, self.t_hint)
        return lay

    def show_text(self, run, para, box=None, hint="", editing=True, words=""):
        self.show_page("text")
        self.t_peek.show_words(words)
        self.t_peek.setVisible(not hint)
        self.t_hint.setVisible(bool(hint))
        self.t_hint.setText(hint)
        self.t_hint.setToolTip(hint)
        fam = run["f"][0]
        self.font.show_font(fam)
        have = sorted({QFontDatabase.weight(fam, st) for st in QFontDatabase.styles(fam)} | {400, 700})
        self.weight.clear()
        names = dict(WEIGHTS)
        for w in have:
            near = min(names, key=lambda n: abs(n - w))
            if self.weight.findData(near) < 0:
                self.weight.addItem(names[near], near)
        self.weight.setCurrentIndex(self.weight.findData(min((self.weight.itemData(i) for i in range(self.weight.count())), key=lambda n: abs(n - run["w"]))))
        self.size.show_value(run["z"])
        self.color.set(run["c"])
        self.alpha.show_value(round(run["a"] * 100))
        self.ls.show_value(run["ls"])
        self.hs.show_value(run["hs"])
        for k, on in (("bold", run["w"] >= 600), ("i", run["i"]), ("u", run["u"]), ("s", run["s"]), ("sup", run["v"] > 0), ("sub", run["v"] < 0)):
            self.b[k].setChecked(bool(on))
        self.al.set(para["al"])
        self.al2.set(para["al"])
        for k, s in self.p.items():
            s.show_value(para[k])
        self.geo.setVisible(box is not None)
        self.val.setEnabled(box is not None)
        self.word.setEnabled(box is not None)
        self.t_del.setVisible(editing)
        self._fit()
        if box:
            self.val.set(box["valign"])
            self.word.setCurrentIndex(self.word.findData(int(box["word"])))
            for k, s in self.g.items():
                s.show_value(box[k])

    # ── 형광펜·도형 ──
    def _shape(self):
        self.s_title = label("도형", "head")
        self.marks = Segment([(k, k, n) for k, n in MARKUP.items()], 19)
        self.shapes = Segment([(k, k, n) for k, n in SHAPES.items()], 19)
        for s in (self.marks, self.shapes):
            s.setFixedWidth(46 * len(s.buttons))
            s.changed.connect(self.kind.emit)
        self.s_mark = Swatches(["#ffe45c", "#34c759", "#5ac8fa", "#ff9ecb", "#ffb340", "#ff3b30"], "색 직접 고르기", "color_mark", "#af52de")
        self.s_stroke = Swatches(["#ff3b30", "#0a7aff", "#34c759", "#000000", ""], "선 색 직접 고르기", "color_shape", "#af52de")
        self.s_fill = ColorButton("", "채우기 색상", none=True)
        self.s_mark.picked.connect(lambda c: self.style.emit("stroke", c))
        self.s_stroke.picked.connect(lambda c: self.style.emit("stroke", c))
        self.s_fill.picked.connect(lambda c: self.style.emit("fill", c))
        self.s_fill_l, self.s_wl, self.s_ol = (label(t, "sub") for t in ("채우기", "굵기", "불투명도"))
        self.s_width = Spin(.25, 60, 2, .5, 2, " pt", "선 굵기", 92)
        self.s_op = Spin(5, 100, 100, 5, 0, "%", "불투명도", 88)
        self.s_width.edited.connect(lambda x: self.style.emit("width", x))
        self.s_op.edited.connect(lambda x: self.style.emit("opacity", x / 100))
        self.s_del = self._trash("삭제")
        return (self.s_title, self.marks, self.shapes, _bar(), self.s_mark, self.s_stroke, self.s_fill_l, self.s_fill, 4, self.s_wl, self.s_width, 4,
                self.s_ol, self.s_op, self.s_del, None)

    def show_shape(self, kind, st, selected):
        """selected면 이미 그린 것을 고치는 중, 아니면 앞으로 그릴 것의 설정."""
        self.show_page("shape")
        closed, mark, pic = kind in ("rect", "ellipse", "polygon"), kind in (*MARKUP, "note"), kind in ("stamp", "freetext")
        self.s_title.setText(annots.NAMES.get(kind, "도형"))
        self.s_title.setVisible(selected)
        self.marks.setVisible(not selected and mark)
        self.shapes.setVisible(not selected and not mark)
        (self.marks if mark else self.shapes).set(kind)
        for w, on in ((self.s_mark, mark), (self.s_stroke, not mark and not pic), (self.s_fill, closed), (self.s_fill_l, closed),
                      (self.s_width, not mark and not pic), (self.s_wl, not mark and not pic), (self.s_del, selected)):
            w.setVisible(on)
        self.s_stroke.dots[-1].setVisible(closed)       # 선 없이 채우기만 하는 것은 닫힌 도형에서만
        (self.s_mark if mark else self.s_stroke).set(st["stroke"])
        self.s_fill.set(st["fill"])
        self.s_width.show_value(st["width"])
        self.s_op.show_value(st["opacity"] * 100)

    # ── 이미지 ──
    def _image(self):
        self.im = {"x": Spin(-5000, 20000, 0, 1, 1, "", "왼쪽 위치(pt)", 82), "y": Spin(-5000, 20000, 0, 1, 1, "", "위쪽 위치(pt)", 82),
                   "w": Spin(2, 20000, 0, 5, 1, "", "너비(pt)", 82), "h": Spin(2, 20000, 0, 5, 1, "", "높이(pt)", 82)}
        for k, s in self.im.items():
            s.edited.connect(lambda x, k=k: self.action.emit(f"img:{k}:{x}"))
        self.im_keep = QCheckBox("비율 유지")
        self.im_keep.setChecked(True)
        self.i_info = _Hint("")
        self.i_info.setObjectName("sub")
        self.i_info.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.i_info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        pos = [w for k, t in (("x", "X"), ("y", "Y"), ("w", "너비"), ("h", "높이")) for w in (label(t, "sub"), self.im[k])]
        return (label("이미지", "head"), *pos, self.im_keep, _bar(), self._act("교체…", "img_replace", tip="다른 이미지로 교체"), self._act("저장…", "img_save", tip="이미지 파일로 저장"),
                self._trash("이미지 삭제"), self.i_info)

    def show_image(self, rect, info):
        self.show_page("image")
        self.i_info.setText(info)
        for k, x in (("x", rect.x0), ("y", rect.y0), ("w", rect.width), ("h", rect.height)):
            self.im[k].show_value(x)

    # ── 도장 놓기 ──
    def _stamp(self):
        return label("서명·도장", "head"), label("문서에서 넣을 곳을 누르세요. 넣은 뒤에도 끌어서 옮기거나 크기를 바꿀 수 있습니다.", "sub"), None

    # ── 민감한 정보 ──
    def _redact(self):
        self.r_count = label("", "sub")
        self.r_box = QCheckBox("검게 칠하기")
        self.r_box.setToolTip("제거한 자리를 검은색으로 칠합니다")
        self.r_box.setChecked(True)
        self.r_meta = QCheckBox("문서 정보도 제거")
        self.r_meta.setToolTip("작성자 같은 문서 정보도 함께 제거합니다")
        self.r_meta.setChecked(True)
        self.r_go = self._act("표시한 곳 제거", "redact_apply", "primary", "글자와 이미지를 파일에서 실제로 없앱니다. 저장한 뒤에는 되살릴 수 없습니다")
        self.r_undo, self.r_clear = self._act("마지막 표시 취소", "redact_undo"), self._act("표시 모두 지우기", "redact_clear")
        return (label("민감한 정보 제거", "head"), self.r_count, _bar(), self._act("자동으로 찾기…", "redact_find"), self.r_undo, self.r_clear, _bar(), self.r_box, self.r_meta, self.r_go, None)

    def show_redact(self, marks):
        self.show_page("redact")
        n = sum(map(len, marks.values()))
        self.r_count.setText(f"{len(marks)}쪽에 {n}곳 표시" if n else "제거할 부분을 끌어서 표시하세요")
        for b in (self.r_go, self.r_undo, self.r_clear):
            b.setEnabled(n > 0)

    # ── 표 추출 ──
    def _table(self):
        self.b_hint = label("", "sub")
        self.b_all = self._act("이 쪽의 표 모두…", "table_page", tip="이 쪽에서 찾은 표를 한꺼번에 추출합니다")
        return (label("표 추출", "head"), self.b_hint, _bar(), self.b_all, self._act("모든 쪽의 표를 엑셀로…", "table_all", tip="문서 전체에서 선으로 그린 표를 찾아 표마다 시트 하나로 저장합니다"), None)

    def show_table(self, n):
        self.show_page("table")
        self.b_hint.setText(f"파란색으로 표시한 표를 누르거나, 표 부분을 끌어서 지정하세요 · 이 쪽에서 {n}개 찾음" if n else "표 부분을 끌어서 지정하세요")
        self.b_all.setEnabled(n > 0)

    # ── 자르기 ──
    def _crop(self):
        self.c_hint = label("", "sub")
        self.c_scope = QComboBox()
        self.c_scope.setFixedWidth(140)
        for t, k in (("이 페이지만", "one"), ("선택한 페이지", "sel"), ("모든 페이지", "all"), ("홀수 페이지", "odd"), ("짝수 페이지", "even")):
            self.c_scope.addItem(t, k)
        self.c_go = self._act("자르기 적용", "crop_apply", "primary")
        return label("페이지 자르기", "head"), self.c_hint, _bar(), self.c_scope, self.c_go, self._act("자른 페이지 되돌리기", "crop_reset"), None

    def show_crop(self, on):
        self.show_page("crop")
        self.c_hint.setText("테두리를 조절한 뒤 적용하세요" if on else "남길 영역을 문서에서 끌어서 지정하세요")
        self.c_go.setEnabled(on)

    # ── 고른 것이 없을 때 ──
    def _doc(self):
        self.d_info = label("", "sub")
        self.d_unlock = self._act("제한 풀기…", "unlock", tip="권한 암호로 제한 풀기")
        self.d_count, self.d_peek = label("", "sub"), _Peek()
        return self.d_info, self.d_unlock, self.d_count, 4, self.d_peek

    def show_doc(self, info, locked, words=""):
        """words는 끌어서 선택한 글. 선택한 동안에는 문서 정보 대신 보여 준다."""
        self.show_page("doc")
        self.d_info.setText(info)
        self.d_info.setVisible(not words)
        self.d_count.setVisible(bool(words))
        self.d_count.setText(f"선택한 글 {len(''.join(words.split())):,}자")
        self.d_peek.show_words(words)
        self.d_unlock.setVisible(locked)


def _bar():
    """설정 묶음 사이의 세로선."""
    r = rule(True)
    r.setFixedHeight(26)
    return r


def change_char(f, key, val):
    """서식 이름과 값을 글자 서식에 반영한다."""
    if key == "font":
        rest = [x for x in (f.fontFamilies() or []) if "(원본" not in x and x != val]
        f.setFontFamilies([val] + rest)
        f.clearProperty(tm.P_BASE)
    elif key == "w":
        f.setFontWeight(int(val))
        _rebase(f, int(val))
    elif key == "bold":
        f.setFontWeight(700 if val else 400)
        _rebase(f, 700 if val else 400)
    elif key == "z":
        f.setProperty(tm.P_SIZE, float(val))
    elif key == "i":
        f.setFontItalic(bool(val))
    elif key == "u":
        f.setFontUnderline(bool(val))
    elif key == "s":
        f.setFontStrikeOut(bool(val))
    elif key in ("sup", "sub"):
        f.setProperty(tm.P_SHIFT, (1 if key == "sup" else -1) if val else 0)
        f.clearProperty(tm.P_SCALE)
        f.clearProperty(tm.P_RAISE)
    elif key == "ls":
        f.setFontLetterSpacingType(QFont.AbsoluteSpacing)
        f.setFontLetterSpacing(val * tm.K)
    elif key == "hs":
        f.setFontStretch(int(val))
    elif key in ("c", "a"):
        c = f.foreground().color() if f.hasProperty(f.Property.ForegroundBrush) else QColor("black")
        n = QColor(val) if key == "c" else QColor(c)
        n.setAlphaF(c.alphaF() if key == "c" else val)
        f.setForeground(QBrush(n))


def _rebase(f, w):
    """대체 글꼴로 그린 글자는 본래 글꼴의 굵기도 함께 바꾼다."""
    b = f.property(tm.P_BASE)
    if b:
        n, _, i = b.rsplit("|", 2)
        f.setProperty(tm.P_BASE, f"{n}|{w}|{i}")


def change_run(r, key, val):
    if key == "font":
        r["f"] = [val] + [x for x in r["f"] if "(원본" not in x and x != val]
        r.pop("bf", None)
    elif key == "bold":
        r["w"] = 700 if val else 400
    elif key in ("sup", "sub"):
        r["v"] = (1 if key == "sup" else -1) if val else 0
        r.pop("vk", None)
    else:
        r[key] = int(val) if key in ("i", "u", "s", "w", "hs") else val


def change_para(f, key, val):
    from PySide6.QtGui import QTextBlockFormat
    assert isinstance(f, QTextBlockFormat)
    if key == "al":
        f.setAlignment(tm._AL[val])
    elif key == "lh":
        f.setProperty(tm.P_LH, float(val))
    else:
        {"before": f.setTopMargin, "after": f.setBottomMargin, "indent": f.setTextIndent, "left": f.setLeftMargin}[key](val * tm.K)


