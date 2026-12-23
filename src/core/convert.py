"""PDF ↔ 다른 형식 변환."""
import io
import math
import os
import re

import pymupdf

from . import textmodel as tm
from .fonts import base_of, strip_tag, style_hint
from .tables import grids


def images_to_pdf(paths, target=None, size=None, margin=0):
    """이미지들을 PDF로 묶는다. size가 None이면 이미지 크기에 맞춘다."""
    from PIL import Image, ImageOps, ImageSequence
    d = pymupdf.open()
    for p in paths:
        im = Image.open(p)
        for fr in ImageSequence.Iterator(im) if getattr(im, "n_frames", 1) > 1 and p.lower().endswith((".tif", ".tiff")) else [im]:
            dpi = fr.info.get("dpi", (96, 96))[0] or 96
            dpi = float(dpi) if 50 <= dpi <= 1200 else 96
            raw = None
            upright = fr.getexif().get(274, 1) in (0, 1)
            if fr is im and im.format in ("JPEG", "PNG") and upright and im.mode in ("RGB", "L"):
                with open(p, "rb") as f:
                    raw = f.read()              # 다시 압축하지 않고 원본 그대로 넣는다
            else:
                fr = ImageOps.exif_transpose(fr)
                b = io.BytesIO()
                if fr.mode in ("RGBA", "LA", "P", "PA"):
                    fr.convert("RGBA").save(b, "PNG")
                else:
                    fr.convert("RGB").save(b, "JPEG", quality=93)
                raw = b.getvalue()
            w, h = fr.size
            if size:
                pw, ph = size if (w <= h) == (size[0] <= size[1]) else size[::-1]
            else:
                pw, ph = w * 72 / dpi + 2 * margin, h * 72 / dpi + 2 * margin
            pg = d.new_page(width=pw, height=ph)
            pg.insert_image(pymupdf.Rect(margin, margin, pw - margin, ph - margin), stream=raw)
    if target:
        d.save(target, garbage=3, deflate=True)
        d.close()
        return target
    data = d.tobytes(garbage=3, deflate=True)
    d.close()
    return data


def to_images(doc, pages, folder, stem, fmt, dpi=150, quality=90, progress=None):
    from PIL import Image

    from .pages import unique
    out = []
    width = len(str(doc.page_count))
    for n, p in enumerate(pages):
        px = doc[p].get_pixmap(dpi=dpi)
        im = Image.frombytes("RGB", (px.width, px.height), px.samples)
        path = unique(os.path.join(folder, f"{stem}_{p + 1:0{width}d}.{fmt}"))
        args = {"jpg": {"format": "JPEG", "quality": quality, "subsampling": 0 if quality >= 90 else 2},
                "png": {"format": "PNG", "compress_level": 6}, "webp": {"format": "WEBP", "quality": quality, "method": 4}}[fmt]
        im.save(path, dpi=(dpi, dpi), **args)
        out.append(path)
        if progress:
            progress(n + 1, len(pages))
    return out


def to_txt(doc, pages, target, progress=None):
    with open(target, "w", encoding="utf-8-sig", newline="\r\n") as f:
        for n, p in enumerate(pages):
            boxes = _boxes(doc[p])
            boxes.sort(key=lambda b: (b["y"], b["x"]))
            f.write("\n\n".join(tm.box_text(b).strip() for b in boxes))
            f.write("\n\n")
            if progress:
                progress(n + 1, len(pages))
    return [target]


def to_html(doc, pages, target, progress=None):
    parts = ["<!DOCTYPE html>\n<html lang=\"ko\"><head><meta charset=\"utf-8\"><title>",
             _esc(doc.metadata.get("title") or os.path.splitext(os.path.basename(target))[0]),
             "</title><style>body{background:#e9e9ec;margin:0;padding:24px}body>div{position:relative;background:#fff;margin:0 auto 24px;"
             "box-shadow:0 1px 6px #0003}p{position:absolute;white-space:pre;margin:0}img{position:absolute}</style></head><body>\n"]
    for n, p in enumerate(pages):
        h = doc[p].get_text("html", flags=pymupdf.TEXTFLAGS_HTML)
        parts.append(re.sub(r"[A-Z]{6}\+", "", h))
        if progress:
            progress(n + 1, len(pages))
    parts.append("</body></html>")
    with open(target, "w", encoding="utf-8") as f:
        f.write("".join(parts))
    return [target]


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;")


# ── 오피스 문서 ──
class _Names:
    """변환에서는 글꼴을 불러오지 않고 이름만 쓴다."""

    _KO = {"malgungothic": "맑은 고딕", "batang": "바탕", "gulim": "굴림", "dotum": "돋움", "gungsuh": "궁서",
           "hcrbatang": "함초롬바탕", "hcrdotum": "함초롬돋움", "nanumgothic": "나눔고딕", "nanummyeongjo": "나눔명조"}

    def pick(self, page, span, text):
        n = strip_tag(span["font"])
        w, it = style_hint(n)
        if span["flags"] & 16:
            w = max(w, 700)
        base = re.sub(r"[-,](Bold|Italic|Regular|Light|Medium|Semi|Oblique).*$|(PS)?MT$|PSMT", "", n)
        base = re.sub(r"(Bold|Italic|Regular)+$", "", base) or n
        base = self._KO.get(re.sub(r"[\s-]", "", base).lower(), re.sub(r"(?<=[a-z])(?=[A-Z])", " ", base))
        return [base], w, it or bool(span["flags"] & 2)

    def space(self, families):
        """글꼴을 불러오지 않으므로 빈칸·글자 폭은 PDF에 적힌 값을 그대로 쓴다."""

    def advance(self, fam, ch):
        """space와 같다."""

    def complete(self, box):
        """이 프로그램으로 고친 상자에 적힌 내장 글꼴 이름을 보통 글꼴 이름으로 바꾼다."""
        for r in (r for p in box["paras"] for r in p["runs"]):
            n = base_of(r["f"][0]) if not r.get("bf") else None
            if n:
                r["f"] = self.pick(None, {"font": n, "flags": 0}, "")[0]
        return box


def _boxes(page):
    return tm.page_boxes(page.parent, page, _Names())


def _pictures(page):
    out = []
    for i in page.get_image_info(xrefs=True):
        r = pymupdf.Rect(i["bbox"]) & page.rect
        if r.width < 4 or r.height < 4:
            continue
        data = None
        if i["xref"]:
            im = page.parent.extract_image(i["xref"])
            if im and im.get("ext") in ("png", "jpeg", "jpg") and not im.get("smask") and im.get("colorspace", 3) != 4:
                data = im["image"]
        if data is None:
            data = page.get_pixmap(clip=r, dpi=200, annots=False).tobytes("png")
        out.append((r, data))
    return out


def _inside(b, areas):
    c = tm.box_rect(b)
    c = pymupdf.Point((c.x0 + c.x1) / 2, (c.y0 + c.y1) / 2)
    return any(c in a for a in areas)


def _rgb(hexs):
    return tuple(int(hexs[i:i + 2], 16) for i in (1, 3, 5))


_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def to_docx(doc, pages, target, progress=None):
    from docx import Document
    from docx.enum.section import WD_SECTION
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
    out = Document()
    st = out.styles["Normal"]
    st.paragraph_format.space_after = st.paragraph_format.space_before = Pt(0)
    al = {"left": AL.LEFT, "center": AL.CENTER, "right": AL.RIGHT, "justify": AL.JUSTIFY}

    def runs(par, p):
        for r in p["runs"]:
            t = _BAD.sub("", r["t"].replace("\u2028", "\n"))
            if not t:
                continue
            x = par.add_run(t)
            f = x.font
            f.name = r["f"][0]
            x._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), r["f"][0])
            f.size = Pt(round(r["z"] * 2) / 2)
            f.bold, f.italic = r["w"] >= 600 or None, bool(r["i"]) or None
            f.underline, f.strike = bool(r["u"]) or None, bool(r["s"]) or None
            if r["v"]:
                f.superscript, f.subscript = r["v"] > 0, r["v"] < 0
            if r["c"] != "#000000":
                f.color.rgb = RGBColor(*_rgb(r["c"]))
            rpr = x._element.get_or_add_rPr()
            if abs(r["ls"]) > .1:
                e = rpr.makeelement(qn("w:spacing"), {qn("w:val"): str(round(r["ls"] * 20))})
                rpr.append(e)
            if r["hs"] != 100:
                rpr.append(rpr.makeelement(qn("w:w"), {qn("w:val"): str(r["hs"])}))

    for n, pno in enumerate(pages):
        page = doc[pno]
        page.remove_rotation()
        sec = out.sections[0] if n == 0 else out.add_section(WD_SECTION.NEW_PAGE)
        w, h = page.rect.width, page.rect.height
        tabs = grids(page)
        areas = [pymupdf.Rect(t.bbox) for t in tabs]
        items = [(b["y"], b["x"], "t", b) for b in _boxes(page) if not _inside(b, areas)]
        items += [(a.y0, a.x0, "tab", t) for a, t in zip(areas, tabs)]
        items += [(r.y0, r.x0, "img", (r, d)) for r, d in _pictures(page)]
        items.sort(key=lambda i: (round(i[0] / 6), i[1]))
        left = max(18, min([i[1] for i in items], default=56))
        right = max(18, w - max([i[1] + (i[3]["w"] if i[2] == "t" else i[3][0].width if i[2] == "img" else
                                         i[3].bbox[2] - i[3].bbox[0]) for i in items], default=w - 56))
        top = max(18, min([i[0] for i in items], default=56) - 4)
        sec.page_width, sec.page_height = Pt(w), Pt(h)
        sec.left_margin, sec.right_margin = Pt(left), Pt(min(right, w / 3))
        sec.top_margin, sec.bottom_margin = Pt(min(top, h / 3)), Pt(24)
        sec.header_distance = sec.footer_distance = Pt(10)
        y = top
        for y0, x0, kind, v in items:
            gap = max(0, min(y0 - y, 200))
            if kind == "t":
                for i, p in enumerate(v["paras"]):
                    par = out.add_paragraph()
                    pf = par.paragraph_format
                    pf.alignment = al[p["al"]]
                    pf.space_before = Pt(gap if i == 0 else max(0, p["before"]))
                    off = max(0, x0 - left)
                    if p["al"] in ("center", "right"):
                        pf.right_indent = Pt(max(0, w - min(right, w / 3) - x0 - v["w"]))
                    pf.left_indent = Pt(off + p["left"])
                    pf.first_line_indent = Pt(p["indent"])
                    z = max((r["z"] for r in p["runs"]), default=11)
                    pf.line_spacing = Pt(max(p["lh"], 1) * z)
                    runs(par, p)
                y = y0 + v["h"]
            elif kind == "img":
                r, data = v
                par = out.add_paragraph()
                par.paragraph_format.space_before = Pt(gap)
                par.paragraph_format.left_indent = Pt(max(0, x0 - left))
                try:
                    par.add_run().add_picture(io.BytesIO(data), width=Pt(min(r.width, w - left - 18)))
                except Exception:       # 워드가 지원하지 않는 이미지 형식
                    par.add_run().add_picture(io.BytesIO(page.get_pixmap(clip=r, dpi=200).tobytes("png")), width=Pt(r.width))
                y = r.y1
            else:
                rows = v.extract()
                if gap > 2:
                    out.add_paragraph().paragraph_format.line_spacing = Pt(gap)
                t = out.add_table(len(rows), v.col_count)
                t.style = "Table Grid"
                for i, row in enumerate(rows):
                    for j, c in enumerate(row):
                        cell = t.cell(i, j).paragraphs[0].add_run(_BAD.sub("", (c or "").strip()))
                        cell.font.size = Pt(10)
                        cell.font.name = "맑은 고딕"
                        cell._element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "맑은 고딕")
                y = v.bbox[3]
        if progress:
            progress(n + 1, len(pages))
    out.save(target)
    return [target]


def to_pptx(doc, pages, target, progress=None):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
    from pptx.util import Pt
    out = Presentation()
    first = doc[pages[0]].rect
    W, H = first.width, first.height
    k0 = min(max(1, 73 / min(W, H)), 4000 / max(W, H))         # 파워포인트가 받는 크기는 1~56인치
    out.slide_width, out.slide_height = Pt(W * k0), Pt(H * k0)
    al = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT, "justify": PP_ALIGN.JUSTIFY}
    for n, pno in enumerate(pages):
        page = doc[pno]
        page.remove_rotation()
        s = min(W / page.rect.width, H / page.rect.height) * k0
        ox, oy = (W * k0 - page.rect.width * s) / 2, (H * k0 - page.rect.height * s) / 2
        slide = out.slides.add_slide(out.slide_layouts[6])
        boxes, pics = _boxes(page), _pictures(page)
        if page.get_drawings():             # 선·도형은 배경 그림으로 옮긴다
            bg = pymupdf.open()
            bg.insert_pdf(doc, from_page=pno, to_page=pno, annots=0)
            b = bg[0]
            b.add_redact_annot(b.rect, cross_out=False)
            b.apply_redactions(images=1, graphics=0, text=0)
            slide.shapes.add_picture(io.BytesIO(b.get_pixmap(dpi=200).tobytes("png")), Pt(ox), Pt(oy),
                                     Pt(page.rect.width * s), Pt(page.rect.height * s))
            bg.close()
        for r, data in pics:
            try:
                slide.shapes.add_picture(io.BytesIO(data), Pt(ox + r.x0 * s), Pt(oy + r.y0 * s), Pt(r.width * s), Pt(r.height * s))
            except Exception:
                continue
        for b in boxes:
            a = math.radians(b["angle"])
            cx = b["x"] + b["w"] / 2 * math.cos(a) - b["h"] / 2 * math.sin(a)
            cy = b["y"] + b["w"] / 2 * math.sin(a) + b["h"] / 2 * math.cos(a)
            wid = b["w"] * (1.04 if len(b["src"]) > 1 else 1.12) + 2
            if all(p["al"] in ("left", "justify") for p in b["paras"]):     # 왼쪽 끝은 그대로 두고 오른쪽만 넓힌다
                cx += (wid - b["w"]) / 2 * math.cos(a)
                cy += (wid - b["w"]) / 2 * math.sin(a)
            sh = slide.shapes.add_textbox(Pt(ox + (cx - wid / 2) * s), Pt(oy + (cy - b["h"] / 2) * s), Pt(wid * s), Pt(b["h"] * s))
            sh.rotation = b["angle"]
            tf = sh.text_frame
            tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
            tf.word_wrap = True
            tf.vertical_anchor = MSO_ANCHOR.TOP
            for i, p in enumerate(b["paras"]):
                par = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
                par.alignment = al[p["al"]]
                z = max((r["z"] for r in p["runs"]), default=11)
                par.line_spacing = Pt(round(max(p["lh"], 1) * z * s, 1))
                if i and p["before"] > 0:
                    par.space_before = Pt(p["before"] * s)
                for r in p["runs"]:
                    t = _BAD.sub("", r["t"].replace("\u2028", "\v"))
                    if not t:
                        continue
                    x = par.add_run()
                    x.text = t
                    x.font.size = Pt(min(4000, max(1, round(r["z"] * s, 1))))
                    x.font.bold, x.font.italic, x.font.underline = r["w"] >= 600, bool(r["i"]), bool(r["u"])
                    x.font.color.rgb = RGBColor(*_rgb(r["c"]))
                    x.font.name = r["f"][0]
                    rp = x._r.get_or_add_rPr()
                    ea = rp.makeelement("{http://schemas.openxmlformats.org/drawingml/2006/main}ea", {"typeface": r["f"][0]})
                    rp.append(ea)
                    if r["v"]:
                        rp.set("baseline", "30000" if r["v"] > 0 else "-25000")
                    if r["s"]:
                        rp.set("strike", "sngStrike")
        if progress:
            progress(n + 1, len(pages))
    out.save(target)
    return [target]


_NUMBER = re.compile(r"^[₩$€£¥]?\s?-?\d{1,3}(,\d{3})+(\.\d+)?$|^-?\d+(\.\d+)?$")


def _cell(v):
    v = _BAD.sub("", (v or "").strip())
    if _NUMBER.match(v) and not re.match(r"^-?0\d", v) and len(re.sub(r"\D", "", v)) < 15:
        n = re.sub(r"[^\d.\-]", "", v)
        return float(n) if "." in n else int(n)
    return ("'" + v) if v[:1] == "=" else v


def to_xlsx(doc, pages, target, progress=None):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    wb.remove(wb.active)
    line = Border(*(Side(style="thin", color="BFBFBF"),) * 4)
    for n, pno in enumerate(pages):
        page = doc[pno]
        page.remove_rotation()
        ws = wb.create_sheet(f"{pno + 1}페이지")
        tabs = grids(page)
        areas = [pymupdf.Rect(t.bbox) for t in tabs]
        rest = [ln for ln in tm._merge_same_line(tm._read_lines(page))
                if not any(pymupdf.Point((ln["x0"] + ln["x1"]) / 2, ln["y"] - ln["size"] * .3) in a for a in areas)]
        cols = []                              # 표가 아닌 글은 시작 위치로 열을 나눈다
        for x in sorted(ln["x0"] for ln in rest):
            if not cols or x - cols[-1] > 14:
                cols.append(x)
        blocks = [(a.y0, "tab", t) for a, t in zip(areas, tabs)]
        rows = []
        for ln in sorted(rest, key=lambda i: i["y"]):
            if rows and abs(rows[-1][0]["y"] - ln["y"]) < ln["size"] * .5:
                rows[-1].append(ln)
            else:
                rows.append([ln])
        blocks += [(r[0]["y"] - r[0]["size"], "row", r) for r in rows]
        r = 1
        widths = {}
        for _, kind, v in sorted(blocks, key=lambda b: b[0]):
            if kind == "tab":
                for row in v.extract():
                    for j, c in enumerate(row):
                        cell = ws.cell(r, j + 1, _cell(c))
                        cell.border = line
                        cell.alignment = Alignment(vertical="center", wrap_text="\n" in (c or ""))
                        widths[j + 1] = max(widths.get(j + 1, 0), max(map(_width, (c or "").split("\n"))))
                    r += 1
                r += 1
            else:
                for ln in v:
                    c = max(i for i, x in enumerate(cols) if x <= ln["x0"] + .01) + 1
                    while ws.cell(r, c).value is not None:
                        c += 1
                    cell = ws.cell(r, c, _cell(tm._line_text(ln)))
                    big = ln["size"] >= 14 or any(style_hint(s["font"])[0] >= 600 for s in ln["spans"])
                    if big:
                        cell.font = Font(bold=True, size=min(round(ln["size"]), 24))
                    if tabs or len(v) > 1:
                        widths[c] = max(widths.get(c, 0), min(_width(str(cell.value)), 24))
                r += 1
        for c, w in widths.items():
            ws.column_dimensions[get_column_letter(c)].width = max(9, min(w + 2, 60))
        if progress:
            progress(n + 1, len(pages))
    wb.save(target)
    return [target]


def _width(s):
    return sum(2 if ord(c) > 0x1100 else 1 for c in s)
