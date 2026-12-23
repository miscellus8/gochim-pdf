"""글자 단위 위치를 유지하는 전체 텍스트 검색."""
import re

import pymupdf

_FLAGS = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP

# 개인정보 자동 찾기 규칙
PATTERNS = {
    "주민등록번호": r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\s?[-–]\s?[1-8]\d{6}(?!\d)",
    "전화번호": r"(?<![\d-])(?:\+82[\s-]?)?0?(?:1[016789]|2|[3-6][1-5]|70|50\d?)[\s.)-]{1,2}\d{3,4}[\s.-]\d{4}(?!\d)|(?<!\d)01[016789]\d{7,8}(?!\d)",
    "이메일": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+",
    "신용카드 번호": r"(?<!\d)(?:\d{4}[\s-]){3}\d{4}(?!\d)",
    "계좌번호": r"(?<![\d-])\d{2,6}-\d{2,6}-\d{2,8}(?:-\d{1,3})?(?![\d-])",
    "여권번호": r"(?<![A-Za-z0-9])[MSRODG]\d{3}[A-Z0-9]\d{4}(?![A-Za-z0-9])",
    "운전면허번호": r"(?<!\d)\d{2}-\d{2}-\d{6}-\d{2}(?!\d)",
    "사업자등록번호": r"(?<![\d-])\d{3}-\d{2}-\d{5}(?![\d-])",
}


class Hit:
    __slots__ = ("page", "text", "rects", "context", "kind")

    def __init__(self, page, text, rects, context, kind=""):
        self.page, self.text, self.rects, self.context, self.kind = page, text, rects, context, kind


def reading_order(blocks, turn=None):
    """글 덩어리를 읽는 순서로 세운다: 단이 나뉘면 왼쪽 단부터, 한 단 안에서는 위에서 아래로.

    편집 프로그램이 만든 PDF는 제목이 본문 뒤에 저장되는 등 저장 순서가 읽는 순서와 다른 경우가 많다.
    """
    items = []
    for b in blocks:
        r = pymupdf.Rect(b["bbox"])
        if turn is not None:
            r = (r * turn).normalize()
        if b.get("lines"):
            items.append((r, b))

    def gaps(v, lo, hi):
        """v를 lo~hi 방향으로 훑어 비어 있는 곳의 [(폭, 가운데)]."""
        out, end = [], None
        for r, _ in sorted(v, key=lambda x: x[0][lo]):
            if end is not None and r[lo] > end:
                out.append((r[lo] - end, (r[lo] + end) / 2))
            end = r[hi] if end is None else max(end, r[hi])
        return out

    def split(v, lo, hi, at):
        return [x for x in v if (x[0][lo] + x[0][hi]) / 2 < at], [x for x in v if (x[0][lo] + x[0][hi]) / 2 >= at]

    def columns(v):
        """단을 나누는 세로 빈틈. 양쪽 모두 나란히 놓인 부분이 있어야 단으로 본다."""
        for w, at in sorted(gaps(v, 0, 2), reverse=True):
            if w < 6:
                break
            a, b = split(v, 0, 2, at)
            top = max(min(r.y0 for r, _ in a), min(r.y0 for r, _ in b))
            bot = min(max(r.y1 for r, _ in a), max(r.y1 for r, _ in b))
            if bot - top > 0 and not grid(a, b):
                return a, b
        return None

    def grid(a, b):
        """양쪽 덩어리의 높이가 줄줄이 맞으면 단이 아니라 표의 칸이다. 표는 줄 단위로 읽는다."""
        def prose(v):
            """줄이 단의 폭을 거의 채우는 본문인지."""
            w = max(r.x1 for r, _ in v) - min(r.x0 for r, _ in v)
            return w > 7 * min(r.height for r, _ in v) and sum(r.width > .85 * w for r, _ in v) >= len(v) * .45
        a, b = sorted((a, b), key=len)
        return len(a) > 2 and not (prose(a) and prose(b)) and sum(any(abs(r.y0 - q.y0) < 2 and abs(r.y1 - q.y1) < 2 for q, _ in b) for r, _ in a) >= len(a) * .7

    def rows(v):
        """높이가 겹치는 것끼리 한 줄로 묶어 왼쪽부터 놓는다."""
        out = []
        for x in sorted(v, key=lambda x: x[0].y0):
            r = x[0]
            if out and min(r.y1, out[-1][0][0].y1) - r.y0 > .5 * min(r.height, out[-1][0][0].height):
                out[-1].append(x)
            else:
                out.append([x])
        return [x for row in out for x in sorted(row, key=lambda x: x[0].x0)]

    def walk(v, deep=0):
        if len(v) < 2 or deep > 40:
            return v
        c = columns(v)
        if c:
            return walk(c[0], deep + 1) + walk(c[1], deep + 1)
        cuts = [at for _, at in sorted(gaps(v, 1, 3), key=lambda g: g[1])]
        for at in cuts:                         # 전체 폭 제목 아래에서 단이 나뉘는 곳을 먼저 찾는다
            a, b = split(v, 1, 3, at)
            if columns(b) or columns(a):
                return walk(a, deep + 1) + walk(b, deep + 1)
        return rows(v)
    return [b for _, b in walk(items)]


def page_chars(page):
    """(문자열, 글자별 사각형). 줄 끝은 \\n이고 사각형은 None. 저장된 순서가 아니라 눈으로 읽는 순서로 돌려준다."""
    text, rects = [], []
    for b in reading_order(page.get_text("rawdict", flags=_FLAGS)["blocks"], page.rotation_matrix):
        for ln in b.get("lines", ()):
            for sp in ln["spans"]:
                for c in sp["chars"]:
                    text.append(c["c"][:1] or " ")
                    rects.append(c["bbox"])
            text.append("\n")
            rects.append(None)
    return "".join(text), rects


def build_pattern(query, case=False, whole=False, regex=False):
    if regex:
        pat = query
    else:
        parts = [r"[\s\u00a0]+" if w.isspace() else r"\n?".join(re.escape(c) for c in w)
                 for w in re.findall(r"\s+|\S+", query.strip())]
        pat = "".join(parts)
        if whole:
            pat = rf"(?<!\w){pat}(?!\w)"
    return re.compile(pat, 0 if case else re.I)


def merge_rects(rects):
    out = []
    for r in rects:
        if r is None:
            continue
        r = pymupdf.Rect(r)
        if out:
            p = out[-1]
            v = min(p.y1, r.y1) - max(p.y0, r.y0)
            if v > .6 * min(p.height, r.height) and -r.height < r.x0 - p.x1 < r.height * 1.5:
                out[-1] = p | r
                continue
        out.append(r)
    return out


def find(page, pattern, kind="", chars=None):
    text, rects = chars or page_chars(page)
    out = []
    for m in pattern.finditer(text):
        if m.end() == m.start():
            continue
        a, b = max(text.rfind("\n", 0, m.start()) + 1, m.start() - 24), m.end() + 34
        ctx = text[a:b].replace("\n", " ").strip()
        out.append(Hit(page.number, m.group().replace("\n", ""), merge_rects(rects[m.start():m.end()]), ctx, kind))
    return out


def quick_has(page, query, case):
    """글자 위치를 만들기 전에 그 페이지에 있을 수 있는지 빠르게 거른다."""
    t = re.sub(r"\s+", "", page.get_text("text", flags=_FLAGS))
    q = re.sub(r"\s+", "", query)
    return q in t if case else q.lower() in t.lower()


def find_sensitive(page, kinds):
    chars = page_chars(page)
    out, used = [], []
    for k in kinds:
        for h in find(page, re.compile(PATTERNS[k]), k, chars):
            key = [tuple(r) for r in h.rects]
            if key and not any(pymupdf.Rect(r) in pymupdf.Rect(u) for r in key for u in used):
                used += key
                out.append(h)
    return out
