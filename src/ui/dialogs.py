"""기능별 대화상자."""
import datetime
import os

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFrame, QGridLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMenu, QPushButton, QRadioButton, QSlider, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from core import marks, pages, search
from core.compress import PRESETS
from core.paths import data_file, settings

from . import theme
from .options import FontBox
from .colors import ColorButton
from .widgets import ElidedLabel, Segment, Sheet, Spin, ask, button, label, row

PDF = "PDF 문서 (*.pdf)"
IMAGES = "이미지 (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff)"


def size_text(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def _pw(hint):
    e = QLineEdit(placeholderText=hint)
    e.setEchoMode(QLineEdit.Password)
    a = e.addAction(theme.icon("eye", theme.C["sub"]), QLineEdit.TrailingPosition)
    a.setToolTip("암호 보기")
    a.triggered.connect(lambda: e.setEchoMode(QLineEdit.Normal if e.echoMode() == QLineEdit.Password else QLineEdit.Password))
    return e


class Password(Sheet):
    def __init__(self, parent, title, desc, wrong=False):
        super().__init__(parent, title, desc, ok="확인", width=540)
        self.pw = _pw("암호")
        self.body.addWidget(self.pw)
        self.pw.setFocus()
        if wrong:
            self.fail("암호가 맞지 않습니다. 다시 입력해 주세요.")

    @staticmethod
    def get(parent, title, desc, wrong=False):
        d = Password(parent, title, desc, wrong)
        return d.pw.text() if d.exec() else None


class Security(Sheet):
    def __init__(self, parent, session):
        super().__init__(parent, "암호 및 권한", "적용한 뒤 저장해야 파일에 반영됩니다. AES-256 방식으로 암호화합니다.", ok="적용", width=600)
        now = "이 문서는 암호화되어 있습니다." if session.encrypted else "이 문서에는 암호가 없습니다."
        self.body.addWidget(label(now, "sub"))
        self.use_open = QCheckBox("문서를 열 때 암호 요구")
        self.o1, self.o2 = _pw("열기 암호"), _pw("열기 암호 확인")
        self.body.addWidget(self.use_open)
        self.add(self.o1, self.o2, margins=(22, 0, 0, 0))
        self.use_perm = QCheckBox("인쇄·복사·편집 권한 제한")
        self.p1, self.p2 = _pw("권한 암호"), _pw("권한 암호 확인")
        self.body.addWidget(self.use_perm)
        self.add(self.p1, self.p2, margins=(22, 0, 0, 0))
        box = QWidget()
        g = QGridLayout(box)
        g.setContentsMargins(22, 0, 0, 0)
        self.perm = {}
        for i, (k, t) in enumerate((("print", "인쇄 허용"), ("copy", "복사·텍스트 추출 허용"), ("modify", "내용 편집 허용"), ("annotate", "주석 추가 허용"),
                                    ("form", "양식 입력 허용"), ("assemble", "페이지 구성 변경 허용"))):
            c = QCheckBox(t)
            c.setChecked(session.allowed(k) if not session.full_access or not session.encrypted else bool(session.doc.permissions & _bit(k)))
            self.perm[k] = c
            g.addWidget(c, i // 2, i % 2)
        self.body.addWidget(box)
        self.body.addWidget(label("권한 암호를 아는 사람만 제한을 풀 수 있습니다. 암호를 잊으면 복구할 수 없습니다.", "sub", True))
        for c, ws in ((self.use_open, (self.o1, self.o2)), (self.use_perm, (self.p1, self.p2, box))):
            for w in ws:
                w.setEnabled(False)
                c.toggled.connect(w.setEnabled)
        if session.encrypted:
            b = QPushButton("모든 암호와 제한 해제")
            b.setObjectName("danger")
            b.setAutoDefault(False)
            b.clicked.connect(lambda: self.done(2))
            self.foot.insertWidget(0, b)
        self.result_ = None

    def check(self):
        user = self.o1.text() if self.use_open.isChecked() else ""
        owner = self.p1.text() if self.use_perm.isChecked() else ""
        if not self.use_open.isChecked() and not self.use_perm.isChecked():
            return self.fail("설정할 항목을 하나 이상 선택해 주세요.")
        if self.use_open.isChecked() and not user or self.use_perm.isChecked() and not owner:
            return self.fail("암호를 입력해 주세요.")
        if self.use_open.isChecked() and user != self.o2.text() or self.use_perm.isChecked() and owner != self.p2.text():
            return self.fail("확인용 암호가 서로 다릅니다.")
        if user and user == owner:
            return self.fail("열기 암호와 권한 암호는 서로 달라야 제한이 적용됩니다.")
        self.result_ = (user, owner, {k: c.isChecked() for k, c in self.perm.items()} if owner else None)


def _bit(k):
    from core.session import PERMS
    return PERMS[k]


class PageScope(QWidget):
    """적용할 페이지 범위 고르기."""

    def __init__(self, total, current=0, selected=(), default="all"):
        super().__init__()
        self.total, self.current, self.selected = total, current, list(selected)
        lay = row(spacing=8)
        self.setLayout(lay)
        self.box = QComboBox()
        for t, k in (("모든 페이지", "all"), (f"현재 페이지 ({current + 1})", "cur"), (f"선택한 페이지 ({len(self.selected)}개)", "sel"), ("홀수 페이지", "odd"),
                     ("짝수 페이지", "even"), ("직접 입력", "range")):
            if k != "sel" or self.selected:
                self.box.addItem(t, k)
        self.text = QLineEdit(placeholderText="예: 1-3, 5, 8-")
        self.text.hide()
        self.box.currentIndexChanged.connect(lambda _: self.text.setVisible(self.box.currentData() == "range"))
        lay.addWidget(self.box, 1)
        lay.addWidget(self.text, 1)
        self.box.setCurrentIndex(max(0, self.box.findData(default)))

    def pages(self):
        n = self.total
        return {"all": lambda: list(range(n)), "cur": lambda: [self.current], "sel": lambda: self.selected, "odd": lambda: list(range(0, n, 2)),
                "even": lambda: list(range(1, n, 2)), "range": lambda: pages.flat_ranges(self.text.text(), n)}[self.box.currentData()]()


class Resize(Sheet):
    def __init__(self, parent, scope, w, h):
        super().__init__(parent, "페이지 크기 변경", ok="변경")
        self.scope = self.field("적용 범위", scope)
        self.kind = QComboBox()
        self.kind.addItems([*pages.SIZES, "직접 입력"])
        self.kind.setCurrentText("A4")
        self.field("크기", self.kind)
        self.land = Segment([("p", "세로", "세로 방향"), ("l", "가로", "가로 방향")], text=True)
        self.land.set("p" if h >= w else "l")
        self.field("방향", self.land)
        self.w, self.h = Spin(10, 5000, w * 25.4 / 72, 1, 1, " mm", "너비"), Spin(10, 5000, h * 25.4 / 72, 1, 1, " mm", "높이")
        self.field("너비 × 높이", row(self.w, self.h))
        self.fit = QCheckBox("내용을 새 크기에 맞춰 확대·축소")
        self.fit.setChecked(True)
        self.body.addWidget(self.fit)
        self.kind.currentTextChanged.connect(self._sync)
        self.land.changed.connect(self._sync)
        self._sync()

    def _sync(self, *_):
        s = pages.SIZES.get(self.kind.currentText())
        for x in (self.w, self.h):
            x.setEnabled(s is None)
        self.land.setEnabled(s is not None)
        if s:
            a, b = sorted(s)
            if self.land.value() == "l":
                a, b = b, a
            self.w.show_value(a * 25.4 / 72)
            self.h.show_value(b * 25.4 / 72)

    def check(self):
        self.pages = self.scope.pages()
        s = pages.SIZES.get(self.kind.currentText())
        self.size = (self.w.value() * 72 / 25.4, self.h.value() * 72 / 25.4)
        if s:
            a, b = sorted(s)
            self.size = (b, a) if self.land.value() == "l" else (a, b)


class Blank(Sheet):
    def __init__(self, parent, w, h):
        super().__init__(parent, "빈 페이지 삽입", ok="삽입", width=540)
        self.where = QComboBox()
        self.where.addItem("현재 페이지 뒤", 1)
        self.where.addItem("현재 페이지 앞", 0)
        self.where.addItem("맨 뒤", 9)
        self.field("위치", self.where)
        self.kind = QComboBox()
        self.kind.addItem("현재 페이지와 같은 크기", (w, h))
        for k, v in pages.SIZES.items():
            self.kind.addItem(k, v)
        self.field("크기", self.kind)
        self.n = self.field("장수", Spin(1, 200, 1, 1, 0, "장"))


class Split(Sheet):
    def __init__(self, parent, total):
        super().__init__(parent, "PDF 분할", f"전체 {total}페이지를 여러 파일로 나눕니다.", ok="분할", width=540)
        self.total = total
        self.r = {}
        self.n = Spin(1, total, min(10, total), 1, 0, "페이지씩")
        self.ranges = QLineEdit(placeholderText="예: 1-3, 4-10, 11-")
        for k, t, w in (("each", "모든 페이지를 한 장씩", None), ("every", "일정한 장수로 나누기", self.n), ("range", "범위를 지정해 나누기", self.ranges),
                        ("odd", "홀수 / 짝수 페이지로 나누기", None), ("toc", "목차(1단계)를 기준으로 나누기", None)):
            b = QRadioButton(t)
            self.r[k] = b
            self.add(b, None, w) if w else self.body.addWidget(b)
            if w:
                w.setFixedWidth(210)
                (w.valueChanged if isinstance(w, Spin) else w.textEdited).connect(lambda _=0, b=b: b.setChecked(True))
        self.r["every"].setChecked(True)
        self.toc = parent.s.doc.get_toc()
        self.r["toc"].setEnabled(sum(r[0] == 1 and r[2] > 0 for r in self.toc) > 1)

    def check(self):
        n, k = self.total, next(k for k, b in self.r.items() if b.isChecked())
        self.names = None
        if k == "each":
            self.groups = [[i] for i in range(n)]
        elif k == "every":
            s = int(self.n.value())
            self.groups = [list(range(i, min(i + s, n))) for i in range(0, n, s)]
        elif k == "range":
            self.groups = pages.parse_ranges(self.ranges.text(), n)
        elif k == "odd":
            if n < 2:
                return self.fail("두 페이지 이상이어야 나눌 수 있습니다.")
            self.groups, self.names = [list(range(0, n, 2)), list(range(1, n, 2))], ["홀수", "짝수"]
        else:
            import re
            tops = [(r[2] - 1, r[1]) for r in self.toc if r[0] == 1 and r[2] > 0]
            tops = sorted(dict(reversed(tops)).items())
            if tops[0][0] > 0:
                tops.insert(0, (0, "앞부분"))
            ends = [t[0] for t in tops[1:]] + [n]
            self.groups = [list(range(a, b)) for (a, _), b in zip(tops, ends)]
            self.names = [f"{i + 1:02d} " + re.sub(r'[\\/:*?"<>|\r\n\t]', " ", t)[:50].strip() for i, (_, t) in enumerate(tops)]


class _FileList(QListWidget):
    def __init__(self):
        super().__init__()
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setAcceptDrops(True)
        self.setMinimumHeight(210)
        self.exts = ()

    def add(self, files):
        for f in files:
            if f.lower().endswith(self.exts):
                it = QListWidgetItem(f"{os.path.basename(f)}   ({size_text(os.path.getsize(f))})")
                it.setData(Qt.UserRole, f)
                it.setToolTip(f)
                self.addItem(it)

    def files(self):
        return [self.item(i).data(Qt.UserRole) for i in range(self.count())]

    def dragEnterEvent(self, e):
        e.acceptProposedAction() if e.mimeData().hasUrls() else super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        e.acceptProposedAction() if e.mimeData().hasUrls() else super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasUrls():
            self.add([u.toLocalFile() for u in e.mimeData().urls()])
            e.acceptProposedAction()
        else:
            super().dropEvent(e)


class Files(Sheet):
    """병합할 PDF 또는 PDF로 만들 이미지 목록."""

    def __init__(self, parent, mode, start=()):
        merge = mode == "merge"
        super().__init__(parent, "PDF 병합" if merge else "이미지를 PDF로",
                         "파일을 끌어다 놓아 추가하고, 목록에서 끌어 순서를 바꾸세요." + (" 이미지 파일도 함께 넣을 수 있습니다." if merge else ""), ok="만들기", width=660)
        from core.session import IMAGE_EXT
        self.list = _FileList()
        self.list.exts = (".pdf", *IMAGE_EXT) if merge else IMAGE_EXT
        self.list.add(start)
        self.body.addWidget(self.list, 1)
        self.merge = merge
        add = QPushButton("파일 추가…")
        add.setAutoDefault(False)
        add.clicked.connect(self._add)
        self.add(add, None, button("up", "위로", lambda: self._move(-1)), button("down", "아래로", lambda: self._move(1)),
                 button("trash", "목록에서 빼기", self._del))
        self.size = QComboBox()
        self.size.addItem("이미지 크기에 맞춤", None)
        for k in ("A4", "A3", "Letter"):
            self.size.addItem(k, pages.SIZES[k])
        self.margin = Spin(0, 100, 0, 5, 0, " mm", "여백")
        if not merge:
            self.field("페이지 크기", self.size)
            self.field("여백", self.margin)

    def _add(self):
        f, _ = QFileDialog.getOpenFileNames(self, "파일 추가", settings.get("dir", ""), f"PDF·이미지 (*{' *'.join(self.list.exts)})" if self.merge else IMAGES)
        self.list.add(f)

    def _move(self, d):
        r = self.list.currentRow()
        if 0 <= r + d < self.list.count() and r >= 0:
            it = self.list.takeItem(r)
            self.list.insertItem(r + d, it)
            self.list.setCurrentRow(r + d)

    def _del(self):
        for i in self.list.selectedItems():
            self.list.takeItem(self.list.row(i))

    def check(self):
        if not self.list.count():
            return self.fail("파일을 추가해 주세요.")


class Compress(Sheet):
    def __init__(self, parent, size):
        super().__init__(parent, "PDF 용량 줄이기", f"지금 용량은 {size_text(size)}입니다. 압축 결과를 확인한 뒤 저장할 수 있습니다.", ok="압축", width=540)
        self.level = Segment([("low", "낮음", "화질 우선"), ("normal", "보통", "권장"), ("high", "높음", "용량 우선")], text=True)
        self.level.changed.connect(self._preset)
        self.field("압축률", self.level)
        self.dpi = self.field("이미지 해상도", Spin(36, 600, 150, 10, 0, " DPI"))
        self.q = QSlider(Qt.Horizontal)
        self.q.setRange(10, 100)
        self.qv = label("")
        self.qv.setFixedWidth(34)
        self.q.valueChanged.connect(lambda v: self.qv.setText(f"{v}%"))
        self.field("이미지 품질", row(self.q, self.qv))
        self.dpi.edited.connect(lambda _: self.level.set(None))
        self.q.sliderMoved.connect(lambda _: self.level.set(None))
        self.c = {}
        for k, t in (("images", "이미지 다시 압축"), ("metadata", "불필요한 메타데이터·미리보기 제거"), ("dedupe", "중복된 리소스 합치기"), ("fonts", "글꼴에서 쓰지 않는 글자 제거")):
            self.c[k] = QCheckBox(t)
            self.c[k].setChecked(True)
            self.body.addWidget(self.c[k])
        self.level.set("normal")
        self._preset("normal")

    def _preset(self, k):
        self.dpi.show_value(PRESETS[k]["dpi"])
        self.q.setValue(PRESETS[k]["quality"])

    def options(self):
        return {"dpi": int(self.dpi.value()), "quality": self.q.value(), **{k: c.isChecked() for k, c in self.c.items()}}


class Compressed(Sheet):
    def __init__(self, parent, r):
        super().__init__(parent, "압축 결과", ok="다른 이름으로 저장…", width=540, cancel="닫기")
        b, a = r["before"], r["after"]
        for t, n in (("압축 전", b), ("압축 후", a)):
            bar = QLabel()
            pm = QPixmap(QSize(220, 10))
            pm.fill(QColor(theme.C["press"]))
            p = QPainter(pm)
            p.fillRect(QRectF(0, 0, max(3, 220 * n / max(b, 1)), 10), QColor(theme.C["accent" if n == a else "sub"]))
            p.end()
            bar.setPixmap(pm)
            self.field(t, row(bar, label(size_text(n)), None), 60)
        self.body.addWidget(label(f"{(1 - a / b) * 100:.1f}% 줄었습니다." if not r["kept"] else "이미 최적화된 문서라 더 줄지 않았습니다. 원본 용량을 그대로 유지합니다.", "head", True))
        if r["kept"]:
            self.ok.hide()
        else:
            u = QPushButton("현재 문서에 적용")
            u.clicked.connect(lambda: self.done(2))
            self.foot.insertWidget(self.foot.count() - 1, u)


FORMATS = [("jpg", "JPG 이미지"), ("png", "PNG 이미지"), ("webp", "WebP 이미지"), ("docx", "Word 문서 (DOCX)"), ("pptx", "PowerPoint (PPTX)"), ("xlsx", "Excel (XLSX)"),
           ("txt", "텍스트 (TXT)"), ("html", "웹 페이지 (HTML)")]


class Convert(Sheet):
    def __init__(self, parent, scope, fmt=None):
        super().__init__(parent, "PDF 변환", ok="변환", width=540)
        self.fmt = QComboBox()
        for k, t in FORMATS:
            self.fmt.addItem(t, k)
        self.field("형식", self.fmt)
        self.scope = self.field("페이지", scope)
        self.dpi = Spin(36, 1200, 150, 50, 0, " DPI")
        self.q = Spin(10, 100, 90, 5, 0, "%")
        self.im = QWidget()
        g = row(label("해상도"), self.dpi, 12, label("품질"), self.q, None)
        self.im.setLayout(g)
        self.body.addWidget(self.im)
        self.note = label("", "sub", True)
        self.body.addWidget(self.note)
        self.fmt.currentIndexChanged.connect(self._sync)
        self.fmt.setCurrentIndex(max(0, self.fmt.findData(fmt)))
        self._sync()

    def _sync(self, *_):
        f = self.fmt.currentData()
        self.im.setVisible(f in ("jpg", "png", "webp"))
        self.q.setEnabled(f != "png")
        self.note.setText({"docx": "글자·서식·표·이미지를 편집할 수 있는 형태로 옮깁니다. 복잡한 배치는 조금 달라질 수 있습니다.",
                           "pptx": "페이지마다 슬라이드 한 장으로 만들고 글자는 편집 가능한 글상자로 옮깁니다.",
                           "xlsx": "표는 셀로, 표가 아닌 글은 위치에 맞춰 옮깁니다. 페이지마다 시트가 하나씩 생깁니다.",
                           "txt": "글자만 저장합니다.", "html": "원래 배치를 유지한 웹 페이지로 저장합니다."}.get(f, "페이지마다 이미지 파일을 하나씩 만듭니다."))

    def check(self):
        self.pages = self.scope.pages()


class Ocr(Sheet):
    def __init__(self, parent, scope):
        super().__init__(parent, "글자 인식 (OCR)", "스캔한 문서나 이미지 속 글자를 읽습니다. 인터넷 없이 이 PC에서만 처리합니다.", ok="인식 시작", width=540)
        self.scope = self.field("페이지", scope)
        self.lang = QComboBox()
        self.lang.addItem("한국어 + 영어 (빠름)", "ko")
        self.lang.addItem("다국어 (한·영·중·일·유럽어)", "multi")
        self.field("언어", self.lang)
        self.skip = QCheckBox("이미 글자가 있는 페이지는 건너뛰기")
        self.skip.setChecked(True)
        self.body.addWidget(self.skip)
        self.layer = QRadioButton("검색·복사할 수 있게 만들기 (모양은 원본 그대로)")
        self.edit = QRadioButton("편집할 수 있는 텍스트로 바꾸기")
        self.layer.setChecked(True)
        self.body.addWidget(self.layer)
        self.body.addWidget(self.edit)
        self.body.addWidget(label("편집용으로 바꾸면 인식한 글자를 새 글상자로 다시 쓰고, 원래 글자 이미지는 배경색으로 덮습니다.", "sub", True))

    def check(self):
        self.pages = self.scope.pages()


class Watermark(Sheet):
    def __init__(self, parent, scope, page_image, page_size):
        super().__init__(parent, "워터마크", ok="넣기", width=800)
        self.base, self.psize = page_image, page_size
        self.kind = Segment([("text", "텍스트", "글자 워터마크"), ("image", "이미지", "이미지 워터마크")], text=True)
        self.kind.set("text")
        left = QWidget()
        left.setFixedWidth(410)
        g = QGridLayout(left)
        g.setContentsMargins(0, 0, 0, 0)
        g.setVerticalSpacing(9)
        self.text = QLineEdit("대외비")
        self.font = FontBox()
        self.font.show_font("Malgun Gothic" if "Malgun Gothic" in _families() else next(iter(sorted(_families()))))
        self.size = Spin(6, 500, 80, 4, 0, " pt", "글자 크기")
        self.color = ColorButton("#d9342b", "글자 색상")
        self.data = None
        self.pick = QPushButton("이미지 선택…")
        self.pick.clicked.connect(self._pick)
        self.scale = Spin(3, 100, 40, 5, 0, "%", "페이지 너비 대비 크기")
        self.alpha = Spin(3, 100, 20, 5, 0, "%", "불투명도")
        self.angle = Spin(-180, 180, -45, 15, 0, "°", "회전 각도")
        self.pos = QComboBox()
        for t, k in (("가운데", "center"), ("왼쪽 위", "top-left"), ("위", "top"), ("오른쪽 위", "top-right"), ("왼쪽", "left"), ("오른쪽", "right"),
                     ("왼쪽 아래", "bottom-left"), ("아래", "bottom"), ("오른쪽 아래", "bottom-right"), ("바둑판 반복", "tile")):
            self.pos.addItem(t, k)
        self.dx, self.dy = Spin(-2000, 2000, 0, 5, 0, " pt", "가로 이동"), Spin(-2000, 2000, 0, 5, 0, " pt", "세로 이동")
        self.under = QCheckBox("내용 뒤에 넣기")
        self.scope = scope
        rows = [("종류", self.kind), ("내용", self.text), ("글꼴", self.font), ("크기·색상", row(self.size, self.color, None)), ("이미지", self.pick), ("크기", self.scale),
                ("불투명도", self.alpha), ("회전", self.angle), ("위치", self.pos), ("이동", row(self.dx, self.dy)), ("", self.under), ("적용 범위", scope)]
        self.rows = {}
        for i, (t, w) in enumerate(rows):
            lb = label(t)
            g.addWidget(lb, i, 0)
            g.addWidget(w, i, 1) if isinstance(w, QWidget) else g.addLayout(w, i, 1)
            self.rows[t] = (lb, w)
        g.setColumnStretch(1, 1)
        g.setRowStretch(len(rows), 1)
        self.view = QLabel()
        self.view.setFixedSize(280, 390)
        self.view.setAlignment(Qt.AlignCenter)
        self.add(left, 14, self.view)
        self.kind.changed.connect(self._sync)
        self.text.textChanged.connect(self.draw)
        self.font.picked.connect(self.draw)
        self.color.picked.connect(self.draw)
        self.pos.currentIndexChanged.connect(self.draw)
        for s in (self.size, self.scale, self.alpha, self.angle, self.dx, self.dy):
            s.valueChanged.connect(self.draw)
        self._sync()

    def _sync(self, *_):
        t = self.kind.value() == "text"
        for k, on in (("내용", t), ("글꼴", t), ("이미지", not t), ("크기", not t)):
            for w in self.rows[k]:
                w.setVisible(on)
        self.rows["크기·색상"][0].setVisible(t)
        self.size.setVisible(t)
        self.color.setVisible(t)
        self.draw()

    def _pick(self):
        f, _ = QFileDialog.getOpenFileName(self, "워터마크 이미지", settings.get("dir", ""), IMAGES)
        if f:
            with open(f, "rb") as h:
                self.data = h.read()
            self.pick.setText(os.path.basename(f))
            self.draw()

    def options(self):
        o = {"kind": self.kind.value(), "alpha": self.alpha.value() / 100, "angle": self.angle.value(), "dx": self.dx.value(), "dy": self.dy.value(),
             "tile": self.pos.currentData() == "tile", "pos": "center" if self.pos.currentData() == "tile" else self.pos.currentData(),
             "under": self.under.isChecked()}
        if o["kind"] == "text":
            o.update(text=self.text.text().strip(), font=self.font.itemData(self.font.currentIndex()) or "Malgun Gothic", size=self.size.value(),
                     color=self.color.color or "#000000")
        else:
            o.update(image=self.data, scale=self.scale.value() / 100)
        return o

    def draw(self, *_):
        """실제 적용과 같은 계산으로 미리 보여 준다."""
        import math

        from PySide6.QtGui import QFont, QFontMetricsF
        o = self.options()
        w, h = self.psize
        k = min(280 / w, 390 / h)
        pm = QPixmap(int(w * k), int(h * k))
        pm.fill(Qt.white)
        p = QPainter(pm)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.drawPixmap(pm.rect(), self.base)
        p.scale(k, k)
        p.setOpacity(o["alpha"])
        img = f = None
        if o["kind"] == "text" and o["text"]:
            f = QFont(o["font"])
            f.setPixelSize(int(o["size"]))
            f.setBold(True)
            bw, bh = QFontMetricsF(f).horizontalAdvance(o["text"]), o["size"] * 1.14
        elif o["kind"] == "image" and o["image"]:
            img = QImage.fromData(o["image"])
            bw = w * o["scale"]
            bh = bw * img.height() / max(1, img.width())
        if f or img:
            a = math.radians(o["angle"])
            fw, fh = abs(bw * math.cos(a)) + abs(bh * math.sin(a)), abs(bw * math.sin(a)) + abs(bh * math.cos(a))
            for cx, cy in marks._centers(w, h, fw, fh, o["pos"], o["dx"], o["dy"], o["tile"]):
                p.save()
                p.translate(cx, cy)
                p.rotate(o["angle"])
                r = QRectF(-bw / 2, -bh / 2, bw, bh)
                if f:
                    p.setFont(f)
                    p.setPen(QColor(o["color"]))
                    p.drawText(r, Qt.AlignCenter | Qt.TextDontClip, o["text"])
                else:
                    p.drawImage(r, img)
                p.restore()
        p.resetTransform()
        p.setOpacity(1)
        p.setPen(QColor(theme.C["line"]))
        p.drawRect(pm.rect().adjusted(0, 0, -1, -1))
        p.end()
        self.view.setPixmap(pm)

    def check(self):
        self.pages = self.scope.pages()
        o = self.options()
        if o["kind"] == "text" and not o["text"]:
            return self.fail("워터마크 글자를 입력해 주세요.")
        if o["kind"] == "image" and not o["image"]:
            return self.fail("이미지를 선택해 주세요.")


def _families():
    from core.fonts import index
    return index.families


# ── 서명 ──
class SignPad(QWidget):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.setFixedHeight(190)
        self.setAttribute(Qt.WA_AcceptTouchEvents)
        self.setCursor(Qt.CrossCursor)
        self.strokes, self.color, self.width_ = [], "#111111", 3.0

    def _add(self, p, pressure=1.0, start=False):
        q = (p.x(), p.y(), .55 + .9 * pressure if pressure < 1 else 1.0)
        if start:
            self.strokes.append([q])
        elif self.strokes:
            self.strokes[-1].append(q)
        self.update()

    def mousePressEvent(self, e):
        self._add(e.position(), 1.0, True)

    def mouseMoveEvent(self, e):
        self._add(e.position())

    def mouseReleaseEvent(self, e):
        self.changed.emit()

    def tabletEvent(self, e):
        t = e.type()
        if t in (e.Type.TabletPress, e.Type.TabletMove) and (t == e.Type.TabletPress or e.pressure() > 0):
            self._add(e.position(), min(e.pressure(), .99), t == e.Type.TabletPress)
        elif t == e.Type.TabletRelease:
            self.changed.emit()
        e.accept()

    def clear(self):
        self.strokes = []
        self.update()
        self.changed.emit()

    def undo(self):
        if self.strokes:
            self.strokes.pop()
            self.update()
            self.changed.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(theme.C["line"]), 1))
        p.setBrush(QColor("white"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 9, 9)
        p.setPen(QPen(QColor("#d0d0d5"), 1, Qt.DashLine))
        p.drawLine(QPointF(24, 142), QPointF(self.width() - 24, 142))
        if not self.strokes:
            p.setPen(QColor("#9a9aa0"))
            p.drawText(self.rect(), Qt.AlignCenter, "여기에 마우스, 펜, 손가락으로 서명하세요")
        marks.paint_strokes(p, self.strokes, self.color, self.width_)


def sign_dir():
    d = data_file("signs")
    d.mkdir(exist_ok=True)
    return d


class Signature(Sheet):
    """서명 그리기·불러오기·도장 만들기와 보관함."""

    def __init__(self, parent):
        super().__init__(parent, "서명과 도장", "넣은 서명은 문서에 표시되는 이미지이며, 인증서를 쓰는 디지털 서명과는 다릅니다.", ok="문서에 넣기", width=660)
        self.data, self.label = None, "서명"
        self.tab = Segment([("draw", "그리기", "직접 그리기"), ("image", "이미지", "서명 이미지 불러오기"), ("seal", "도장", "이름으로 도장 만들기"), ("saved", "보관함", "저장한 서명")], text=True)
        self.tab.changed.connect(self._show)
        self.body.addWidget(self.tab)
        self.parts = {}
        # 그리기
        self.pad = SignPad()
        self.col = ColorButton("#111111", "펜 색상")
        self.wid = Spin(1, 12, 3, .5, 1, " px", "펜 굵기")
        self.col.picked.connect(lambda c: (setattr(self.pad, "color", c or "#111111"), self.pad.update()))
        self.wid.edited.connect(lambda v: (setattr(self.pad, "width_", v), self.pad.update()))
        u, c = QPushButton("한 획 취소"), QPushButton("지우기")
        for b, f in ((u, self.pad.undo), (c, self.pad.clear)):
            b.setAutoDefault(False)
            b.clicked.connect(f)
        self._part("draw", self.pad, row(self.col, self.wid, None, u, c))
        # 이미지
        self.img = QLabel("서명 이미지 파일을 선택하세요.\n흰 배경은 자동으로 투명하게 만듭니다.")
        self.img.setAlignment(Qt.AlignCenter)
        self.img.setFixedHeight(190)
        self.img.setObjectName("card")
        self.trans = QCheckBox("흰 배경 제거")
        self.trans.setChecked(True)
        self.trans.toggled.connect(lambda _: self._load())
        p = QPushButton("파일 선택…")
        p.setAutoDefault(False)
        p.clicked.connect(self._pick)
        self.raw = None
        self._part("image", self.img, row(self.trans, None, p))
        # 도장
        self.seal = QLabel()
        self.seal.setAlignment(Qt.AlignCenter)
        self.seal.setFixedHeight(150)
        self.name = QLineEdit(placeholderText="이름 또는 문구 (예: 홍길동인)")
        self.shape = Segment([("round", "원형", "원형 도장"), ("square", "사각형", "사각 도장")], text=True)
        self.shape.set("round")
        self.scol = ColorButton("#d5281e", "도장 색상")
        self.name.textChanged.connect(self._seal)
        self.shape.changed.connect(self._seal)
        self.scol.picked.connect(self._seal)
        self._part("seal", self.seal, row(self.name, self.shape, self.scol))
        # 보관함
        self.saved = QListWidget()
        self.saved.setViewMode(QListWidget.IconMode)
        self.saved.setIconSize(QSize(140, 80))
        self.saved.setGridSize(QSize(160, 100))
        self.saved.setMovement(QListWidget.Static)
        self.saved.setResizeMode(QListWidget.Adjust)
        self.saved.setFixedHeight(190)
        self.saved.itemDoubleClicked.connect(lambda _: self._try())
        d = QPushButton("선택 항목 삭제")
        d.setAutoDefault(False)
        d.clicked.connect(self._del)
        self._part("saved", self.saved, row(None, d))
        self.keep = QCheckBox("보관함에 저장해 다음에 다시 쓰기")
        self.keep.setChecked(True)
        self.body.addWidget(self.keep)
        self._fill()
        first = "saved" if self.saved.count() else "draw"
        self.tab.set(first)
        self._show(first)

    def _part(self, k, w, r):
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.addWidget(w)
        v.addLayout(r)
        self.parts[k] = box
        self.body.addWidget(box)

    def _show(self, k):
        for n, w in self.parts.items():
            w.setVisible(n == k)
        self.keep.setVisible(k != "saved")
        if k == "seal":
            self._seal()
        self.adjustSize()

    def _fill(self):
        self.saved.clear()
        for f in sorted(sign_dir().glob("*.png"), key=lambda f: -f.stat().st_mtime):
            it = QListWidgetItem()
            pm = QPixmap(QSize(280, 160))
            pm.fill(Qt.white)
            src = QPixmap(str(f)).scaled(256, 140, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p = QPainter(pm)
            p.drawPixmap((280 - src.width()) // 2, (160 - src.height()) // 2, src)
            p.end()
            it.setIcon(pm)
            it.setData(Qt.UserRole, str(f))
            self.saved.addItem(it)

    def _del(self):
        it = self.saved.currentItem()
        if it and ask(self, "서명 삭제", "보관함에서 이 서명을 삭제할까요?", "삭제", danger=True):
            os.remove(it.data(Qt.UserRole))
            self._fill()

    def _pick(self):
        f, _ = QFileDialog.getOpenFileName(self, "서명 이미지", settings.get("dir", ""), IMAGES)
        if f:
            with open(f, "rb") as h:
                self.raw = h.read()
            self._load()

    def _load(self):
        if self.raw:
            self.cut = marks.clear_background(self.raw) if self.trans.isChecked() else self.raw
            pm = QPixmap()
            pm.loadFromData(self.cut)
            self.img.setPixmap(pm.scaled(480, 180, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _seal(self, *_):
        fam = next((f for f in ("Gungsuh", "궁서", "Batang", "바탕") if f in _families()), "Malgun Gothic")
        self.sdata = marks.make_seal(self.name.text(), self.shape.value(), self.scol.color or "#d5281e", fam)
        pm = QPixmap()
        pm.loadFromData(self.sdata)
        self.seal.setPixmap(pm.scaled(140, 140, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def check(self):
        k = self.tab.value()
        if k == "draw":
            if not self.pad.strokes:
                return self.fail("서명을 그려 주세요.")
            self.data, self.label, self.w = marks.strokes_image(self.pad.strokes, self.pad.color, self.pad.width_), "서명", 150
        elif k == "image":
            if not self.raw:
                return self.fail("이미지를 선택해 주세요.")
            self.data, self.label, self.w = _to_png(self.cut), "서명", 150
        elif k == "seal":
            if not self.name.text().strip():
                return self.fail("도장에 넣을 이름을 입력해 주세요.")
            self.data, self.label, self.w = self.sdata, "도장", 52
        else:
            it = self.saved.currentItem()
            if not it:
                return self.fail("보관함에서 서명을 골라 주세요.")
            f = it.data(Qt.UserRole)
            with open(f, "rb") as h:
                self.data = h.read()
            seal = os.path.basename(f).startswith("seal")
            self.label, self.w = ("도장", 52) if seal else ("서명", 150)
            return
        if self.keep.isChecked():
            pre = "seal" if k == "seal" else "sign"
            with open(sign_dir() / f"{pre}_{datetime.datetime.now():%Y%m%d%H%M%S}.png", "wb") as h:
                h.write(self.data)


def _to_png(data):
    im = QImage.fromData(data)
    return data if data[:4] == b"\x89PNG" else marks.png_bytes(im)


class FindSensitive(Sheet):
    """개인정보 자동 찾기 결과를 확인하고 표시한다."""

    def __init__(self, parent, doc, scope):
        super().__init__(parent, "민감한 정보 찾기", "찾을 종류를 고르면 결과를 보여 줍니다. 제거할 항목만 체크해 표시하세요.", ok="체크한 항목 표시", width=660)
        self.doc = doc
        g = QGridLayout()
        self.c = {}
        for i, k in enumerate(search.PATTERNS):
            self.c[k] = QCheckBox(k)
            g.addWidget(self.c[k], i // 4, i % 4)
        self.body.addLayout(g)
        self.word = QLineEdit(placeholderText="직접 찾을 단어 (쉼표로 여러 개, 예: 홍길동, 서울시)")
        self.word.returnPressed.connect(self.scan)
        self.scope = scope
        b = QPushButton("찾기")
        b.setAutoDefault(False)
        b.clicked.connect(self.scan)
        self.add(self.word)
        self.add(label("범위"), scope, b)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["내용", "종류", "페이지"])
        self.tree.setMinimumHeight(230)
        self.tree.setRootIsDecorated(False)
        self.tree.setColumnWidth(0, 330)
        self.tree.setColumnWidth(1, 120)
        self.body.addWidget(self.tree, 1)
        self.n = label("", "sub")
        self.body.addWidget(self.n)
        self.hits = []

    def scan(self):
        self.fail("")
        try:
            todo = self.scope.pages()
        except ValueError as e:
            return self.fail(str(e))
        kinds = [k for k, c in self.c.items() if c.isChecked()]
        words = [w.strip() for w in self.word.text().split(",") if w.strip()]
        if not kinds and not words:
            return self.fail("찾을 종류를 체크하거나 단어를 입력해 주세요.")
        self.hits = []
        self.tree.clear()
        self.setCursor(Qt.WaitCursor)
        for p in todo:
            pg = self.doc[p]
            self.hits += search.find_sensitive(pg, kinds) if kinds else []
            for w in words:
                self.hits += search.find(pg, search.build_pattern(w), "직접 입력")
        for h in self.hits:
            it = QTreeWidgetItem([h.text, h.kind, str(h.page + 1)])
            it.setToolTip(0, h.context)
            it.setCheckState(0, Qt.Checked)
            self.tree.addTopLevelItem(it)
        self.unsetCursor()
        self.n.setText(f"{len(self.hits)}개를 찾았습니다." if self.hits else "찾은 내용이 없습니다. 스캔한 문서라면 먼저 글자 인식(OCR)을 실행해 주세요.")

    def check(self):
        self.chosen = [h for i, h in enumerate(self.hits) if self.tree.topLevelItem(i).checkState(0) == Qt.Checked]
        if not self.chosen:
            return self.fail("찾기를 누른 뒤 표시할 항목을 체크해 주세요.")


class PickPage(Sheet):
    """다른 PDF에서 가져올 페이지 고르기."""

    def __init__(self, parent, title, name, total, single=False):
        super().__init__(parent, title, f"'{name}' · 전체 {total}페이지", ok="가져오기", width=540)
        self.total, self.single = total, single
        self.r = QLineEdit("1" if single else f"1-{total}")
        self.field("페이지 번호" if single else "페이지 범위", self.r)

    def check(self):
        self.pages = pages.flat_ranges(self.r.text(), self.total)
        if self.single and len(self.pages) != 1:
            return self.fail("페이지 번호를 하나만 입력해 주세요.")


class ComparePick(Sheet):
    """비교할 PDF 두 개를 고른다."""

    def __init__(self, parent, opened, first=None):
        super().__init__(parent, "문서 비교", "PDF 두 개를 골라 바뀐 글자, 이미지, 모양을 나란히 비교합니다. 파일을 칸에 끌어다 놓아도 됩니다.", ok="비교하기", width=800)
        self.a, self.b = _Slot("기준 문서", opened), _Slot("비교할 문서", opened)
        sw = button("swap", "두 문서 자리 바꾸기", self._swap)
        self.add(self.a, sw, self.b, spacing=10)
        for s in (self.a, self.b):
            s.many.connect(self._many)
            s.changed.connect(self._sync)
        if first:
            self.a.set(first)
        self._sync()

    def _many(self, files):
        """두 개를 한꺼번에 놓으면 양쪽을 채우고, 그보다 많으면 받지 않는다."""
        if len(files) > 2:
            self.fail("한 번에 두 개까지만 비교할 수 있습니다.")
            return
        self.fail("")
        self.a.set(files[0])
        self.b.set(files[1])

    def _swap(self):
        a, b = self.a.file, self.b.file
        self.a.set(b)
        self.b.set(a)

    def _sync(self):
        self.ok.setEnabled(bool(self.a.file and self.b.file))

    def check(self):
        if self.a.file == self.b.file:
            return self.fail("서로 다른 문서 두 개를 골라 주세요.")


class _Slot(QFrame):
    """파일 하나를 담는 칸. 열려 있는 문서는 저장하지 않은 내용까지 비교한다."""
    changed = Signal()
    many = Signal(list)

    def __init__(self, title, opened):
        super().__init__()
        self.setObjectName("slot")
        self.setAcceptDrops(True)
        self.setMinimumSize(270, 200)
        self.opened, self.file = opened, None
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 16, 16, 16)
        v.setSpacing(8)
        v.addWidget(label(title, "head"))
        v.addStretch(1)
        self.ic = QLabel()
        self.ic.setAlignment(Qt.AlignCenter)
        self.name = ElidedLabel("")
        self.name.setAlignment(Qt.AlignCenter)
        self.info = label("", "sub")
        self.info.setAlignment(Qt.AlignCenter)
        v.addWidget(self.ic)
        v.addWidget(self.name)
        v.addWidget(self.info)
        v.addStretch(1)
        pick = QPushButton("파일 선택…")
        pick.setAutoDefault(False)
        pick.clicked.connect(self._pick)
        r = row(pick, spacing=8)
        if opened:
            o = QPushButton("열린 문서")
            o.setAutoDefault(False)
            m = QMenu(o)
            for key, n in opened.items():
                m.addAction(n, lambda k=key: self.set(k))
            o.setMenu(m)
            r.addWidget(o)
        v.addLayout(r)
        self.set(None)

    def set(self, f):
        self.file = f
        on = bool(f)
        self.setProperty("filled", on)
        self.style().unpolish(self)
        self.style().polish(self)
        self.ic.setPixmap(theme.pixmap("pages", theme.C["accent" if on else "sub"], 42))
        if on and f in self.opened:
            self.name.setText(self.opened[f])
            self.info.setText("열려 있는 문서")
        elif on:
            self.name.setText(os.path.basename(f))
            self.info.setText(size_text(os.path.getsize(f)))
        else:
            self.name.setText("선택한 파일이 없습니다")
            self.info.setText("")
        self.changed.emit()

    def _pick(self):
        fs, _ = QFileDialog.getOpenFileNames(self, "비교할 PDF 선택", settings.get("dir", ""), PDF)
        self._take(fs)

    def _take(self, fs):
        if len(fs) == 1:
            settings.set("dir", os.path.dirname(fs[0]))
            self.set(os.path.abspath(fs[0]))
        elif fs:
            self.many.emit([os.path.abspath(f) for f in fs])

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        e.acceptProposedAction()
        self._take([u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile().lower().endswith(".pdf")])
