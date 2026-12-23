"""두 문서 비교 결과 창."""
import pymupdf
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QListWidget, QListWidgetItem, QScrollArea, QVBoxLayout, QWidget

from . import theme
from .widgets import fit_screen, button, label, row, rule

COL = {"add": "#34c759", "del": "#ff3b30", "mod": "#ff9500", "img": "#af52de", "shape": "#0a7aff"}
NAME = {"add": "추가", "del": "삭제", "mod": "변경", "img": "이미지", "shape": "모양"}


class _Page(QWidget):
    """한쪽 페이지와 차이 표시."""

    def __init__(self):
        super().__init__()
        self.pm, self.rects, self.on = None, [], None

    def show_page(self, doc, n, rects, scale):
        self.rects, self.on = rects, None
        if n is None:
            self.pm = None
            self.setFixedSize(int(400 * scale), int(560 * scale))
        else:
            p = doc[n]
            d = self.devicePixelRatioF()
            px = p.get_pixmap(matrix=pymupdf.Matrix(scale * d, scale * d))
            self.pm = QPixmap.fromImage(QImage(px.samples_mv, px.width, px.height, px.stride, QImage.Format_RGB888))
            self.pm.setDevicePixelRatio(d)
            self.setFixedSize(int(p.rect.width * scale), int(p.rect.height * scale))
        self.scale = scale
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        if not self.pm:
            p.fillRect(self.rect(), QColor(theme.C["panel"]))
            p.setPen(QColor(theme.C["sub"]))
            p.drawText(self.rect(), Qt.AlignCenter, "해당 페이지 없음")
            return
        p.drawPixmap(0, 0, self.pm)
        for i, k, r in self.rects:
            c = QColor(COL[k])
            q = QRectF(r[0] * self.scale - 1, r[1] * self.scale - 1, (r[2] - r[0]) * self.scale + 2, (r[3] - r[1]) * self.scale + 2)
            c.setAlpha(95 if i == self.on else 50)
            p.fillRect(q, c)
            c.setAlpha(255)
            if i == self.on or k in ("img", "shape"):
                p.setPen(c)
                p.drawRect(q)


class CompareWindow(QDialog):
    def __init__(self, parent, fa, fb, names, result, pws=("", "")):
        super().__init__(parent, Qt.Window)
        self.setWindowTitle(f"문서 비교 - {names[0]} ↔ {names[1]}")
        fit_screen(self, 1240, 800)
        self.docs = [pymupdf.open(fa), pymupdf.open(fb)]
        for d, p in zip(self.docs, pws):
            if d.needs_pass:
                d.authenticate(p)
            for pg in d:
                if pg.rotation:
                    pg.remove_rotation()
        self.r, self.i, self.scale = result, 0, 1.0
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        left = QWidget()
        left.setObjectName("sidebar")
        left.setFixedWidth(290)
        v = QVBoxLayout(left)
        v.setContentsMargins(12, 14, 12, 12)
        total = sum(len(p["diffs"]) for p in result)
        pages = sum(bool(p["diffs"]) for p in result)
        v.addWidget(label("변경 사항이 없습니다." if not total else f"{pages}개 페이지에서 {total}곳 변경", "head"))
        self.f = {}
        r = row(spacing=9)
        for k in COL:
            n = sum(d["type"] == k for p in result for d in p["diffs"])
            c = QCheckBox(f"{NAME[k]} {n}")
            c.setChecked(True)
            c.setVisible(n > 0)
            c.toggled.connect(self._fill)
            self.f[k] = c
            r.addWidget(c)
            if k == "mod":
                r.addStretch(1)
                v.addLayout(r)
                r = row(spacing=9)
        r.addStretch(1)
        v.addLayout(r)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(self._pick)
        v.addWidget(self.list, 1)
        lay.addWidget(left)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        self.where = label("")
        right.addLayout(row(button("left", "이전 페이지", lambda: self.show_pair(self.i - 1)), self.where, button("right", "다음 페이지", lambda: self.show_pair(self.i + 1)),
                            None, button("minus", "축소", lambda: self._zoom(.85)), button("plus", "확대", lambda: self._zoom(1.18)), margins=(12, 6, 12, 6)))
        right.addWidget(rule())
        self.v, self.sc = [], []
        both = QHBoxLayout()
        both.setSpacing(1)
        for n in names:
            c = QVBoxLayout()
            t = label(n, "sub")
            t.setAlignment(Qt.AlignCenter)
            c.addWidget(t)
            pg = _Page()
            s = QScrollArea()
            s.setWidget(pg)
            s.setAlignment(Qt.AlignCenter)
            c.addWidget(s, 1)
            both.addLayout(c)
            self.v.append(pg)
            self.sc.append(s)
        for a, b in (self.sc, self.sc[::-1]):
            a.verticalScrollBar().valueChanged.connect(b.verticalScrollBar().setValue)
            a.horizontalScrollBar().valueChanged.connect(b.horizontalScrollBar().setValue)
        right.addLayout(both, 1)
        lay.addLayout(right, 1)
        self._fill()
        first = next((i for i, p in enumerate(result) if p["diffs"]), 0)
        self.scale = max(.3, min(1.4, 440 / max(d[0].rect.width for d in self.docs)))
        self.show_pair(first)

    def _fill(self, *_):
        self.list.clear()
        for i, p in enumerate(self.r):
            nm = f"{(p['a'] if p['a'] is not None else p['b']) + 1}쪽"
            for j, d in enumerate(p["diffs"]):
                if not self.f[d["type"]].isChecked():
                    continue
                t = {"mod": f"{d['a'][:60]} → {d['b'][:60]}"}.get(d["type"], (d["a"] or d["b"])[:120])
                it = QListWidgetItem(f"{nm} · {NAME[d['type']]}\n{t}")
                it.setData(Qt.UserRole, (i, j))
                pm = QPixmap(10, 10)
                pm.fill(QColor(COL[d["type"]]))
                it.setIcon(pm)
                self.list.addItem(it)
        if self.v and self.v[0].pm is not None:
            self.show_pair(self.i)

    def show_pair(self, i):
        if not 0 <= i < len(self.r):
            return
        self.i = i
        p = self.r[i]
        for k, key, doc, v in (("ra", "a", self.docs[0], self.v[0]), ("rb", "b", self.docs[1], self.v[1])):
            v.show_page(doc, p[key], [(j, d["type"], r) for j, d in enumerate(p["diffs"]) if self.f[d["type"]].isChecked() for r in d[k]], self.scale)
        f = lambda n: f"{n + 1}쪽" if n is not None else "없음"
        self.where.setText(f"{f(p['a'])} ↔ {f(p['b'])}")

    def _pick(self, it, _=None):
        if not it:
            return
        i, j = it.data(Qt.UserRole)
        if i != self.i:
            self.show_pair(i)
        for v, s, k in zip(self.v, self.sc, ("ra", "rb")):
            v.on = j
            v.update()
            rs = self.r[i]["diffs"][j][k]
            if rs:
                s.ensureVisible(int(rs[0][0] * self.scale), int(rs[0][1] * self.scale), 120, 160)

    def _zoom(self, f):
        self.scale = max(.2, min(4, self.scale * f))
        self.show_pair(self.i)

    def done(self, r):
        for d in self.docs:
            d.close()
        super().done(r)
        self.deleteLater()
