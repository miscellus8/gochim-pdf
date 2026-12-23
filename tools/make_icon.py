"""앱 아이콘(app.ico)을 만든다. 색이나 모양을 바꿀 때만 다시 실행하면 된다."""
import io
import os
import sys
from pathlib import Path

if sys.platform != "win32":
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PIL import Image
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

# 문서 한 장 위에 글자 커서(I)를 기둥으로 삼은 'P' — PDF를 직접 고쳐 쓰는 프로그램이라는 뜻
SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
<path d="M130 24h178l128 128v274a62 62 0 0 1-62 62H138a62 62 0 0 1-62-62V86a62 62 0 0 1 54-62z" fill="#1b55f5"/>
<path d="M308 24l128 128h-84a44 44 0 0 1-44-44z" fill="#a9c2ff"/>
%s
</svg>"""
FULL = """<g fill="none" stroke="#ffffff" stroke-width="36" stroke-linecap="round" stroke-linejoin="round">
<path d="M208 214v196M164 410h88M164 214h118a59 59 0 0 1 0 118h-62"/></g>"""
SMALL = """<g fill="none" stroke="#ffffff" stroke-width="50" stroke-linecap="round" stroke-linejoin="round">
<path d="M200 216v196M200 216h72a62 62 0 0 1 0 124h-60"/></g>"""


def render(size):
    im = QImage(size, size, QImage.Format_ARGB32)
    im.fill(Qt.transparent)
    p = QPainter(im)
    p.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(QByteArray((SVG % (SMALL if size <= 32 else FULL)).encode())).render(p, QRectF(0, 0, size, size))
    p.end()
    ba = QByteArray()
    b = QBuffer(ba)
    b.open(QIODevice.WriteOnly)
    im.save(b, "PNG")
    return Image.open(io.BytesIO(bytes(ba.data())))


if __name__ == "__main__":
    app = QGuiApplication([])
    sizes = [16, 20, 24, 32, 40, 48, 64, 128, 256]
    ims = [render(s) for s in sizes]
    out = Path(__file__).resolve().parent.parent / "src/assets/app.ico"
    ims[-1].save(out, sizes=[(s, s) for s in sizes], append_images=ims[:-1])
    print(out)
