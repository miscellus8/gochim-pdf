"""본문보다 큰 글자를 제목으로 보고 목차를 만든다."""
import re
from collections import Counter

from . import textmodel as tm


def detect_headings(doc, limit=400):
    count, cand = Counter(), []
    for page in doc:
        for g in tm._group(tm._merge_same_line(tm._read_lines(page))):
            t = " ".join(tm._line_text(ln).strip() for ln in g)
            z = round(g[0]["size"] * 2) / 2
            count[z] += len(t)
            if len(g) <= 2 and 1 < len(t) <= 80 and re.search(r"\w", t) and not g[0]["ang"]:
                bold = any(s["flags"] & 16 or "bold" in s["font"].lower() for s in g[0]["spans"])
                cand.append((page.number + 1, g[0]["y"], z, bold, re.sub(r"\s+", " ", t)))
    if not count:
        return []
    body = count.most_common(1)[0][0]
    seen = Counter(c[4] for c in cand)
    keep = [c for c in cand if (c[2] >= body * 1.18 or c[3] and c[2] >= body * 1.05) and seen[c[4]] < max(3, doc.page_count * .4)]
    sizes = sorted({c[2] for c in keep}, reverse=True)[:4]
    out = []
    for p, _, z, _, t in sorted(keep, key=lambda c: (c[0], c[1])):
        if z in sizes:
            lv = sizes.index(z) + 1
            out.append([min(lv, out[-1][0] + 1 if out else 1), t, p])
    return out[:limit]
