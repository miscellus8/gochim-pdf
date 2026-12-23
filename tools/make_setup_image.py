"""설치 화면 왼쪽 그림을 프로그램의 글꼴·색·아이콘으로 그린다.

윈도우의 화면 배율마다 그림 칸의 크기가 다르다. 늘리거나 줄이면 흐려지므로 크기마다 따로 그린다.
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))
from PySide6.QtCore import QPointF, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPen  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ui import theme  # noqa: E402

SIZES = ((191, 362), (245, 483), (273, 603), (327, 724), (382, 772))      # 배율 100, 125, 150, 175, 200%
W = 164
app = QApplication([])
theme.load_fonts()
C = theme.LIGHT
def box(x, y, w, h, r, fill, line=None, lw=1.0):
    p.setPen(QPen(QColor(line), lw) if line else Qt.NoPen)
    p.setBrush(QColor(fill))
    p.drawRoundedRect(QRectF(x, y, w, h), r, r)


def shadow(x, y, w, h, r, d=10, a=3):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(25, 45, 90, a))
    for i in range(d, 0, -1):
        p.drawRoundedRect(QRectF(x - i, y - i + 4, w + 2 * i, h + 2 * i), r + i, r + i)


def text(x, y, s, px, color, weight=QFont.Normal):
    f = QFont("Pretendard")
    f.setPixelSize(px)
    f.setWeight(weight)
    p.setFont(f)
    p.setPen(QColor(color))
    p.drawText(QPointF(x, y), s)


def icon(name, x, y, s, color):
    """화면 점에 딱 맞춰 그려 선이 번지지 않게 한다."""
    k = p.transform().m11()
    pm = theme.pixmap(name, color, s, k)
    pm.setDevicePixelRatio(1)
    p.save()
    p.resetTransform()
    p.drawPixmap(round(x * k), round(y * k), pm)
    p.restore()


def draw(w_px, h_px):
    global p
    k = w_px / W
    H = h_px / k
    h = H - 100
    im = QImage(w_px, h_px, QImage.Format_RGB32)
    p = QPainter(im)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
    p.scale(k, k)
    g = QLinearGradient(0, 0, 0, H)
    g.setColorAt(0, QColor("#fbfcfe"))
    g.setColorAt(1, QColor("#e3edfb"))
    p.fillRect(QRectF(0, 0, W, H), g)
    text(18, 40, "고침", 25, C["accent"], QFont.Bold)
    text(18, 68, "PDF", 25, C["text"], QFont.Bold)

    # 오른쪽으로 이어지는 문서
    shadow(34, 128, 170, h, 7)
    box(34, 128, 170, h, 7, "#ffffff")
    box(50, 146, 62, 7, 3.5, "#2b2b30")
    for i, w in enumerate((130, 130, 130)):
        box(50, 163 + i * 10, w, 3.6, 1.8, "#d9dbe2")
    box(44, 201, 150, 42, 0, C["soft"], C["accent"], 1.3)
    text(52, 219, "글자를 그대로", 13, C["text"], QFont.Medium)
    text(52, 236, "고치세요", 13, C["text"], QFont.Medium)
    p.fillRect(QRectF(103, 225, 1.3, 14), QColor(C["accent"]))
    for x, y in ((44, 201), (44, 222), (44, 243), (119, 201), (119, 243)):
        box(x - 2.8, y - 2.8, 5.6, 5.6, 1.6, "#ffffff", C["accent"], 1.3)
    for i in range(int((H - 262) / 10) + 1):
        box(50, 257 + i * 10, 130, 3.6, 1.8, "#d9dbe2")

    # 도구 막대
    shadow(18, 88, 170, 32, 9, 8, 3)
    box(18, 88, 170, 32, 9, "#ffffff", "#e6e8ee", .8)
    for i, n in enumerate(("cursor", "edit", "textbox", "highlight", "shape")):
        x = 23 + i * 29
        if n == "edit":
            box(x - 1, 92, 25, 24, 6, C["soft"])
        icon(n, x + 3, 95.5, 17, C["accent"] if n == "edit" else "#3a3a40")
    p.end()
    im.convertToFormat(QImage.Format_RGB888).save(str(OUT / f"{w_px}x{h_px}.bmp"))


OUT = HERE / "setup"
OUT.mkdir(exist_ok=True)
for size in SIZES:
    draw(*size)
