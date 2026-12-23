"""페이지 내용 스트림을 해석해 그림(이미지)의 위치를 직접 바꾸거나 지운다."""
import re

import pymupdf

from .textmodel import _res_set, append_content

_TOKEN = re.compile(
    rb"%[^\r\n]*|\((?:\\.|[^\\()]|\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\))*\)|<<|>>|<[0-9A-Fa-f\s]*>|/[^\s/<>\[\](){}%]*|"
    rb"[\[\]{}]|[^\s/<>\[\](){}%]+", re.S)
_WS = b" \r\n\t\0\f"


def _ops(data):
    """(연산자, 피연산자, 시작, 끝)를 차례로 돌려준다. 인라인 이미지는 통째로 건너뛴다."""
    pos, args, start = 0, [], None
    while True:
        m = _TOKEN.search(data, pos)
        if not m:
            return
        t = m.group()
        pos = m.end()
        if t[:1] == b"%":
            continue
        if start is None:
            start = m.start()
        if t == b"BI":
            i = data.find(b"ID", pos)
            j = i + 2
            while True:
                j = data.find(b"EI", j)
                if j < 0:
                    return
                if data[j - 1:j] in (b"\n", b"\r", b" ") and (j + 2 >= len(data) or data[j + 2:j + 3] in (b"\n", b"\r", b" ", b"")):
                    break
                j += 2
            pos = j + 2
            yield b"BI", [], start, pos
            args, start = [], None
            continue
        if re.match(rb"[A-Za-z'\"]", t) and t not in (b"true", b"false", b"null"):
            yield t, args, start, pos
            args, start = [], None
        else:
            args.append(t)


class ImageRef:
    """페이지에 그려진 이미지 하나. bbox는 회전하지 않은 페이지 좌표."""
    __slots__ = ("name", "xref", "ctm", "bbox", "start", "end", "nested")

    def __init__(self, name, xref, ctm, bbox, start, end, nested=False):
        self.name, self.xref, self.ctm, self.bbox, self.start, self.end, self.nested = name, xref, ctm, bbox, start, end, nested


def merged_stream(doc, page):
    """내용 스트림을 하나로 합쳐 (xref, 데이터)를 돌려준다."""
    xs = page.get_contents()
    if not xs:
        return None, b""
    if len(xs) > 1:
        data = b"\n".join(doc.xref_stream(x) or b"" for x in xs)
        x = doc.get_new_xref()
        doc.update_object(x, "<<>>")
        doc.update_stream(x, data, new=1)
        doc.xref_set_key(page.xref, "Contents", f"{x} 0 R")
        return x, data
    return xs[0], doc.xref_stream(xs[0]) or b""


def list_images(doc, page):
    """선택할 수 있는 이미지 목록(그려진 순서)."""
    data = b"\n".join(doc.xref_stream(x) or b"" for x in page.get_contents())
    names = {i[7]: (i[0], i[9]) for i in page.get_images(full=True)}
    ctm, stack, out = pymupdf.Matrix(1, 1), [], []
    for op, args, st, en in _ops(data):
        if op == b"q":
            stack.append(ctm)
        elif op == b"Q":
            ctm = stack.pop() if stack else ctm
        elif op == b"cm" and len(args) >= 6:
            try:
                ctm = pymupdf.Matrix(*map(float, args[-6:])) * ctm
            except ValueError:
                pass
        elif op == b"Do" and args:
            n = args[-1][1:].decode("latin-1")
            if n in names and not names[n][1]:
                r = pymupdf.Rect(0, 0, 1, 1) * ctm * page.transformation_matrix
                out.append(ImageRef(n, names[n][0], ctm, r, st, en))
    direct = {i.xref for i in out}
    for info in doc[page.number].get_image_info(xrefs=True):    # 다른 그림 묶음 안에 든 이미지
        r = pymupdf.Rect(info["bbox"])
        if info["xref"] and info["xref"] not in direct and r.is_valid and not r.is_empty:
            out.append(ImageRef("", info["xref"], None, r, 0, 0, True))
    return out


def _find(doc, page, ref):
    for i in list_images(doc, page):
        if i.name == ref.name and i.xref == ref.xref and abs(i.bbox - ref.bbox) < 1:
            return i
    return None


def _splice(doc, page, ref, new):
    x, data = merged_stream(doc, page)
    cur = _find(doc, page, ref)
    if cur is None:
        return False
    doc.update_stream(x, data[:cur.start] + new + data[cur.end:], new=1)
    return True


def delete_image(doc, page, ref):
    if ref.nested:
        page.add_redact_annot(ref.bbox, cross_out=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_REMOVE, graphics=0, text=pymupdf.PDF_REDACT_TEXT_NONE)
        return True
    return _splice(doc, page, ref, b" ")


def place_image(doc, page, ref, rect):
    """이미지를 새 사각형 위치로 옮기거나 크기를 바꾼다."""
    rect = pymupdf.Rect(rect)
    if ref.nested:
        info = doc.extract_image(ref.xref)
        delete_image(doc, page, ref)
        page.insert_image(rect, stream=info["image"], keep_proportion=False)
        return True
    old = ref.bbox
    move = pymupdf.Matrix(1, 0, 0, 1, -old.x0, -old.y0) * pymupdf.Matrix(rect.width / old.width, rect.height / old.height) \
        * pymupdf.Matrix(1, 0, 0, 1, rect.x0, rect.y0)
    t = page.transformation_matrix
    target = ref.ctm * t * move * ~t           # 새 전체 변환
    local = target * ~ref.ctm                  # 현재 좌표계 안에서 필요한 변환
    m = " ".join(f"{v:.6f}" for v in local)
    return _splice(doc, page, ref, f"q {m} cm /{ref.name} Do Q".encode())


def replace_image(doc, page, ref, stream):
    """같은 자리에 다른 이미지를 넣는다(가로세로 비율 유지)."""
    box = ref.bbox
    delete_image(doc, page, ref)
    page.insert_image(box, stream=stream, keep_proportion=True)
    return True


__all__ = ["ImageRef", "list_images", "delete_image", "place_image", "replace_image", "append_content", "_res_set"]
