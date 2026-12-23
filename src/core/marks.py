"""워터마크와 도장·서명 이미지."""
import io
import math
import re
import uuid

import pymupdf
from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen

from . import textmodel as tm

_WM = "PEWm"


def png_bytes(img):
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba.data())


def add_image_xobject(doc, data):
    """이미지를 문서에 한 번만 넣고 xref를 돌려준다."""
    pg = doc.new_page()
    x = pg.insert_image(pymupdf.Rect(0, 0, 10, 10), stream=data)
    doc.delete_page(doc.page_count - 1)
    return x


_ANCHOR = {"top-left": (0, 0), "top": (.5, 0), "top-right": (1, 0), "left": (0, .5), "center": (.5, .5), "right": (1, .5),
           "bottom-left": (0, 1), "bottom": (.5, 1), "bottom-right": (1, 1)}


def _centers(w, h, bw, bh, pos, dx, dy, tile):
    if tile:
        sx, sy = bw * 1.35 + 40, bh * 1.6 + 60
        nx, ny = int(w / sx) + 2, int(h / sy) + 2
        return [(w / 2 + (i - (nx - 1) / 2) * sx, h / 2 + (j - (ny - 1) / 2) * sy) for j in range(ny) for i in range(nx)]
    ax, ay = _ANCHOR[pos]
    mg = 28
    return [(bw / 2 + mg + ax * (w - bw - 2 * mg) + dx, bh / 2 + mg + ay * (h - bh - 2 * mg) + dy)]


def watermark(doc, pool, pages, opt, progress=None):
    """opt: kind(text/image), text, font, size, weight, color, image, scale, alpha, angle, pos, dx, dy, tile, under"""
    ang = opt.get("angle", 0)
    rad = math.radians(ang)
    alpha = opt.get("alpha", .3)
    xref = ratio = None
    if opt["kind"] == "image":
        from PIL import Image
        im = Image.open(io.BytesIO(opt["image"]))
        ratio = im.height / im.width
        im = im.convert("RGBA")
        im.thumbnail((2000, 2000))
        b = io.BytesIO()
        im.save(b, "PNG")
        xref = add_image_xobject(doc, b.getvalue())
    for n, p in enumerate(pages):
        page = doc[p]
        vr = page.rect
        rot = page.rotation
        der = page.derotation_matrix
        with tm.unrotated(page):
            parts = [f"/{_WM} BMC"]
            if opt["kind"] == "text":
                run = tm.new_run(opt["text"], f=[opt["font"]], z=opt["size"], w=opt.get("weight", 700), c=opt["color"], a=alpha)
                box = tm.new_box(0, 0, 5000, paras=[tm.new_para(al="left", lh=1.2, runs=[dict(run, t=t)])
                                                    for t in opt["text"].split("\n")])
                q = tm.build_document(box)
                bw = max(b.layout().lineAt(i).naturalTextWidth() for b, i, _ in q._layout.lines) / tm.K
                bh = q._layout.content_h / tm.K
                for pr in box["paras"]:
                    pr["al"] = "center"
                box["w"] = bw + 1
            else:
                bw = vr.width * opt.get("scale", .5)
                bh = bw * ratio
            fw = abs(bw * math.cos(rad)) + abs(bh * math.sin(rad))
            fh = abs(bw * math.sin(rad)) + abs(bh * math.cos(rad))
            a2 = rad - math.radians(rot)
            for cx, cy in _centers(vr.width, vr.height, fw, fh, opt.get("pos", "center"), opt.get("dx", 0), opt.get("dy", 0),
                                   opt.get("tile")):
                c = pymupdf.Point(cx, cy) * der
                ox = c.x - (bw / 2 * math.cos(a2) - bh / 2 * math.sin(a2))
                oy = c.y - (bw / 2 * math.sin(a2) + bh / 2 * math.cos(a2))
                if opt["kind"] == "text":
                    b = dict(box, x=ox, y=oy, angle=math.degrees(a2), id=uuid.uuid4().hex[:12])
                    ops, used, gs, _ = tm.box_operators(doc, page, b, pool)
                    parts.append(re.sub(r"/PEBox<<[^>]*>>BDC (.*) EMC$", r"\1", ops, flags=re.S))
                    for pf in used.values():
                        pf.flush()
                        tm._res_set(doc, page, "Font", pf.res, f"{pf.xref} 0 R")
                    for al, nm in gs.items():
                        tm._res_set(doc, page, "ExtGState", nm, f"<</Type/ExtGState/ca {al}/CA {al}>>")
                else:
                    m = pymupdf.Matrix(bw, 0, 0, bh, 0, 0) * \
                        pymupdf.Matrix(math.cos(a2), math.sin(a2), -math.sin(a2), math.cos(a2), ox, oy)
                    m = pymupdf.Matrix(1, 0, 0, -1, 0, 1) * m * ~page.transformation_matrix
                    tm._res_set(doc, page, "XObject", f"PEw{xref}", f"{xref} 0 R")
                    tm._res_set(doc, page, "ExtGState", "PEwa", f"<</Type/ExtGState/ca {alpha:.3f}/CA {alpha:.3f}>>")
                    parts.append(f"q /PEwa gs {tm._fmt(*m)} cm /PEw{xref} Do Q")
            parts.append("EMC")
            if not page.is_wrapped:
                page.wrap_contents()
            pymupdf.TOOLS._insert_contents(page, ("\n" + "\n".join(parts) + "\n").encode("latin-1"), not opt.get("under"))
        if progress:
            progress(n + 1, len(pages))


def remove_watermarks(doc):
    """이 프로그램으로 넣은 워터마크를 모두 지운다."""
    pat = re.compile(rb"/" + _WM.encode() + rb"\s+BMC.*?\bEMC\b", re.S)
    n = 0
    for page in doc:
        for x in page.get_contents():
            s = doc.xref_stream(x)
            if s and _WM.encode() in s:
                s, k = pat.subn(b"", s)
                if k:
                    doc.update_stream(x, s)
                    n += k
    return n


# ── 도장·서명 ──
def make_seal(text, shape="round", color="#d5281e", font="Batang"):
    """이름으로 도장 이미지를 그린다(투명 배경)."""
    S = 600
    im = QImage(S, S, QImage.Format_ARGB32)
    im.fill(Qt.transparent)
    p = QPainter(im)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    p.setPen(QPen(QColor(color), 26))
    r = QRectF(24, 24, S - 48, S - 48)
    if shape == "round":
        p.drawEllipse(r)
    else:
        p.drawRoundedRect(r, 40, 40)
    t = text.strip() or "인"
    n = len(t)
    cols = 1 if n <= 1 else 2 if n <= 6 else 3
    rows = -(-n // cols)
    inner = S * (.66 if shape == "round" else .78)
    cw, ch = inner / cols, inner / rows
    f = QFont(font)
    f.setPixelSize(max(int(min(cw, ch) * .94), 8))
    f.setWeight(QFont.Bold)
    p.setFont(f)
    x0, y0 = (S - inner) / 2, (S - inner) / 2
    for i, c in enumerate(t):                 # 세로쓰기: 오른쪽 줄부터
        col, row = i // rows, i % rows
        p.drawText(QRectF(x0 + inner - (col + 1) * cw, y0 + row * ch, cw, ch), Qt.AlignCenter, c)
    p.end()
    return png_bytes(im)


def strokes_image(strokes, color="#111111", width=3.0):
    """손으로 그린 획(점과 필압 목록)을 여백 없이 잘라 투명 이미지로 만든다."""
    pts = [q for s in strokes for q in s]
    if not pts:
        return None
    xs, ys = [q[0] for q in pts], [q[1] for q in pts]
    m = width * 2
    k = 3
    w, h = max(xs) - min(xs) + 2 * m, max(ys) - min(ys) + 2 * m
    im = QImage(int(w * k), int(h * k), QImage.Format_ARGB32)
    im.fill(Qt.transparent)
    p = QPainter(im)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(k, k)
    p.translate(m - min(xs), m - min(ys))
    paint_strokes(p, strokes, color, width)
    p.end()
    return png_bytes(im)


def paint_strokes(p, strokes, color, width):
    for s in strokes:
        if len(s) == 1:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            p.drawEllipse(QPointF(s[0][0], s[0][1]), width / 2, width / 2)
            continue
        prev = QPointF(s[0][0], s[0][1])
        for a, b in zip(s, s[1:]):
            mid = QPointF((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            pen = QPen(QColor(color), width * (a[2] + b[2]) / 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            p.setPen(pen)
            p.drawLine(prev, mid)
            prev = mid
        p.drawLine(prev, QPointF(s[-1][0], s[-1][1]))


def clear_background(data):
    """흰 종이에 찍은 서명 사진의 배경을 투명하게 만든다."""
    from PIL import Image
    im = Image.open(io.BytesIO(data)).convert("RGBA")
    im.thumbnail((1600, 1600))
    if im.getextrema()[3][0] < 250:           # 이미 투명한 이미지
        out = im
    else:
        g = im.convert("L")
        hi = sorted(g.resize((64, 64)).getdata())[int(4096 * .7)]
        lo = hi * .45
        a = g.point(lambda v: 0 if v >= hi * .88 else 255 if v <= lo else int(255 * (hi * .88 - v) / (hi * .88 - lo)))
        out = im.copy()
        out.putalpha(a)
        box = a.point(lambda v: 255 if v > 40 else 0).getbbox()
        if box:
            out = out.crop(box)
    b = io.BytesIO()
    out.save(b, "PNG")
    return b.getvalue()
