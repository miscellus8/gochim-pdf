"""주석(형광펜·도형·도장) 만들기와 고치기. 다른 PDF 프로그램에서도 그대로 보이는 표준 주석을 쓴다."""
import re

import pymupdf
from PySide6.QtGui import QColor

_T = pymupdf
KINDS = {_T.PDF_ANNOT_HIGHLIGHT: "highlight", _T.PDF_ANNOT_UNDERLINE: "underline", _T.PDF_ANNOT_SQUIGGLY: "underline",
         _T.PDF_ANNOT_STRIKE_OUT: "strike", _T.PDF_ANNOT_TEXT: "note", _T.PDF_ANNOT_SQUARE: "rect", _T.PDF_ANNOT_CIRCLE: "ellipse",
         _T.PDF_ANNOT_LINE: "line", _T.PDF_ANNOT_INK: "pen", _T.PDF_ANNOT_STAMP: "stamp", _T.PDF_ANNOT_FREE_TEXT: "freetext",
         _T.PDF_ANNOT_POLYGON: "polygon", _T.PDF_ANNOT_POLY_LINE: "polyline"}
NAMES = {"highlight": "형광펜", "underline": "밑줄", "strike": "취소선", "note": "메모", "rect": "사각형", "ellipse": "타원", "line": "선",
         "arrow": "화살표", "pen": "펜", "stamp": "도장·서명", "freetext": "텍스트 주석", "polygon": "다각형", "polyline": "꺾은선"}
AUTHOR = "고침 PDF"
MARKUP = {"highlight": "형광펜", "underline": "밑줄", "strike": "취소선"}
SHAPES = {"rect": "사각형", "ellipse": "타원", "line": "선", "arrow": "화살표", "pen": "펜"}


def _rgb(c):
    q = QColor(c)
    return (q.redF(), q.greenF(), q.blueF())


def kind(a):
    k = KINDS.get(a.type[0], "")
    if k == "line" and a.line_ends and max(a.line_ends) > 0:
        return "arrow"
    return k


def items(page):
    return [a for a in page.annots() if a.type[0] in KINDS]


def by_xref(page, xref):
    return _bind(next((a for a in page.annots() if a.xref == xref), None), page)


def _bind(a, page):
    if a:
        a.keep_page = page              # 페이지 객체가 먼저 사라지면 주석을 읽을 수 없다
    return a


def rect(a):
    """화면에 보이는 주석 영역(회전하지 않은 페이지 좌표)."""
    r, page = pymupdf.Rect(a.rect), a.parent
    if a.type[0] == _T.PDF_ANNOT_TEXT:      # 메모 아이콘은 영역 크기나 쪽 회전과 상관없이 그림 크기 그대로, 바로 선 채로 그려진다
        p, b = r.tl * page.rotation_matrix, a.apn_bbox
        w, h = (b.width, b.height) if 0 < b.width < 200 and 0 < b.height < 200 else (r.width, r.height)
        return pymupdf.Rect(p, p + (w, h)) * page.derotation_matrix
    return r


def _anchor(page, r):
    """화면에 보일 영역이 r이 되도록 메모에 적을 좌표."""
    if page.rotation:
        p = (pymupdf.Rect(r) * page.rotation_matrix).tl * page.derotation_matrix
        return pymupdf.Rect(p, p + (r.width, r.height))
    return r


def find_at(page, p):
    q = pymupdf.Point(p.x(), p.y())
    for a in sorted(reversed(items(page)), key=lambda a: a.type[0] != _T.PDF_ANNOT_TEXT):      # 다른 프로그램에서 붙인 메모 아이콘이 먼저 눌린다
        r = rect(a)
        if q in r + (-3, -3, 3, 3):
            k = KINDS[a.type[0]]
            if k in ("rect", "ellipse") and not (a.colors or {}).get("fill"):
                inner = r + (6, 6, -6, -6)
                if not inner.is_empty and q in inner:       # 채우지 않은 도형은 테두리만 잡힌다
                    continue
            if k in ("line", "arrow"):
                v = [pymupdf.Point(x) for x in a.vertices]
                d = v[1] - v[0]
                t = max(0, min(1, ((q - v[0]) * d) / max(d * d, 1e-6)))
                if abs(q - (v[0] + d * t)) > 6:
                    continue
            return _bind(a, page)
    return None


def _info(a, text="", subject=""):
    a.set_info(title=AUTHOR, content=text, subject=subject)


def add_markup(page, k, rects, color, text="", opacity=1.0):
    quads = [r.quad for r in rects]
    a = {"highlight": page.add_highlight_annot, "underline": page.add_underline_annot, "strike": page.add_strikeout_annot}[k](quads)
    a.set_colors(stroke=_rgb(color))
    a.set_info(title=AUTHOR, subject=text[:200])
    a.set_opacity(opacity)
    a.update()
    return _bind(a, page)


def add_shape(page, k, geo, st):
    if k in ("rect", "ellipse"):
        r = pymupdf.Rect(geo.left(), geo.top(), geo.right(), geo.bottom())
        a = page.add_rect_annot(r) if k == "rect" else page.add_circle_annot(r)
    elif k == "pen":
        a = page.add_ink_annot([_thin([(p.x(), p.y()) for p in geo])])
    else:
        a = page.add_line_annot((geo[0].x(), geo[0].y()), (geo[1].x(), geo[1].y()))
        if k == "arrow":
            a.set_line_ends(pymupdf.PDF_ANNOT_LE_NONE, pymupdf.PDF_ANNOT_LE_CLOSED_ARROW)
    _info(a)
    _style(a, k, st["stroke"], st["fill"], st["width"], st["opacity"])
    return _bind(a, page)


def _style(a, k, stroke, fill, width, opacity):
    if k in ("rect", "ellipse"):
        a.set_colors(stroke=_rgb(stroke) if stroke else [], fill=_rgb(fill) if fill else [])
        a.set_border(width=width if stroke else 0)
    elif k in ("line", "arrow"):
        a.set_colors(stroke=_rgb(stroke or "#000000"), fill=_rgb(stroke or "#000000"))
        a.set_border(width=width)
    elif k == "pen":
        a.set_colors(stroke=_rgb(stroke or "#000000"))
        a.set_border(width=width)
    a.set_opacity(opacity)
    a.update()


def _thin(pts):
    """너무 촘촘한 점을 줄여 파일을 가볍게 한다."""
    out = [pts[0]]
    for p in pts[1:-1]:
        if abs(p[0] - out[-1][0]) + abs(p[1] - out[-1][1]) > .8:
            out.append(p)
    return out + [pts[-1]]


def add_stamp(page, data, cx, cy, width, label):
    px = pymupdf.Pixmap(data)
    h = width * px.height / px.width
    r = pymupdf.Rect(cx - width / 2, cy - h / 2, cx + width / 2, cy + h / 2)
    a = page.add_stamp_annot(r, stamp=data)
    _info(a, subject=label)
    a.set_rect(r)
    return _bind(a, page)


def style_of(a):
    c = a.colors or {}
    hx = lambda v: QColor.fromRgbF(*v[:3]).name() if v and len(v) >= 3 else QColor.fromRgbF(v[0], v[0], v[0]).name() if v else ""
    return {"stroke": hx(c.get("stroke")), "fill": hx(c.get("fill")), "width": max((a.border or {}).get("width", 1), 0) or 1,
            "opacity": a.opacity if 0 <= a.opacity <= 1 else 1.0, "text": "" if a.type[0] == _T.PDF_ANNOT_STAMP and a.info.get("content") == "Image Stamp" else a.info.get("content", "")}


def restyle(page, xref, stroke=None, fill=None, width=None, opacity=None):
    a = by_xref(page, xref)
    k, cur = kind(a), style_of(a)
    stroke = cur["stroke"] if stroke is None else stroke
    opacity = cur["opacity"] if opacity is None else opacity
    if k in (*MARKUP, "note"):
        a.set_colors(stroke=_rgb(stroke or "#ffcc00"))
        a.set_opacity(opacity)
        a.update()
    elif k == "stamp":
        a.set_opacity(opacity)
        page.parent.xref_set_key(a.xref, "CA", f"{opacity:g}")
    else:
        _style(a, k, stroke, cur["fill"] if fill is None else fill, cur["width"] if width is None else width, opacity)


def set_rect(doc, page, xref, r):
    """주석을 옮기거나 크기를 바꾼다. 선·펜은 점 좌표를 함께 변환한다."""
    a = by_xref(page, xref)
    k = KINDS[a.type[0]]
    if k in ("line", "pen", "polygon", "polyline"):
        old = pymupdf.Rect(a.rect)
        sx, sy = r.width / max(old.width, .1), r.height / max(old.height, .1)
        t = page.transformation_matrix
        m = t * pymupdf.Matrix(1, 0, 0, 1, -old.x0, -old.y0) * pymupdf.Matrix(sx, sy) * pymupdf.Matrix(1, 0, 0, 1, r.x0, r.y0) * ~t
        num = re.compile(r"-?\d*\.?\d+")
        for key in ("L", "InkList", "Vertices"):
            tp, v = doc.xref_get_key(xref, key)
            if tp != "array":
                continue
            n = [float(x) for x in num.findall(v)]
            it = iter([c for i in range(0, len(n) - 1, 2) for c in pymupdf.Point(n[i], n[i + 1]) * m])
            doc.xref_set_key(xref, key, num.sub(lambda _: f"{next(it):.3f}", v))
        page = doc[page.number]
        a = by_xref(page, xref)
        a.update()
    else:
        a.set_rect(_anchor(page, r) if k == "note" else r)
        if k not in ("stamp", "freetext"):
            a.update()
    return xref


def delete(page, xref):
    a = by_xref(page, xref)
    if a:
        page.delete_annot(a)


def delete_all(doc, kinds=None):
    n = 0
    for page in doc:
        for a in list(page.annots()):
            if a.type[0] in KINDS and (kinds is None or kind(a) in kinds):
                page.delete_annot(a)
                n += 1
    return n
