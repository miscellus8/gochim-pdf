"""두 PDF 비교: 페이지 짝짓기 → 글자·이미지·모양 차이."""
import difflib
import re

import numpy as np
import pymupdf

from .ocr import label_boxes
from .search import merge_rects

_FL = pymupdf.TEXTFLAGS_WORDS


def _info(doc):
    out = []
    for p in doc:
        p.remove_rotation()
        words = [w for w in p.get_text("words", flags=_FL, sort=True)]
        imgs = [(i["digest"], pymupdf.Rect(i["bbox"])) for i in p.get_image_info(hashes=True)]
        out.append({"words": words, "bag": set(w[4] for w in words), "imgs": imgs})
    return out


def _sim(a, b):
    if a["bag"] or b["bag"]:
        return len(a["bag"] & b["bag"]) / max(1, len(a["bag"] | b["bag"]))
    da, db = {i[0] for i in a["imgs"]}, {i[0] for i in b["imgs"]}
    return 1.0 if da == db else .4


def pair_pages(A, B):
    """내용이 비슷한 페이지끼리 순서를 지키며 짝짓는다."""
    n, m = len(A), len(B)
    band = max(30, abs(n - m) + 10)
    S = np.zeros((n + 1, m + 1))
    move = np.zeros((n + 1, m + 1), np.int8)
    for i in range(n + 1):
        for j in range(m + 1):
            best, mv = (0, 0) if i == j == 0 else (-1, 0)
            if i and j and abs(i - j) <= band:
                s = _sim(A[i - 1], B[j - 1])
                v = S[i - 1, j - 1] + (s if s > .12 else .05)
                if v > best:
                    best, mv = v, 1
            if i and S[i - 1, j] > best:
                best, mv = S[i - 1, j], 2
            if j and S[i, j - 1] > best:
                best, mv = S[i, j - 1], 3
            S[i, j], move[i, j] = best, mv
    out, i, j = [], n, m
    while i or j:
        mv = move[i, j]
        if mv == 1:
            i, j = i - 1, j - 1
            out.append((i, j))
        elif mv == 2 or not j:
            i -= 1
            out.append((i, None))
        else:
            j -= 1
            out.append((None, j))
    return out[::-1]


def _r(rects):
    return [[round(v, 1) for v in r] for r in rects]


def _text_diff(a, b):
    ta, tb = [w[4] for w in a], [w[4] for w in b]
    out = []
    for op, i0, i1, j0, j1 in difflib.SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes():
        if op == "equal":
            continue
        if re.sub(r"\s", "", "".join(ta[i0:i1])) == re.sub(r"\s", "", "".join(tb[j0:j1])):
            continue            # 띄어쓰기 단위만 다른 경우
        out.append({"type": {"delete": "del", "insert": "add"}.get(op, "mod"), "a": " ".join(ta[i0:i1]), "b": " ".join(tb[j0:j1]),
                    "ra": _r(merge_rects([w[:4] for w in a[i0:i1]])), "rb": _r(merge_rects([w[:4] for w in b[j0:j1]]))})
    return out


def _image_diff(a, b):
    out = []
    left = list(b)
    for dg, r in a:
        same = next((x for x in left if x[0] == dg and abs(x[1] - r) < 3), None)
        if same:
            left.remove(same)
            continue
        near = next((x for x in left if (x[1] & r).is_valid and abs(x[1] & r) > .5 * abs(r)), None) or \
            next((x for x in left if x[0] == dg), None)
        if near:
            left.remove(near)
            moved = near[0] == dg
            out.append({"type": "img", "a": "이미지 위치·크기 변경" if moved else "이미지 변경", "b": "", "ra": _r([r]), "rb": _r([near[1]])})
        else:
            out.append({"type": "img", "a": "이미지 삭제", "b": "", "ra": _r([r]), "rb": []})
    out += [{"type": "img", "a": "", "b": "이미지 추가", "ra": [], "rb": _r([r])} for _, r in left]
    return out


def _gray(page):
    px = page.get_pixmap(dpi=72, colorspace=pymupdf.csGRAY, annots=True)
    return np.frombuffer(px.samples, np.uint8).reshape(px.height, px.width).astype(np.int16)


def _shape_diff(pa, pb, known):
    """글자·이미지 차이로 설명되지 않는 선·도형·주석 변화."""
    if abs(pa.rect.width - pb.rect.width) > 1 or abs(pa.rect.height - pb.rect.height) > 1:
        return [{"type": "shape", "a": "페이지 크기 변경", "b": "", "ra": [], "rb": []}]
    a, b = _gray(pa), _gray(pb)
    h, w = min(a.shape[0], b.shape[0]) // 8, min(a.shape[1], b.shape[1]) // 8
    d = (np.abs(a[:h * 8, :w * 8] - b[:h * 8, :w * 8]) > 60).reshape(h, 8, w, 8).sum((1, 3)) >= 3
    for r in known:
        x0, y0, x1, y1 = (int(v // 8) for v in r)
        d[max(0, y0 - 1):y1 + 2, max(0, x0 - 1):x1 + 2] = False
    out = []
    for x0, y0, x1, y1 in label_boxes(d)[:40]:
        r = [[x0 * 8, y0 * 8, x1 * 8, y1 * 8]]
        out.append({"type": "shape", "a": "선·도형·모양 변경", "b": "", "ra": r, "rb": r})
    return out


def compare(fa, fb, pa="", pb="", progress=None):
    A, B = pymupdf.open(fa), pymupdf.open(fb)
    for d, p in ((A, pa), (B, pb)):
        if d.needs_pass and not d.authenticate(p):
            raise ValueError("비교할 문서의 암호가 필요합니다.")
    ia, ib = _info(A), _info(B)
    pairs = pair_pages(ia, ib)
    out = []
    for n, (i, j) in enumerate(pairs):
        if i is None or j is None:
            diffs = [{"type": "add" if i is None else "del", "a": "" if i is None else "페이지 전체 삭제",
                      "b": "페이지 전체 추가" if i is None else "", "ra": [] if i is None else [list(A[i].rect)],
                      "rb": [] if j is None else [list(B[j].rect)]}]
        else:
            diffs = _text_diff(ia[i]["words"], ib[j]["words"]) + _image_diff(ia[i]["imgs"], ib[j]["imgs"])
            known = [r for d in diffs for r in d["ra"] + d["rb"]]
            if diffs and any(d["type"] in ("add", "del", "mod") for d in diffs):
                known += [w[:4] for w in ia[i]["words"] + ib[j]["words"]]   # 밀려난 글자는 모양 변경으로 세지 않는다
            diffs += _shape_diff(A[i], B[j], known)
        out.append({"a": i, "b": j, "diffs": diffs})
        if progress:
            progress(n + 1, len(pairs))
    return out
