"""페이지 관리: 자르기, 크기, 회전, 순서, 삽입, 추출, 병합, 분할."""
import re

import pymupdf

SIZES = {"A3": (841.89, 1190.55), "A4": (595.28, 841.89), "A5": (419.53, 595.28), "B4": (728.5, 1031.8), "B5": (515.9, 728.5),
         "Letter": (612, 792), "Legal": (612, 1008), "16:9 슬라이드": (960, 540), "4:3 슬라이드": (720, 540)}


def parse_ranges(text, total):
    """'1-3, 5, 8-' 같은 입력을 0부터 시작하는 페이지 번호 묶음으로 바꾼다."""
    out = []
    for part in re.split(r"[,\s;]+", text.strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d*)\s*[-~]\s*(\d*)|(\d+)", part)
        if not m:
            raise ValueError(f"'{part}'은(는) 페이지 범위로 읽을 수 없습니다.")
        if m.group(3):
            a = b = int(m.group(3))
        else:
            a, b = int(m.group(1) or 1), int(m.group(2) or total)
        if not (1 <= a <= total and 1 <= b <= total):
            raise ValueError(f"'{part}'이(가) 문서 범위(1~{total})를 벗어났습니다.")
        out.append(list(range(a - 1, b)) if a <= b else list(range(a - 1, b - 2, -1)))
    if not out:
        raise ValueError("페이지를 입력해 주세요.")
    return out


def flat_ranges(text, total):
    return list(dict.fromkeys(p for r in parse_ranges(text, total) for p in r))


def crop(doc, pages, rect=None):
    """rect는 화면에 보이는(회전 전) 좌표. None이면 자르기를 되돌린다."""
    for p in pages:
        page = doc[p]
        if rect is None:
            page.set_cropbox(page.mediabox)
            continue
        cb, mb = page.cropbox, page.mediabox
        r = pymupdf.Rect(rect) & pymupdf.Rect(0, 0, cb.width, cb.height)
        if r.width < 5 or r.height < 5:
            continue
        r += (cb.x0, cb.y0, cb.x0, cb.y0)
        page.set_cropbox(r & pymupdf.Rect(mb.x0, 0, mb.x1, mb.height) if mb.y0 == 0 else r)


_NUM = re.compile(r"-?\d*\.?\d+")


def _map_annot(doc, xref, m):
    """주석 좌표를 페이지 내용과 함께 옮긴다."""
    for key in ("Rect", "QuadPoints", "L", "Vertices", "CL", "InkList"):
        t, v = doc.xref_get_key(xref, key)
        if t != "array" or re.search(r"\d+ \d+ R", v):
            continue
        nums = [float(n) for n in _NUM.findall(v)]
        pts = [pymupdf.Point(nums[i], nums[i + 1]) * m for i in range(0, len(nums) - 1, 2)]
        it = iter([c for p in pts for c in p])
        doc.xref_set_key(xref, key, _NUM.sub(lambda _: f"{next(it, 0):.3f}", v))


def resize(doc, pages, width, height, fit=True):
    """페이지 크기를 바꾼다. fit이면 내용도 비율을 유지해 맞추고, 아니면 가운데에 그대로 둔다."""
    from .textmodel import save_models
    for p in pages:
        page = doc[p]
        rot = page.rotation
        w, h = (height, width) if rot in (90, 270) else (width, height)
        cb = page.cropbox
        x0, y1 = cb.x0, page.mediabox.y1 - cb.y0          # PDF 좌표의 왼쪽 위
        y0 = y1 - cb.height
        s = min(w / cb.width, h / cb.height) if fit else 1.0
        m = pymupdf.Matrix(1, 0, 0, 1, -x0, -y0) * pymupdf.Matrix(s, s) * \
            pymupdf.Matrix(1, 0, 0, 1, (w - cb.width * s) / 2, (h - cb.height * s) / 2)
        links = [doc.xref_get_key(page.xref, "Annots")]
        if not page.is_wrapped:
            page.wrap_contents()
        x = page.get_contents()
        head = doc.get_new_xref()
        tail = doc.get_new_xref()
        for n, data in ((head, f"q {' '.join(f'{v:.5f}' for v in m)} cm\n"), (tail, "\nQ")):
            doc.update_object(n, "<<>>")
            doc.update_stream(n, data.encode(), new=1)
        doc.xref_set_key(page.xref, "Contents", "[" + " ".join(f"{i} 0 R" for i in [head, *x, tail]) + "]")
        t, v = links[0]
        if t == "xref":
            v = doc.xref_object(int(v.split()[0]), compressed=True)
        for a in re.findall(r"(\d+) 0 R", v if t != "null" else ""):
            _map_annot(doc, int(a), m)
        for k in ("CropBox", "TrimBox", "BleedBox", "ArtBox"):
            if doc.xref_get_key(page.xref, k)[0] != "null":
                doc.xref_set_key(page.xref, k, "null")
        doc.xref_set_key(page.xref, "MediaBox", f"[0 0 {w:.3f} {h:.3f}]")
        save_models(doc, page, [])


def rotate(doc, pages, deg):
    for p in pages:
        doc[p].set_rotation((doc[p].rotation + deg) % 360)


def delete(doc, pages):
    if len(set(pages)) >= doc.page_count:
        raise ValueError("모든 페이지를 삭제할 수는 없습니다.")
    doc.delete_pages(sorted(set(pages)))


def duplicate(doc, pages):
    for n, p in enumerate(sorted(pages)):
        doc.fullcopy_page(p + n, p + n)


def reorder(doc, order):
    """목차가 가리키는 페이지를 유지하면서 순서를 바꾼다."""
    order = list(order)
    if sorted(order) != list(range(doc.page_count)):
        raise ValueError("페이지 순서가 올바르지 않습니다.")
    toc = doc.get_toc(simple=False)
    where = {old: new for new, old in enumerate(order)}
    doc.select(order)
    for row in toc:
        if row[2] > 0:
            row[2] = where[row[2] - 1] + 1
            if len(row) > 3 and isinstance(row[3], dict):
                row[3]["page"] = row[2] - 1
    if toc:
        doc.set_toc(toc)


def move(doc, pages, before):
    """선택한 페이지들을 before번 페이지 앞으로 옮긴다."""
    sel = sorted(set(pages))
    rest = [p for p in range(doc.page_count) if p not in sel]
    at = sum(1 for p in rest if p < before)
    order = rest[:at] + sel + rest[at:]
    if order == list(range(doc.page_count)):
        return False
    reorder(doc, order)
    return True


def insert_blank(doc, at, width, height, count=1):
    for i in range(count):
        doc.new_page(at + i if at < doc.page_count else -1, width=width, height=height)


def insert_from(doc, src, at, pages=None):
    """다른 PDF의 페이지를 at 위치에 끼워 넣는다."""
    pages = list(range(src.page_count)) if pages is None else pages
    if pages != list(range(src.page_count)):
        src.select(pages)
    doc.insert_pdf(src, start_at=at if at < doc.page_count else -1)
    return len(pages)


def replace(doc, page, src, src_page):
    """한 페이지를 다른 PDF의 페이지로 바꾼다."""
    doc.insert_pdf(src, from_page=src_page, to_page=src_page, start_at=page)
    doc.delete_page(page + 1)


def _extract(src, pages, target):
    d = pymupdf.open()
    try:
        i = 0
        while i < len(pages):               # 이어진 구간은 한 번에 복사해 자원 중복을 줄인다
            j = i
            while j + 1 < len(pages) and pages[j + 1] == pages[j] + 1:
                j += 1
            d.insert_pdf(src, from_page=pages[i], to_page=pages[j], final=j == len(pages) - 1)
            i = j + 1
        d.save(target, garbage=4, deflate=True, use_objstms=1)
    finally:
        d.close()


def extract(src, pages, target):
    _extract(src, pages, target)


def split(src, groups, folder, stem, names=None, progress=None):
    """페이지 묶음마다 새 PDF를 만든다."""
    import os
    out = []
    for n, g in enumerate(groups):
        name = names[n] if names else (f"{g[0] + 1}" if len(g) == 1 else f"{g[0] + 1}-{g[-1] + 1}")
        path = unique(os.path.join(folder, f"{stem}_{name}.pdf"))
        _extract(src, g, path)
        out.append(path)
        if progress:
            progress(n + 1, len(groups))
    return out


def unique(path):
    import os
    if not os.path.exists(path):
        return path
    base, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(f"{base} ({n}){ext}"):
        n += 1
    return f"{base} ({n}){ext}"


def merge(files, target, progress=None):
    """files: [(경로, 암호)] — 파일 이름을 목차 항목으로 넣어 병합한다."""
    import os

    from .convert import images_to_pdf
    from .session import IMAGE_EXT
    out, toc = pymupdf.open(), []
    try:
        for n, (path, pw) in enumerate(files):
            if path.lower().endswith(IMAGE_EXT):
                src = pymupdf.open("pdf", images_to_pdf([path]))
            else:
                src = pymupdf.open(path)
                if src.needs_pass and not src.authenticate(pw or ""):
                    raise ValueError(f"'{os.path.basename(path)}'의 암호가 필요합니다.")
            start = out.page_count
            toc.append([1, os.path.splitext(os.path.basename(path))[0], start + 1])
            toc += [[lv + 1, t, p + start if p > 0 else -1] for lv, t, p in src.get_toc()]
            out.insert_pdf(src)
            src.close()
            if progress:
                progress(n + 1, len(files))
        out.set_toc(toc)
        out.save(target, garbage=4, deflate=True, use_objstms=1)
    finally:
        out.close()
