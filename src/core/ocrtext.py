"""OCR 결과를 편집 가능한 텍스트로 바꿔 쓴다."""
import math

import pymupdf
from PySide6.QtGui import QFont, QFontMetricsF

from . import textmodel as tm
from .fonts import index


def _width(text, fam):
    f = QFont(fam)
    f.setPixelSize(100)
    return QFontMetricsF(f).horizontalAdvance(text) / 100


def write_editable(session, results):
    doc = session.doc
    fam = "Malgun Gothic" if "Malgun Gothic" in index.families else index.similar("")
    for pno, lines in results.items():
        page = doc[pno]
        rot, der = page.rotation, page.derotation_matrix
        with tm.unrotated(page):
            sh = page.new_shape()
            for ln in lines:
                x0, y0, x1, y1 = ln["box"]
                sh.draw_quad(pymupdf.Rect(x0 - .5, y0 - .5, x1 + .5, y1 + .5).quad * der)
                bg = tuple(v / 255 for v in ln["bg"])
                sh.finish(fill=bg, color=bg, width=0)
            sh.commit()
            sizes = _sizes(lines)
            for ln, z in zip(lines, sizes):
                x0, y0, x1, y1 = ln["box"]
                nat = max(_width(ln["t"], fam) * z, .1)
                pad = (y1 - y0) * .12
                hs = max(70, min(130, round((x1 - x0 - 2 * pad) / nat * 100)))
                base = y1 - (y1 - y0) * .24
                run = tm.new_run(ln["t"], f=[fam], z=z, hs=hs, c="#%02x%02x%02x" % tuple(ln["fg"]))
                p = pymupdf.Point(x0 + pad, base - tm.ASC * z) * der
                box = tm.new_box(p.x, p.y, x1 - x0, angle=-rot, grow=max(x1 - x0, nat) * 3, paras=[tm.new_para(lh=1.3, runs=[run])])
                ops, used, gs, _ = tm.box_operators(doc, page, box, session.pool)
                for pf in used.values():
                    tm._res_set(doc, page, "Font", pf.res, f"{pf.xref} 0 R")
                tm.append_content(doc, page, ops)
    session.pool.flush()


def _sizes(lines):
    """줄 높이로 글자 크기를 정하고, 비슷한 크기는 하나로 맞춘다."""
    raw = [(ln["box"][3] - ln["box"][1]) * .74 for ln in lines]
    out = list(raw)
    order = sorted(range(len(raw)), key=lambda i: raw[i])
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and raw[order[j + 1]] < raw[order[i]] * 1.16:
            j += 1
        mid = raw[order[(i + j) // 2]]
        for k in order[i:j + 1]:
            out[k] = max(4, math.floor(mid * 2) / 2)
        i = j + 1
    return out
