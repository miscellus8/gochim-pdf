"""표 추출: 선으로 그린 표는 칸 그대로, 선이 없는 표는 글자가 놓인 자리로 줄과 칸을 알아낸다."""
import csv
import re

import pymupdf

_FLAGS = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_MEDIABOX_CLIP


def grids(page, clip=None):
    """선으로 그린 표. 사진 테두리나 글상자 장식처럼 칸 모양만 비슷한 것은 거른다."""
    try:                    # use_layout: 표를 찾자고 300MB짜리 분석기를 불러오지 않는다
        found = [t for t in page.find_tables(clip=clip, use_layout=False).tables if t.row_count > 1 and t.col_count > 1]
    except Exception:       # 표 분석이 안 되는 특이한 쪽
        return []
    if not found:
        return []
    pics = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]
    out = []
    for t in found:
        r = pymupdf.Rect(t.bbox)
        cells = [pymupdf.Rect(c) for row in t.rows for c in row.cells if c]
        words = _words(page, r)
        held = [sum(_mid(w) in c for w in words) for c in cells]
        if len(words) < 4 or sum((p & r).get_area() for p in pics if p.intersects(r)) > .5 * r.get_area():
            continue
        if max(c.get_area() for c in cells) > .6 * r.get_area() or max(held) > .6 * len(words):
            continue                    # 거의 모든 글이 한 칸에 몰려 있으면 표가 아니라 틀이다
        if sum(map(bool, held)) >= .45 * len(cells) or len(cells) >= 20:
            out.append(t)
    return out


def find(page):
    """이 쪽에 선으로 그려진 표의 영역 [Rect]. 넓은 것 안에 든 작은 것은 뺀다."""
    out = []
    for r in sorted((pymupdf.Rect(t.bbox) for t in grids(page)), key=lambda r: -r.get_area()):
        if not any((r & o).get_area() > .8 * r.get_area() for o in out):
            out.append(r)
    return sorted(out, key=lambda r: (r.y0, r.x0))


def extract(page, area):
    """area 안의 표를 [[칸 글자]]로. 글자가 없으면 빈 목록."""
    area = pymupdf.Rect(area)
    words = _words(page, area)
    if not words:
        return []
    best = None
    for t in grids(page, area):
        r = pymupdf.Rect(t.bbox) + (-1, -1, 1, 1)
        n = sum(len(w[4]) for w in words if _mid(w) in r)
        if best is None or n > best[0]:
            best = n, t
    if best and best[0] >= .75 * sum(len(w[4]) for w in words):
        rows = _by_cells(best[1], words)
    else:
        rows = _by_place(words)
    return trim(rows)


def _words(page, area):
    out = []
    for w in page.get_text("words", clip=area, flags=_FLAGS):
        if _mid(w) in area and w[4].strip():
            out.append((*w[:4], w[4].strip()))
    return out


def _mid(w):
    return pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)


def _lines(words):
    """낱말을 줄로 묶는다. [[낱말]]"""
    rows = []
    for w in sorted(words, key=lambda w: (w[1] + w[3]) / 2):
        m = (w[1] + w[3]) / 2
        if rows and m - rows[-1][0] < .5 * min(w[3] - w[1], rows[-1][1]):
            rows[-1][2].append(w)
        else:
            rows.append([m, w[3] - w[1], [w]])
    return [sorted(r[2], key=lambda w: w[0]) for r in rows]


def _join(words):
    """한 칸의 낱말을 글로 잇는다. 줄은 그대로 나눈다."""
    out = []
    for ln in _lines(words):
        t = ln[0][4]
        for a, b in zip(ln, ln[1:]):
            t += (" " if b[0] - a[2] > .12 * (b[3] - b[1]) else "") + b[4]
        out.append(t)
    return "\n".join(out)


def _band(edges, v):
    """v가 들어가는 칸 번호. 맨 앞보다 앞이면 -1, 맨 뒤보다 뒤면 칸 수."""
    if v < edges[0]:
        return -1
    return next((i for i, e in enumerate(edges[1:]) if v < e), len(edges) - 1)


def _by_cells(t, words):
    """선으로 나뉜 칸마다 가운데가 그 안에 든 낱말을 넣는다. 선이 빠져 칸에 들지 못한 글도 가까운 줄과 열에 넣어 하나도 잃지 않는다."""
    cells = [(i, j, pymupdf.Rect(c)) for i, row in enumerate(t.rows) for j, c in enumerate(row.cells) if c is not None]
    grid, left = {}, list(words)
    for i, j, r in cells:
        mine = [w for w in left if _mid(w) in r]
        if mine:
            left = [w for w in left if w not in mine]
            grid.setdefault((i, j), []).extend(mine)
    if left:
        xs = sorted({min((r.x0 for _, k, r in cells if k == j), default=None) for j in {j for _, j, _ in cells}}) + [max(r.x1 for *_, r in cells)]
        js = sorted({j for _, j, _ in cells})
        ys = [min(r.y0 for i, _, r in cells if i == k) for k in sorted({i for i, *_ in cells})] + [max(r.y1 for *_, r in cells)]
        is_ = sorted({i for i, *_ in cells})
        extra = 0
        for ln in _lines(left):
            m = _mid(ln[0]).y
            y = _band(ys, m)
            if y < 0 or y >= len(is_):          # 표 위나 아래에 따로 있는 줄
                extra += 1
                i = -1000 + extra if y < 0 else 1000 + extra
            else:
                i = is_[y]
            for k, w in enumerate(ln):
                if not k or w[0] - ln[k - 1][2] > .6 * (w[3] - w[1]):       # 붙어 있는 낱말은 한 칸에 둔다
                    x = _band(xs, _mid(w).x)
                j = -1 if x < 0 else js[-1] + 1 if x >= len(js) else js[x]
                grid.setdefault((i, j), []).append(w)
    rows = sorted({i for i, _ in grid})
    cols = sorted({j for _, j in grid})
    return [[_join(grid[i, j]) if (i, j) in grid else "" for j in cols] for i in rows]


def _by_place(words):
    """선이 없는 표: 거의 모든 줄에서 비어 있는 세로 띠를 열의 경계로 본다."""
    lines = _lines(words)
    h = sorted(w[3] - w[1] for w in words)[len(words) // 2]
    need = .4 * h if len(lines) > 3 else .9 * h
    loose = len(lines) // 8                     # 여러 열에 걸친 제목 줄은 몇 개까지 봐준다
    marks = sorted([(w[0], 1) for w in words] + [(w[2], -1) for w in words])
    # 세로 위치마다 그곳을 덮는 줄 수를 센다(한 줄에서 낱말은 겹치지 않으므로 낱말 수와 같다)
    gaps, n, start = [], 0, None
    for x, d in marks:
        if n <= loose and start is not None and x - start >= need:
            gaps.append((start, x))
        n += d
        start = x if n <= loose and (start is None or d < 0 and n + 1 > loose) else start if n <= loose else None
    inner = [g for g in gaps if any(w[2] <= g[0] + .5 for w in words) and any(w[0] >= g[1] - .5 for w in words)]
    if len(lines) > 4:                          # 한두 줄만 글이 있는 열은 우연히 벌어진 틈이다
        k = 0
        while k < len(inner):
            a, b = inner[k][1], inner[k + 1][0] if k + 1 < len(inner) else 1e9
            z = inner[k - 1][1] if k else -1e9
            if min(sum(any(p <= _mid(w).x <= q for w in ln) for ln in lines) for p, q in ((a - 1, b + 1), (z - 1, inner[k][0] + 1))) <= max(1, loose):
                inner.pop(k)
            else:
                k += 1
    edges = [min(w[0] for w in words) - 1] + [(a + b) / 2 for a, b in inner] + [max(w[2] for w in words) + 1]
    rows, tops = [], []
    for ln in lines:
        out = [[] for _ in edges[1:]]
        last = None
        for k, w in enumerate(ln):
            j = _band(edges, _mid(w).x)
            if last is not None and any(w[0] < g[1] and w[2] > g[0] for g in inner) and w[0] - ln[k - 1][2] < .6 * h:
                j = last                        # 경계를 가로지르는 글은 앞 칸에 이어 붙인다
            out[j].append(w)
            last = j
        rows.append(out)
        tops.append((min(w[1] for w in ln), max(w[3] for w in ln)))
    # 한 칸이 여러 줄이면 줄 사이가 칸 사이보다 좁다. 두 간격이 뚜렷이 다를 때만 합친다
    space = [b[0] - a[1] for a, b in zip(tops, tops[1:])]
    if len(space) > 2 and max(space) - min(space) > .35 * h:
        cut = (max(space) + min(space)) / 2
        for k in range(len(space) - 1, -1, -1):
            if space[k] < cut and sum(map(bool, rows[k + 1])) < len(edges) - 1 or space[k] < cut and sum(map(bool, rows[k])) < len(edges) - 1:
                rows[k] = [a + b for a, b in zip(rows[k], rows.pop(k + 1))]
    return [[_join(c) if c else "" for c in r] for r in rows]


def trim(rows):
    """완전히 빈 줄과 빈 열을 뺀다."""
    rows = [r for r in rows if any(c.strip() for c in r)]
    if not rows:
        return []
    n = max(map(len, rows))
    rows = [r + [""] * (n - len(r)) for r in rows]
    keep = [j for j in range(n) if any(r[j].strip() for r in rows)]
    return [[r[j].strip() for j in keep] for r in rows]


_NUM = re.compile(r"[-+−△▲]?\s?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s?%?")


def value(text):
    """엑셀에 넣을 값과 표시 형식. 0으로 시작하는 번호나 긴 번호는 글자로 둔다."""
    t = text.strip()
    if not _NUM.fullmatch(t):
        return text, None
    d = re.sub(r"[^\d.]", "", t)
    if len(d.split(".")[0]) > 15 or len(d) > 1 and d[0] == "0" and d[1] != ".":
        return text, None
    v = float(d) if "." in d else int(d)
    if t[0] in "-−△▲":
        v = -v
    dec = len(d.split(".")[1]) if "." in d else 0
    fmt = ("#,##0" if "," in t else "0") + ("." + "0" * dec if dec else "")
    return (v / 100, fmt + "%") if t.endswith("%") else (v, fmt)


def save_xlsx(tables, target, numbers=True):
    """tables: [(시트 이름, 줄들)]"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    wb.remove(wb.active)
    line = Border(*(Side(style="thin", color="BFBFBF"),) * 4)
    used = set()
    for name, rows in tables:
        base = re.sub(r"[\[\]:*?/\\]", " ", name)[:28] or "표"
        k, n = base, 2
        while k in used:
            k, n = f"{base} {n}", n + 1
        used.add(k)
        ws = wb.create_sheet(k)
        for i, row in enumerate(rows, 1):
            for j, c in enumerate(row, 1):
                v, fmt = value(c) if numbers else (c, None)
                cell = ws.cell(i, j)
                cell.value = v if v != "" else None
                if isinstance(v, str):
                    cell.data_type = "s" if v else "n"      # '='로 시작하는 글이 수식이 되지 않게 한다
                if fmt:
                    cell.number_format = fmt
                cell.border = line
                cell.alignment = Alignment(vertical="center", wrap_text="\n" in c)
                if i == 1:
                    cell.font, cell.fill = Font(bold=True), PatternFill("solid", fgColor="EDEFF3")
        for j in range(1, max(map(len, rows)) + 1):
            w = max(sum(2 if ord(x) > 0x1100 else 1 for x in s) for r in rows if j <= len(r) for s in r[j - 1].split("\n"))
            ws.column_dimensions[get_column_letter(j)].width = max(8, min(w + 3, 60))
        ws.freeze_panes = "A2"
    wb.save(target)


def save_csv(rows, target):
    with open(target, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)


def as_tsv(rows):
    """엑셀에 바로 붙여 넣을 수 있는 글."""
    def q(c):
        return '"' + c.replace('"', '""') + '"' if any(x in c for x in '\t\n"') else c
    return "\n".join("\t".join(map(q, r)) for r in rows)
