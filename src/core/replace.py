"""찾아 바꾸기: 글상자 안에서 서식을 유지하며 바꾼다."""
import pymupdf

from . import textmodel as tm


class FontNeeded(Exception):
    """대신 쓸 글꼴을 사용자가 정해야 바꿀 수 있다. need: {글꼴 이름: 쓸 수 없는 글자(없으면 None)}"""

    def __init__(self, need):
        super().__init__("글꼴이 필요합니다")
        self.need = need


def _swap(box, pattern, new, only=None):
    """문단 글자열에서 찾아 바꾼다. only가 있으면 그 번째 것만 바꾼다."""
    done = seen = 0
    for p in box["paras"]:
        text = "".join(r["t"] for r in p["runs"])
        found = list(pattern.finditer(text))
        base = seen
        seen += len(found)
        for k in range(len(found) - 1, -1, -1):
            if only is not None and base + k != only:
                continue
            a, b = found[k].span()
            pos, first = 0, True
            for r in p["runs"]:
                n = len(r["t"])
                s, e = max(a - pos, 0), min(b - pos, n)
                if s < e:
                    r["t"] = r["t"][:s] + (new if first else "") + r["t"][e:]
                    first = False
                pos += n
            done += 1
        p["runs"] = [r for r in p["runs"] if r["t"]] or p["runs"][:1]
    return done


def replace_hits(session, hits, pattern, new):
    """돌려주는 값: (바꾼 수, 바꾸지 못한 수)"""
    doc, chooser = session.doc, session.chooser
    by = {}
    for h in hits:
        by.setdefault(h.page, []).append(h)
    done = skipped = 0
    for n, hs in by.items():
        page = doc[n]
        with tm.unrotated(page):
            left = [pymupdf.Rect(h.rects[0]) for h in hs if h.rects]
            boxes = [b for b in tm.page_boxes(doc, page, chooser) if not tm.is_rtl(b)]
            for b in boxes:
                area = tm.box_rect(b) + (-1, -1, 1, 1)
                mine = [r for r in left if pymupdf.Point((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2) in area]
                if not mine:
                    continue
                total = sum(len(pattern.findall("".join(r["t"] for r in p["runs"]))) for p in b["paras"])
                if not total:
                    continue
                only = None
                if len(mine) < total:           # 하나만 바꿀 때 몇 번째인지 위치 순서로 찾는다
                    from .search import find
                    order = [pymupdf.Rect(x.rects[0]) for x in find(page, pattern)
                             if x.rects and pymupdf.Point((x.rects[0].x0 + x.rects[0].x1) / 2, (x.rects[0].y0 + x.rects[0].y1) / 2) in area]
                    only = next((i for i, r in enumerate(order) if abs(r - mine[0]) < 1), 0)
                chooser.asked.clear()
                tm.remove_box(doc, page, b)
                done += _swap(b, pattern, new, only)
                chooser.complete(b)
                need = {**{n: None for n in b.get("lost", ()) if n not in chooser.swap}, **chooser.asked}
                if need:
                    chooser.asked = {}
                    raise FontNeeded(need)
                tm.write_box(doc, page, b, session.pool, flush=False)
                left = [r for r in left if r not in mine]
            skipped += len(left)
    session.pool.flush()
    return done, skipped

