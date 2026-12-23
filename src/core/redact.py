"""민감한 정보 제거. 덮어쓰기가 아니라 글자·이미지 픽셀·선을 실제 데이터에서 없앤다."""
import re

import pymupdf

from .search import merge_rects, page_chars
from .shows import aside, loosen
from .textmodel import save_models, unrotated


def _squash(s):
    return re.sub(r"\s+", "", s)


def _inside(page, rects):
    """가운데가 영역 안에 있는 글자와 그 자리."""
    text, cr = page_chars(page)
    return [(text[i], pymupdf.Rect(c)) for i, c in enumerate(cr)
            if c is not None and not text[i].isspace() and any(pymupdf.Point((c[0] + c[2]) / 2, (c[1] + c[3]) / 2) in r for r in rects)]


def apply(doc, marks, fill=(0, 0, 0), words=(), clean_meta=True):
    """marks: {페이지: [Rect]}. 돌려주는 값: 남은 글자 목록(비어 있어야 정상)."""
    leftovers = []
    for pno, rects in marks.items():
        page = doc[pno]
        loosen(doc, page)
        with unrotated(page), aside(doc, page):
            for a in list(page.annots() or ()):
                if any(a.rect.intersects(r) for r in rects):
                    page.delete_annot(a)
            for w in list(page.widgets() or ()):
                if any(w.rect.intersects(r) for r in rects):
                    page.delete_widget(w)
            for r in rects:
                dx, dy = min(r.width * .02, .4), min(r.height * .14, 1.6)
                page.add_redact_annot(r + (dx, dy, -dx, -dy), cross_out=False)
            page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS, graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
                                  text=pymupdf.PDF_REDACT_TEXT_REMOVE)
            left = _inside(page, rects)
            for k in (.3, .1, 0):                          # 표시한 곳 가장자리에 걸쳐 남은 글자는 글자 자리를 직접 짚어 마저 없앤다
                if not left:
                    break
                for _, c in left:
                    page.add_redact_annot((c.x0 + c.width * .3, c.y0 + c.height * k, c.x1 - c.width * .3, c.y1 - c.height * k), cross_out=False)
                loosen(doc, page)
                page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE, text=pymupdf.PDF_REDACT_TEXT_REMOVE)
                left = _inside(page, rects)
            leftovers += [t for t, _ in left]
            if fill is not None:
                sh = page.new_shape()
                for r in rects:
                    sh.draw_rect(r)
                sh.finish(fill=fill, color=None, width=0)
                sh.commit()
        save_models(doc, page, [])                      # 편집용으로 저장해 둔 원문도 제거
        for key in ("Thumb", "PieceInfo", "Metadata"):
            if doc.xref_get_key(page.xref, key)[0] != "null":
                doc.xref_set_key(page.xref, key, "null")
    cat = doc.pdf_catalog()
    for key in ("StructTreeRoot", "MarkInfo"):          # 태그 구조에 남은 대체 텍스트
        if doc.xref_get_key(cat, key)[0] != "null":
            doc.xref_set_key(cat, key, "null")
    keys = {_squash(w).lower() for w in words if len(_squash(w)) > 1}
    if keys:
        toc = doc.get_toc(simple=False)
        hit = False
        for row in toc:
            if any(k in _squash(row[1]).lower() for k in keys):
                row[1] = "(삭제된 항목)"
                hit = True
        if hit:
            doc.set_toc(toc)
        meta = dict(doc.metadata)
        bad = [k for k, v in meta.items() if v and any(w in _squash(v).lower() for w in keys)]
        if bad:
            for k in bad:
                meta[k] = ""
            doc.set_metadata(meta)
    if clean_meta:
        doc.set_metadata({})
        doc.del_xml_metadata()
    return leftovers


__all__ = ["apply", "merge_rects"]
