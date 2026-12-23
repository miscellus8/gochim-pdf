"""추출한 표를 확인하고 고친 뒤 복사하거나 엑셀·CSV로 저장하는 창."""
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QCheckBox, QFileDialog, QMenu, QPushButton, QTableWidget, QTableWidgetItem

from core import tables
from core.paths import settings

from .widgets import fit_screen, Sheet, label, row, tell


class TableView(Sheet):
    """name: 저장할 때 쓸 파일 이름. page: 쪽 번호(1부터)."""

    def __init__(self, parent, rows, name, page):
        super().__init__(parent, "표 추출", "칸을 두 번 누르면 고칠 수 있고, 마우스 오른쪽 단추로 줄과 열을 지우거나 합칠 수 있습니다.", ok="엑셀로 저장…", cancel="닫기", width=800)
        self.setMinimumWidth(800)
        self.setMaximumWidth(16777215)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        fit_screen(self, 900, 640)
        self.name, self.page = name, page
        self.grid = QTableWidget()
        self.grid.setObjectName("grid")
        self.grid.setContextMenuPolicy(Qt.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._menu)
        self.grid.setWordWrap(True)
        self.grid.verticalHeader().setDefaultSectionSize(34)
        self.count = label("", "sub")
        self.nums = QCheckBox("숫자는 숫자로 저장")
        self.nums.setToolTip("1,500이나 12%처럼 숫자로 된 칸을 엑셀에서 바로 계산할 수 있게 저장합니다")
        self.nums.setChecked(True)
        self.body.addWidget(self.grid, 1)
        self.body.addLayout(row(self.count, None, self.nums))
        copy, csv = QPushButton("복사"), QPushButton("CSV로 저장…")
        copy.setToolTip("엑셀이나 한글에 바로 붙여 넣을 수 있게 복사합니다")
        for i, (b, f) in enumerate(((copy, self._copy), (csv, lambda: self._save("csv")))):
            b.setAutoDefault(False)
            b.clicked.connect(f)
            self.foot.insertWidget(i, b)
        self._fill(rows)

    def _fill(self, rows):
        g = self.grid
        g.setRowCount(len(rows))
        g.setColumnCount(max(map(len, rows), default=0))
        for i, r in enumerate(rows):
            for j, c in enumerate(r):
                it = QTableWidgetItem(c)
                if tables.value(c)[1]:
                    it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                g.setItem(i, j, it)
        g.resizeColumnsToContents()
        for j in range(g.columnCount()):
            g.setColumnWidth(j, max(70, min(g.columnWidth(j) + 14, 340)))
        g.resizeRowsToContents()
        self._tell()

    def _tell(self):
        self.count.setText(f"{self.page}쪽 · {self.grid.rowCount()}줄 {self.grid.columnCount()}열")

    def rows(self):
        g = self.grid
        return [[(g.item(i, j).text() if g.item(i, j) else "") for j in range(g.columnCount())] for i in range(g.rowCount())]

    def _menu(self, pos):
        g = self.grid
        if g.rowCount() and g.columnCount():
            m = QMenu(self)
            rs = sorted({x.row() for x in g.selectedIndexes()}) or [g.rowAt(pos.y())]
            cs = sorted({x.column() for x in g.selectedIndexes()}) or [g.columnAt(pos.x())]
            m.addAction(f"줄 {len(rs)}개 삭제", lambda: self._drop(rs, []))
            m.addAction(f"열 {len(cs)}개 삭제", lambda: self._drop([], cs))
            m.addSeparator()
            m.addAction("윗줄과 합치기", lambda: self._merge(rs[0], True)).setEnabled(rs[0] > 0)
            m.addAction("왼쪽 열과 합치기", lambda: self._merge(cs[0], False)).setEnabled(cs[0] > 0)
            m.exec(g.viewport().mapToGlobal(pos))

    def _drop(self, rs, cs):
        rows = [[c for j, c in enumerate(r) if j not in cs] for i, r in enumerate(self.rows()) if i not in rs]
        self._fill(rows if rows and rows[0] else [])

    def _merge(self, k, line):
        rows = self.rows()
        if line:
            rows[k - 1] = [(a + "\n" + b).strip("\n") if a and b else a or b for a, b in zip(rows[k - 1], rows.pop(k))]
        else:
            rows = [r[:k - 1] + [" ".join(x for x in r[k - 1:k + 1] if x)] + r[k + 1:] for r in rows]
        self._fill(rows)

    def _copy(self):
        QGuiApplication.clipboard().setText(tables.as_tsv(self.rows()))
        self.count.setText("복사했습니다. 엑셀이나 한글에 붙여 넣으세요.")

    def check(self):
        return self._save("xlsx")

    def _save(self, kind):
        rows = self.rows()
        if not rows or not rows[0]:
            raise ValueError("저장할 내용이 없습니다.")
        f = ask_file(self, f"{self.name} {self.page}쪽 표", kind)
        if f and write(self, f, lambda: tables.save_csv(rows, f) if kind == "csv" else tables.save_xlsx([(f"{self.page}쪽", rows)], f, self.nums.isChecked())):
            self.count.setText(f"저장했습니다: {f}")
            self.saved = f
            return kind == "xlsx"
        return False


def ask_file(parent, name, kind):
    f, _ = QFileDialog.getSaveFileName(parent, "표 저장", os.path.join(settings.get("dir", ""), f"{name}.{kind}"), "엑셀 (*.xlsx)" if kind == "xlsx" else "CSV (*.csv)")
    return f if not f or f.lower().endswith("." + kind) else f"{f}.{kind}"


def write(parent, f, fn):
    try:
        fn()
        return True
    except OSError:
        tell(parent, "저장하지 못했습니다", "같은 파일이 엑셀에서 열려 있거나 쓰기 권한이 없는 위치입니다. 닫거나 다른 이름으로 저장해 보세요.")
        return False
