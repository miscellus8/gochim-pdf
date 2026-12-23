"""텍스트 상자 모델: PDF 글자 → 문단 상자 → 편집용 문서 → 다시 PDF.

상자 좌표는 '회전하지 않은 페이지' 기준 포인트(pt)이고 y는 아래로 증가한다.
화면 편집기와 PDF 저장이 같은 BoxLayout을 쓰므로 보이는 그대로 저장된다.
"""
import json
import math
import re
import statistics
import uuid
import zlib
from collections import Counter, OrderedDict

import pymupdf
from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import (QAbstractTextDocumentLayout, QBrush, QColor, QFont, QFontMetricsF, QGuiApplication, QPen, QTextBlockFormat,
                           QTextCharFormat, QTextCursor, QTextDocument, QTextFormat, QTextLayout, QTextOption)

from . import fonts
from .shows import aside, loosen

K = 8                       # 배치 정밀도(1pt = 8단위)
ASC = 0.88                  # 첫 줄 기준선 위치(글자 크기 대비)
DSC = 0.26
P_SIZE = QTextFormat.UserProperty + 1
P_SHIFT = QTextFormat.UserProperty + 2      # 위(+1)/아래(-1) 첨자
P_BOLD = QTextFormat.UserProperty + 3       # 굵은 글꼴이 없어 윤곽선으로 대신한 상태
P_SCALE = QTextFormat.UserProperty + 5      # 첨자 크기 비율
P_RAISE = QTextFormat.UserProperty + 6      # 첨자 높이(글자 크기 대비, 위가 +)
P_LH = QTextFormat.UserProperty + 4         # 문단 줄 간격(배수)
P_UO = QTextFormat.UserProperty + 8         # 밑줄 위치(기준선에서 아래로, 글자 크기 대비)
P_BASE = QTextFormat.UserProperty + 9       # 대체 글꼴로 그린 글자의 본래 글꼴("이름|굵기|기울임")
P_EOL = QTextFormat.UserProperty + 7        # 원본에서 줄이 끝난 글자("번호|줄 간격 보정|그 줄의 글")
SUB_SCALE = 0.62
RAISE = {1: .36, -1: -.14}

FLAGS = (pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_COLLECT_STYLES | pymupdf.TEXT_MEDIABOX_CLIP
         | pymupdf.TEXT_CID_FOR_UNKNOWN_UNICODE | pymupdf.TEXT_ACCURATE_BBOXES * 0)
_HANGUL = re.compile("[\u1100-\u11ff\u3130-\u318f\uac00-\ud7a3]")
_CJK = re.compile("[\u1100-\u11ff\u3000-\u30ff\u3130-\u318f\u3400-\u9fff\uac00-\ud7a3\uff00-\uffef]")
# 줄 끝 공백이 저장되지 않은 PDF에서 어절이 끝났는지 짐작할 때 쓰는 조사·어미
_WORD_END = set("은는이가을를의에로와과도만서며고면게록나다요지등및수할한된될여해인적것때중후전내외간용별즉또각그든럼함음임됨데네죠써야랑없있두세네몇타년월억원명개회차번건량률액")
_BULLET = re.compile(r"^\s*([•‣◦▪■□●○◆◇▶▷★☆※\-–—·]\s|\(?\d{1,3}[.)]\s|[가나다라마바사아자차카타파하][.)]\s|[①-⑳]|제\s?\d+\s?[조장절항])")

pymupdf.TOOLS.set_subset_fontnames(True)


# ───────────────────────── 글자 서식 ─────────────────────────
def new_run(text="", **kw):
    r = {"t": text, "f": ["Malgun Gothic"], "z": 11.0, "w": 400, "i": 0, "u": 0, "s": 0, "v": 0,
         "c": "#000000", "a": 1.0, "ls": 0.0, "hs": 100}
    r.update(kw)
    return r


def new_para(**kw):
    p = {"al": "left", "lh": 1.5, "before": 0.0, "after": 0.0, "indent": 0.0, "left": 0.0, "runs": []}
    p.update(kw)
    return p


def new_box(x, y, w, h=0, **kw):
    b = {"id": uuid.uuid4().hex[:12], "x": x, "y": y, "w": w, "h": h, "angle": 0.0, "valign": "top", "word": 1, "paras": []}
    b.update(kw)
    return b


def _dpi():
    s = QGuiApplication.primaryScreen()
    return s.logicalDotsPerInchY() if s else 96.0


def _has_bold(families, weight, italic):
    """요청한 굵기에 가까운 글꼴이 실제로 있는지."""
    from PySide6.QtGui import QFontDatabase
    if weight < 600 or not families:
        return True
    fam = families[0]
    return any(QFontDatabase.weight(fam, st) >= 600 for st in QFontDatabase.styles(fam))


def shift_of(f):
    """첨자의 (크기 비율, 올림 비율). 첨자가 아니면 (1, 0)."""
    s = int(f.property(P_SHIFT) or 0)
    if not s:
        return 1.0, 0.0
    return float(f.property(P_SCALE) or SUB_SCALE), float(f.property(P_RAISE) or RAISE[s])


def finish_format(f):
    """크기·첨자·가짜 굵게 등 서로 묶인 속성을 맞춘다. 서식을 바꾼 뒤 항상 부른다."""
    z = float(f.property(P_SIZE) or 11)
    shift = int(f.property(P_SHIFT) or 0)
    k, up = shift_of(f)
    f.setFontPointSize(max(z * k * K * 72 / _dpi(), .5))
    if shift:
        f.setBaselineOffset(100 * up * z * K / max(QFontMetricsF(f.font()).height(), 1))
    else:
        f.clearProperty(QTextFormat.TextBaselineOffset)
        f.clearProperty(P_SCALE)
        f.clearProperty(P_RAISE)
    fams = f.fontFamilies() or []
    fake = not _has_bold(list(fams), int(f.fontWeight()), f.fontItalic())
    f.setProperty(P_BOLD, 1 if fake else 0)
    if fake:
        f.setTextOutline(QPen(f.foreground().color(), z * K * .035, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    else:
        f.clearProperty(QTextFormat.TextOutline)
    return f


def run_format(r):
    f = QTextCharFormat()
    f.setFontFamilies(list(r["f"]))
    f.setProperty(P_SIZE, float(r["z"]))
    f.setProperty(P_SHIFT, int(r["v"]))
    if r["v"] and r.get("vk"):
        f.setProperty(P_SCALE, float(r["vk"][0]))
        f.setProperty(P_RAISE, float(r["vk"][1]))
    f.setFontWeight(int(r["w"]))
    f.setFontItalic(bool(r["i"]))
    f.setFontUnderline(bool(r["u"]))
    f.setFontStrikeOut(bool(r["s"]))
    f.setFontHintingPreference(QFont.PreferNoHinting)
    f.setFontLetterSpacingType(QFont.AbsoluteSpacing)
    f.setFontLetterSpacing(r["ls"] * K)
    f.setFontStretch(int(r["hs"]))
    if r.get("uo"):
        f.setProperty(P_UO, float(r["uo"]))
    if r.get("eol"):
        f.setProperty(P_EOL, r["eol"])
    if r.get("bf"):
        f.setProperty(P_BASE, r["bf"])
    c = QColor(r["c"])
    c.setAlphaF(max(0.0, min(1.0, r["a"])))
    f.setForeground(QBrush(c))
    return finish_format(f)


def format_run(f, text=""):
    c = f.foreground().color() if f.hasProperty(QTextFormat.ForegroundBrush) else QColor("black")
    r = {"t": text, "f": list(f.fontFamilies() or ["Malgun Gothic"]), "z": round(float(f.property(P_SIZE) or 11), 3),
            "w": int(f.fontWeight()) or 400, "i": int(f.fontItalic()), "u": int(f.fontUnderline()), "s": int(f.fontStrikeOut()),
            "v": int(f.property(P_SHIFT) or 0), "c": c.name(), "a": round(c.alphaF(), 3),
            "ls": round(f.fontLetterSpacing() / K, 4), "hs": int(f.fontStretch()) or 100}
    if r["v"] and f.property(P_SCALE):
        r["vk"] = [float(f.property(P_SCALE)), float(f.property(P_RAISE))]
    if f.property(P_UO):
        r["uo"] = f.property(P_UO)
    if f.property(P_EOL):
        r["eol"] = f.property(P_EOL)
    if f.property(P_BASE):
        r["bf"] = f.property(P_BASE)
    return r


_AL = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight, "justify": Qt.AlignJustify}
_AL_REV = {int(v.value): k for k, v in _AL.items()}


def para_format(p):
    f = QTextBlockFormat()
    f.setAlignment(_AL[p["al"]])
    f.setProperty(P_LH, float(p["lh"]))
    f.setTopMargin(p["before"] * K)
    f.setBottomMargin(p["after"] * K)
    f.setTextIndent(p["indent"] * K)
    f.setLeftMargin(p["left"] * K)
    return f


def format_para(f):
    al = int(f.alignment().value) & 0xF
    return new_para(al=_AL_REV.get(al, "left"), lh=round(float(f.property(P_LH) or 1.5), 3), before=round(f.topMargin() / K, 2),
                    after=round(f.bottomMargin() / K, 2), indent=round(f.textIndent() / K, 2), left=round(f.leftMargin() / K, 2))


# ───────────────────────── 배치 ─────────────────────────
class BoxLayout(QAbstractTextDocumentLayout):
    """한글 단어 줄바꿈·줄 간격·세로 정렬을 직접 계산하는 문서 배치기."""

    def __init__(self, doc, box):
        super().__init__(doc)
        self.width = box["w"] * K
        self.min_h = box["h"] * K
        self.word = bool(box.get("word", 1))
        self.grow = box.get("grow", 0) * K      # 한 줄 상자: 이 폭까지는 줄을 바꾸지 않고 늘어난다
        self.valign = box["valign"]
        self.lines = []          # (block, line index, 기준선 y)
        self.content_h = 0
        self.offset = 0
        self._busy = False
        self._eol = {}           # 원본 줄 번호 -> 처음 배치했을 때의 폭

    # Qt가 요구하는 함수들
    def pageCount(self):
        return 1

    def documentSize(self):
        return QSizeF(self.width, max(self.content_h, self.min_h, K))

    def frameBoundingRect(self, frame):
        return QRectF(QPointF(0, 0), self.documentSize())

    def blockBoundingRect(self, block):
        lay = block.layout()
        if not block.isValid() or lay is None or not lay.lineCount():
            return QRectF()
        return QRectF(0, 0, self.width, lay.boundingRect().height()).translated(lay.position())

    def documentChanged(self, pos, removed, added):
        self.relayout()

    def hitTest(self, point, accuracy):
        best = None
        for block, i, _ in self.lines:
            lay = block.layout()
            if i >= lay.lineCount():
                continue
            ln = lay.lineAt(i)
            top = lay.position().y() + ln.y()
            best = (block, ln)
            if point.y() < top + ln.height():
                break
        if not best:
            return 0
        block, ln = best
        r = ln.xToCursor(point.x() - block.layout().position().x())
        return block.position() + (r[0] if isinstance(r, tuple) else r)

    def draw(self, painter, ctx):
        block = self.document().begin()
        while block.isValid():
            lay = block.layout()
            base = block.position()
            sel = []
            for s in ctx.selections:
                a, b = s.cursor.selectionStart() - base, s.cursor.selectionEnd() - base
                if b > 0 and a < block.length():
                    fr = QTextLayout.FormatRange()
                    fr.start, fr.length = max(a, 0), min(b, block.length()) - max(a, 0)
                    fr.format = s.format
                    sel.append(fr)
            lay.draw(painter, QPointF(0, 0), sel)
            c = ctx.cursorPosition
            if c < -1:
                c = lay.preeditAreaPosition() - (c + 2) if lay.preeditAreaText() else -1
            elif c >= 0:
                c = c - base if base <= c < base + block.length() else -1
            if c >= 0:
                self._caret(painter, lay, c)
            block = block.next()

    def _caret(self, painter, lay, c):
        ln = lay.lineForTextPosition(c)
        if not ln.isValid():
            return
        x = ln.cursorToX(c)
        x = x[0] if isinstance(x, tuple) else x
        painter.fillRect(QRectF(x, lay.position().y() + ln.y(), K * 1.1, ln.height()), QColor("#0a7aff"))

    # 배치 계산
    def set_geometry(self, w, h=None):
        self.width = w * K
        self.grow = 0
        if h is not None:
            self.min_h = h * K
        self.relayout()

    def relayout(self):
        if self._busy:
            return
        self._busy = True
        self.lines = []
        room, widest = max(self.width, self.grow), 0.0
        opt = QTextOption()
        opt.setUseDesignMetrics(True)
        opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        base, first, rows = 0.0, True, []
        block = self.document().begin()
        last_z = 11 * K
        while block.isValid():
            bf = block.blockFormat()
            lay = block.layout()
            al = int(bf.alignment().value) & 0xF
            just = al == int(Qt.AlignJustify.value)
            opt.setAlignment(Qt.AlignJustify if just else Qt.AlignLeft)
            opt.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere if self.word else QTextOption.WrapAnywhere)
            lay.setTextOption(opt)
            text = block.text()
            pre = lay.preeditAreaText()
            if pre:
                p = lay.preeditAreaPosition()
                text = text[:p] + pre + text[p:]
            sizes, ends = self._sizes(block)
            synced = not pre        # 원본과 같은 자리에서 줄이 시작했는지
            lh = float(bf.property(P_LH) or 1.5)
            left = bf.leftMargin()
            lay.setPosition(QPointF(0, 0))
            lay.beginLayout()
            i = 0
            while True:
                ln = lay.createLine()
                if not ln.isValid():
                    break
                x0 = left + (bf.textIndent() if i == 0 else 0)
                avail = max(room - x0, K)
                ln.setLineWidth(avail)
                st, n = ln.textStart(), ln.textLength()
                keep, pitch = self._original_line(ln, text, st, ends, avail, just) if synced and ends else (0, 1)
                if keep:
                    self._cut(ln, keep, avail)
                    n = keep
                elif st + n < len(text):
                    cut = (self._word_cut if self.word else self._char_cut)(text, st, n)
                    if cut != n:
                        self._cut(ln, cut, avail)
                        n = cut
                synced = not pre and any(e[0] == st + n for e in ends)
                z = max((s for a, b, s in sizes if a < st + max(n, 1) and b > st), default=sizes[-1][2])
                last_z = z
                if first:
                    base = bf.topMargin() + ASC * z
                    first = False
                else:
                    base += lh * z * (pitch if i else 1) + (bf.topMargin() if i == 0 else 0)
                x = x0
                if al in (int(Qt.AlignHCenter.value), int(Qt.AlignRight.value)):
                    free = avail - ln.naturalTextWidth()
                    x += free / 2 if al == int(Qt.AlignHCenter.value) else free
                rows.append((block, i, base, x))
                widest = max(widest, x0 + ln.naturalTextWidth())
                ln.setPosition(QPointF(x, base - ln.ascent()))
                i += 1
            lay.endLayout()
            base += bf.bottomMargin()
            block = block.next()
        self.content_h = base + DSC * last_z
        if self.grow:
            self.width = max(widest + K * .5, 4 * K)
        spare = max(self.min_h - self.content_h, 0)
        self.offset = spare / 2 if self.valign == "middle" else spare if self.valign == "bottom" else 0
        for b, i, y, x in rows:
            if self.offset:
                ln = b.layout().lineAt(i)
                ln.setPosition(QPointF(x, y + self.offset - ln.ascent()))
            self.lines.append((b, i, y + self.offset))
        self._busy = False
        self.documentSizeChanged.emit(self.documentSize())
        self.update[QRectF].emit(QRectF(0, 0, 1e9, 1e9))

    @staticmethod
    def _cut(ln, n, avail):
        """줄을 n글자에서 끊는다. 폭을 조금 넘는 줄은 Qt가 한 글자를 더 내려보내지 않게 그 줄의 폭을 준다.

        폭을 아예 주지 않으면 양쪽 맞춤에서 글자 사이가 끝없이 벌어진다.
        """
        ln.setNumColumns(n)
        ln.setNumColumns(n, max(avail, ln.naturalTextWidth() + 1))
        return ln

    def _original_line(self, ln, text, st, ends, avail, just):
        """고치지 않은 줄은 원본과 같은 곳에서 끊는다. 돌려주는 값: (글자 수, 줄 간격 보정). 글자 수가 0이면 새로 배치."""
        for e, key in ends:
            if e <= st:
                continue
            no, pitch, was = key.split("|", 2)
            if e - st > 600:
                break
            ln.setNumColumns(e - st)
            w = ln.naturalTextWidth()
            same = text[st:e] == was
            if same:
                first = self._eol.setdefault(no, w)
                ok = abs(w - first) < first * .012      # 글자 크기 등이 바뀌면 다시 배치
            else:
                ok = just and .9 * avail < w < 1.004 * avail    # 조금 고친 줄은 띄어쓰기 폭으로 흡수
            if ok:
                return e - st, float(pitch)
            break
        ln.setLineWidth(avail)
        return 0, 1

    @staticmethod
    def _sizes(block):
        """[(시작, 끝, 크기)], [(원본 줄이 끝난 위치, 표시)]"""
        out, ends = [], []
        it = block.begin()
        while not it.atEnd():
            fr = it.fragment()
            a = fr.position() - block.position()
            out.append((a, a + fr.length(), float(fr.charFormat().property(P_SIZE) or 11) * K))
            key = fr.charFormat().property(P_EOL)
            if key:
                ends = [x for x in ends if x[1] != key] + [(a + fr.length(), key)]
            it += 1
        return out or [(0, 1, float(block.charFormat().property(P_SIZE) or 11) * K)], ends

    @staticmethod
    def _char_cut(text, st, n):
        """한글은 글자 단위로, 영어·숫자는 단어 단위로 끊는다."""
        e = st + n
        if text[e - 1] == "\u2028":
            return n
        if text[e].isspace():                   # 줄 끝 공백은 윗줄에 둔다
            while e < len(text) and text[e] == " ":
                e += 1
            return e - st
        k = e
        if text[k] in ".,!?)]}%:;’”」』》":
            k -= 1
        while k > st and text[k - 1].isascii() and text[k].isascii() and not text[k - 1].isspace() and text[k - 1] != "-":
            k -= 1
        return k - st if k > st else n

    @staticmethod
    def _word_cut(text, st, n):
        """한글 단어 중간에서 끊긴 줄을 앞 공백까지 당긴다."""
        e = st + n
        a, b = text[e - 1], text[e]
        if a.isspace() or b.isspace() or a == "\u2028" or not (_HANGUL.match(a) or _HANGUL.match(b)):
            return n
        k = e - 1
        while k > st and not text[k - 1].isspace():
            k -= 1
        return k - st if k > st else n


def build_document(box):
    doc = QTextDocument()
    doc.setUndoRedoEnabled(False)
    doc.setDocumentMargin(0)
    cur = QTextCursor(doc)
    cur.beginEditBlock()
    for i, p in enumerate(box["paras"] or [new_para(runs=[new_run()])]):
        runs = p["runs"] or [new_run()]
        cf = run_format(runs[0])
        if i:
            cur.insertBlock(para_format(p), cf)
        else:
            cur.setBlockFormat(para_format(p))
            cur.setBlockCharFormat(cf)
        for r in runs:
            if r["t"]:
                cur.insertText(r["t"], run_format(r))
    cur.endEditBlock()
    lay = BoxLayout(doc, box)
    doc.setDocumentLayout(lay)
    doc._layout = lay           # 파이썬 쪽 참조 유지
    lay.relayout()
    doc.setUndoRedoEnabled(True)
    return doc


def read_document(doc, box):
    """편집한 문서를 상자 모델로 되돌린다."""
    out = dict(box)
    out["w"] = round(doc._layout.width / K, 3)
    out["paras"] = []
    b = doc.begin()
    while b.isValid():
        p = format_para(b.blockFormat())
        it = b.begin()
        while not it.atEnd():
            fr = it.fragment()
            p["runs"].append(format_run(fr.charFormat(), fr.text()))
            it += 1
        if not p["runs"]:
            p["runs"] = [format_run(b.charFormat())]
        out["paras"].append(p)
        b = b.next()
    return out


def box_text(box):
    return "\n".join("".join(r["t"] for r in p["runs"]) for p in box["paras"])


def _squash(s):
    return re.sub(r"\s+", "", s)


# ───────────────────────── PDF에서 읽기 ─────────────────────────
def _rot(p, a):
    c, s = math.cos(a), math.sin(a)
    return (p[0] * c - p[1] * s, p[0] * s + p[1] * c)


def _missing_spaces(spans):
    """글자 사이가 유난히 벌어졌는데 공백이 없으면 넣어 준다."""
    flat = [(s, c) for s in spans for c in s["chars"]]
    gap = [b[1][1] - a[1][1] - a[1][3] for a, b in zip(flat, flat[1:])]
    solid = [g for g, (_, a), (_, b) in zip(gap, flat, flat[1:]) if not a[0].isspace() and not b[0].isspace()]
    if not solid:
        return
    limit = max(statistics.median(solid), 0) * 2 + .28 * flat[0][0]["size"]
    for i in range(len(gap) - 1, -1, -1):
        (s, a), (_, b) = flat[i], flat[i + 1]
        if gap[i] > limit and not a[0].isspace() and not b[0].isspace():
            k = next(j for j, c in enumerate(s["chars"]) if c is a)
            s["chars"].insert(k + 1, (" ", a[1] + a[3], a[2], gap[i]))


_PLAIN = {"\t": " ", "\u00a0": " ", "\u00ad": "-"}


def _loosen_joined(chars, size):
    """합자를 풀면 둘째 글자부터 모두 합자의 끝자리에 놓인다. 글자마다 제 폭만큼 자리를 되돌린다."""
    i = 1
    while i < len(chars):
        j = i
        while j < len(chars) and chars[j][0] in "fijlt" and chars[j][3] > .1 * size and (j + 1 == len(chars) or chars[j + 1][1] - chars[j][1] < .02 * size):
            j += 1
        first = chars[i - 1]
        own = sum(c[3] for c in chars[i:j])
        if j > i and first[0] in "ft" and first[3] > own + .1 * size:
            x = first[1]
            w = first[3] - own
            chars[i - 1] = (first[0], x, first[2], w)
            for k in range(i, j):
                x += w
                w = chars[k][3]
                chars[k] = (chars[k][0], x, chars[k][2], w)
        i = max(j, i) + 1


def _squeezed(sp, size):
    """장평이 적용된 글인지. 글자 칸의 위쪽과 아래쪽이 같은 비율로 달라졌을 때만 그렇다(아니면 글꼴의 높이 정보가 틀린 것)."""
    c = sp["chars"][0]
    y = c["origin"][1]
    up, down = (y - c["bbox"][1]) / (sp["ascender"] * size or 1), (c["bbox"][3] - y) / (-sp["descender"] * size or 1)
    return abs(up - down) < .03 * max(up, down)


_JOINED = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st"}


def _body(page):
    """본문의 글자 묶음. 주석과 양식 칸의 글자는 뺀다(본문처럼 고치면 원래 글은 그대로 남고 새 글이 겹친다)."""
    turn = page.rotation
    if turn:
        page.set_rotation(0)
    try:
        m = pymupdf.mupdf
        opt = m.FzStextOptions()
        opt.flags = FLAGS
        tp = m.FzStextPage(m.fz_bound_page(page.this))
        dev = m.fz_new_stext_device(tp, opt)
        m.fz_run_page_contents(page.this, dev, m.FzMatrix(), m.FzCookie())
        m.fz_close_device(dev)
    finally:
        if turn:
            page.set_rotation(turn)
    return pymupdf.TextPage(tp).extractRAWDICT()["blocks"]


def _type3_names(page, body):
    """크롬·엣지가 만든 PDF는 글꼴을 이름 없는 Type3로 넣고 진짜 이름은 정보표에만 적는다. {읽힌 이름: 진짜 이름}"""
    out = {}
    doc = page.parent
    for f in {sp["font"] for b in body for ln in b.get("lines", ()) for sp in ln["spans"] if sp["font"].startswith("Type3")}:
        m = re.search(r"\((\d+) 0 R\)", f)
        kind, v = doc.xref_get_key(int(m.group(1)), "FontDescriptor") if m else ("null", "")
        if kind != "xref":
            continue
        x = int(v.split()[0])
        kind, fam = doc.xref_get_key(x, "FontFamily")
        if kind == "string" and fam:
            w = doc.xref_get_key(x, "FontWeight")[1]
            style = {100: "Thin", 200: "ExtraLight", 300: "Light", 500: "Medium", 600: "SemiBold", 700: "Bold", 800: "ExtraBold", 900: "Black"}.get(int(float(w)) if w.replace(".", "").isdigit() else 400, "Regular")
            slant = doc.xref_get_key(x, "ItalicAngle")[1] not in ("0", "null")
            out[f] = f"{fam.replace(' ', '')}-{style}{'Italic' if slant else ''}"
    return out


def _type3_scale(body):
    """비트맵(Type3) 글꼴은 적힌 크기가 실제와 무관할 때가 많다. 글자 폭으로 짐작한 {글꼴: 크기에 곱할 값}."""
    ws = {}
    for b in body:
        for ln in b.get("lines", ()):
            for sp in ln["spans"]:
                if sp["font"].startswith("Type3"):
                    ws.setdefault(sp["font"], []).extend(
                        max(c["bbox"][2] - c["bbox"][0], c["bbox"][3] - c["bbox"][1] if ln["dir"][1] else 0) / (sp["size"] or 1)
                        for c in sp["chars"] if c["c"].isalnum())
    k = {f: statistics.mean(w) / .52 for f, w in ws.items() if w}
    return {f: v for f, v in k.items() if v > 0 and not .4 < v < 2.5}


def _read_lines(page):
    """rawdict를 '한 줄' 목록으로 정리한다. 좌표는 글 방향이 오른쪽이 되도록 돌려 둔다."""
    out = []
    type1 = {f[3] for f in page.get_fonts() if f[1] in ("pfa", "n/a")}      # 높이 정보가 부정확한 글꼴
    body = _body(page)
    bitmap = _type3_scale(body)
    names = _type3_names(page, body)
    for bi, b in enumerate(body):
        for ln in b.get("lines", ()):
            if ln["wmode"]:
                continue
            ang = round(math.degrees(math.atan2(ln["dir"][1], ln["dir"][0])), 1) % 360
            rad = math.radians(ang)
            spans = []
            for sp in ln["spans"]:
                cf = sp.get("char_flags", 16)
                if not sp["chars"] or (not cf & 48 and sp.get("alpha", 255) == 255 and cf):
                    if not (cf & 48):          # 보이지 않는 글자(OCR 층)
                        continue
                size = sp["size"]
                size = round(size * bitmap.get(sp["font"], 1), 2)
                hs = 100
                k = sp["ascender"] - sp["descender"]
                bb = sp["bbox"]
                hgt = (bb[3] - bb[1]) if ang in (0, 180) else (bb[2] - bb[0]) if ang in (90, 270) else 0
                if hgt and .8 < k < 2 and sp["font"] not in type1:
                    real = hgt / k
                    ratio = (size / real) ** 2
                    if abs(ratio - 1) > .012 and .3 < ratio < 3 and (ang or _squeezed(sp, size)) and abs(hgt / size - 1) > .005:
                        size, hs = real, round(ratio * 100)
                chars = []
                for c in sp["chars"]:
                    if c["c"] < " " and c["c"] != "\t":      # 화면에 보이지 않는 편집용 제어 문자
                        continue
                    ox, oy = _rot(c["origin"], -rad)
                    x0, y0, x1, y1 = c["bbox"]
                    cw = (x1 - x0) if ang in (0, 180) else (y1 - y0) if ang in (90, 270) else size * .5
                    t = _JOINED.get(c["c"])
                    if t:                           # ﬁ 같은 합자는 낱글자로 풀어야 고치거나 다시 그릴 수 있다
                        chars += [(u, ox + cw * i / len(t), oy, cw / len(t)) for i, u in enumerate(t)]
                        continue
                    chars.append((_PLAIN.get(c["c"], c["c"]), ox, oy, cw))
                if not chars:
                    continue
                _loosen_joined(chars, size)
                if not sp.get("alpha", 255) and cf & 48:     # 무늬나 그라데이션으로 칠한 글자는 색을 알 수 없어 투명으로 나온다
                    sp["color"], sp["alpha"] = _seen_color(page, sp["bbox"]), 255
                spans.append({"font": names.get(sp["font"], sp["font"]), "size": size, "hs": hs, "flags": sp["flags"], "cf": cf,
                              "color": sp["color"], "alpha": sp.get("alpha", 255) / 255, "chars": chars})
            if not spans:
                continue
            _missing_spaces(spans)
            main = max(spans, key=lambda s: len(s["chars"]) * s["size"])
            cs = [c for s in spans for c in s["chars"]]
            vis = [c for c in cs if not c[0].isspace()]
            if not vis:
                continue
            out.append({"b": bi, "ang": ang, "spans": spans, "size": main["size"], "y": main["chars"][0][2],
                        "x0": min(c[1] for c in vis), "x1": max(c[1] + c[3] for c in vis)})
    _exact_styles(page, out)
    return out


def _seen_color(page, bbox):
    """화면에 그려진 글자의 색: 바탕색과 가장 많이 다른 점들의 평균."""
    px = page.get_pixmap(clip=pymupdf.Rect(bbox), dpi=100, colorspace=pymupdf.csRGB, alpha=False)
    s = px.samples
    pts = [s[i:i + 3] for i in range(0, len(s) - 2, 3)]
    if not pts:
        return 0
    back = Counter(pts[:px.width] + pts[-px.width:]).most_common(1)[0][0]
    far = sorted(((sum(abs(a - b) for a, b in zip(p, back)), p) for p in set(pts)), reverse=True)
    top = [p for d, p in far if d > far[0][0] * .75]
    r, g, b = (round(sum(p[k] for p in top) / len(top)) for k in range(3))
    return r << 16 | g << 8 | b


_seen = OrderedDict()                 # 쪽 내용 → 읽어 둔 선. 도형이 많은 쪽을 거듭 읽지 않는다


def _strokes(page):
    """글자 장식일 수 있는 가는 가로선 [(x0, x1, y)]과 표의 칸을 나누는 세로선 [(x, y0, y1)]."""
    doc = page.parent
    raw = [doc.xref_stream_raw(x) or b"" for x in page.get_contents()]
    key = page.number, page.rotation, tuple((len(r), zlib.crc32(r)) for r in raw)
    if key in _seen:
        _seen.move_to_end(key)
        return _seen[key]
    rules, walls = [], []
    for d in page.get_cdrawings():
        for it in d["items"]:
            if it[0] == "l":
                (ax, ay), (bx, by) = it[1][:2], it[2][:2]
                if abs(ay - by) < .3:
                    rules.append((min(ax, bx), max(ax, bx), ay))
                elif abs(ax - bx) < .3 and abs(ay - by) > 4:
                    walls.append((ax, min(ay, by), max(ay, by)))
            elif it[0] == "re":
                x0, y0, x1, y1 = it[1][:4]
                if y1 - y0 < 2.5 < x1 - x0:
                    rules.append((x0, x1, (y0 + y1) / 2))
                elif y1 - y0 > 4 and x1 - x0 < 2.5:
                    walls.append(((x0 + x1) / 2, y0, y1))
                elif y1 - y0 > 4 and d.get("color"):
                    walls += [(x0, y0, y1), (x1, y0, y1)]
    _seen[key] = rules, walls
    while len(_seen) > 6:
        _seen.popitem(last=False)
    return rules, walls


def _exact_styles(page, lines):
    """밑줄·취소선이 실제로 걸친 글자까지만 표시되도록 조각을 다시 나눈다."""
    if not any(s["cf"] & 3 for ln in lines for s in ln["spans"]):
        return
    rules, walls = _strokes(page)
    if walls:                               # 표 칸의 테두리는 밑줄이 아니다
        rules = [r for r in rules if sum(any(abs(x - e) < 2 and y0 - 1.5 <= r[2] <= y1 + 1.5 for x, y0, y1 in walls) for e in r[:2]) < 2]
    for ln in lines:
        if ln["ang"] or not any(s["cf"] & 3 for s in ln["spans"]):
            continue
        z = ln["size"]
        # 글보다 길게 뻗은 선은 밑줄이 아니라 문단 구분선이다
        mine = [(a, b, 2 if y > ln["y"] else 1, y) for a, b, y in rules
                if (-.48 * z < y - ln["y"] < -.14 * z or 0 <= y - ln["y"] < .55 * z) and a > ln["x0"] - z * .6 and b < ln["x1"] + z * .6]
        ln["rules"] = [(a, b, y) for a, b, _, y in mine]
        low = [y for _, _, bit, y in mine if bit == 2]
        ln["uo"] = round((low[0] - ln["y"]) / z, 3) if low else 0
        new = []
        for s in ln["spans"]:
            cur = None
            for c in s["chars"]:
                m = c[1] + c[3] / 2
                fl = 0
                for a, b, bit, _ in mine:
                    if a - .2 <= m <= b + .2:
                        fl |= bit
                if cur is None or cur["cf"] & 3 != fl:
                    cur = dict(s, chars=[], cf=(s["cf"] & ~3) | fl)
                    new.append(cur)
                cur["chars"].append(c)
        ln["spans"] = new


def _walls(page):
    """표의 세로선. 그림이 아주 복잡한 쪽은 느려지므로 찾지 않는다."""
    size = 0
    for x in page.get_contents():
        n = page.parent.xref_get_key(x, "Length")[1]
        size += int(n) if n.isdigit() else len(page.parent.xref_stream_raw(x) or b"")
    return [] if size > 400_000 else _strokes(page)[1]


def _trim(ln):
    """줄 앞의 빈칸을 뺀다. 그 폭은 자리(x0)에 이미 들어 있다."""
    sp = ln["spans"]
    while sp[0]["chars"][0][0] == " ":
        del sp[0]["chars"][0]
        if not sp[0]["chars"]:
            del sp[0]
    return ln


def _cells(page, lines):
    """옆 칸의 글이 한 줄로 이어져 있으면 칸을 나누는 세로선에서 자른다."""
    walls = _walls(page) if lines else ()
    if not walls:
        return lines, walls
    out = []
    for ln in lines:
        cut = [x for x, a, b in walls if ln["x0"] < x < ln["x1"] and a < ln["y"] - ln["size"] * .3 < b] if not ln["ang"] else ()
        part = [[]]
        prev = None
        for s in ln["spans"]:
            cur = None
            for c in s["chars"]:
                if prev and c[0] != " " and any(prev <= x + .8 and c[1] >= x - .8 for x in cut):
                    part.append([])
                    cur = None
                if cur is None:
                    cur = dict(s, chars=[])
                    part[-1].append(cur)
                cur["chars"].append(c)
                if c[0] != " ":
                    prev = c[1] + c[3] * .8
        if len(part) < 2:
            out.append(ln)
            continue
        for spans in part:
            vis = [c for s in spans for c in s["chars"] if c[0] != " "]
            if vis:
                out.append(dict(ln, spans=spans, x0=min(c[1] for c in vis), x1=max(c[1] + c[3] for c in vis)))
    return out, walls


def _merge_same_line(lines, walls=()):
    res = []
    for ln in lines:
        p = res[-1] if res else None
        if p and walls and not ln["ang"] and any(p["x1"] - 1 <= x <= ln["x0"] + 1 and a < ln["y"] - ln["size"] * .3 < b for x, a, b in walls):
            p = None
        if p and p["ang"] == ln["ang"] and p["b"] == ln["b"]:
            z = max(p["size"], ln["size"])
            gap = ln["x0"] - p["x1"]
            if abs(p["y"] - ln["y"]) < z * .45 and -z * .5 < gap < z * 1.1:
                if gap > z * .18 and not p["spans"][-1]["chars"][-1][0].isspace():
                    s = p["spans"][-1]
                    c = s["chars"][-1]
                    s["chars"].append((" ", c[1] + c[3], c[2], gap))
                p["spans"] += ln["spans"]
                p["x1"] = max(p["x1"], ln["x1"])
                if ln["size"] > p["size"]:
                    p["size"], p["y"] = ln["size"], ln["y"]
                continue
        res.append(ln)
    return [_trim(ln) for ln in res]


def _line_text(ln):
    return "".join(c[0] for s in ln["spans"] for c in s["chars"])


def _group(lines):
    """줄 → 문단 상자 단위 묶음."""
    groups = []
    for ln in lines:
        for g in reversed(groups[-6:]):
            last = g[-1]
            if last["ang"] != ln["ang"]:
                continue
            z = max(last["size"], ln["size"])
            dy = ln["y"] - last["y"]
            near = last["b"] == ln["b"] and abs(last["x0"] - ln["x0"]) < z * .3
            if not .5 * z < dy < (2.9 if near else 2.3) * z or abs(last["size"] - ln["size"]) > .18 * z:
                continue
            if len(g) > 1:
                prev = g[-1]["y"] - g[-2]["y"]
                if dy > prev * 1.45:
                    continue
            gx0, gx1 = min(i["x0"] for i in g), max(i["x1"] for i in g)
            inter = min(gx1, ln["x1"]) - max(gx0, ln["x0"])
            if inter < .3 * min(gx1 - gx0, ln["x1"] - ln["x0"]):
                continue
            if last["b"] != ln["b"] and dy > 1.75 * z:
                continue
            g.append(ln)
            break
        else:
            groups.append([ln])
    return groups


def _first_word_width(ln):
    x0 = x1 = None
    for s in ln["spans"]:
        for c in s["chars"]:
            if c[0].isspace():
                if x0 is not None:
                    return x1 - x0
                continue
            x0 = c[1] if x0 is None else x0
            x1 = c[1] + c[3]
    return (x1 - x0) if x0 is not None else 0


def _pieces(ln, just, blank=lambda s, c=None: None):
    """한 줄을 '서식과 글자 간격이 같은 조각'으로 나눈다. 유난히 벌어지거나 좁힌 자리는 따로 떼어 간격을 보존한다.

    blank(조각)은 원본 글꼴에 빈칸이 없을 때 대신 그릴 빈칸의 폭(글자 크기의 배수)이다.
    """
    flat = [(s, c) for s in ln["spans"] for c in s["chars"]]
    gaps = []
    wide = {id(s): blank(s) for s in ln["spans"]}
    steps = [b[1][1] - a[1][1] - a[1][3] for a, b in zip(flat, flat[1:]) if not a[1][0].isspace()]
    wrong = bool(steps) and statistics.median(steps) < -.12 * ln["size"]       # PDF에 적힌 글자 폭이 실제와 다른 문서

    def width(s, a):
        if a[0] != " ":
            w = blank(s, a[0]) if wrong else None
            return a[3] if w is None else w * s["size"] * s["hs"] / 100
        return min(a[3], .33 * ln["size"]) if wide[id(s)] is None else wide[id(s)] * s["size"] * s["hs"] / 100
    if just:            # 빈칸을 원래보다 좁혀야 맞는 줄(차례의 점선 등)은 폭을 늘리는 양쪽 맞춤에 맡길 수 없다
        room = [b[1][1] - a[1][1] - width(*a) for a, b in zip(flat, flat[1:]) if a[1][0] == " "]
        just = not room or sum(room) > -.02 * ln["size"] * len(room)
    for (s, a), nxt in zip(flat, (*flat[1:], None)):
        w = width(s, a)
        gaps.append(None if nxt is None or just and a[0] == " " else nxt[1][1] - a[1] - w)
    out = []
    i = 0
    while i < len(flat):
        s, j = flat[i][0], i
        while j < len(flat) and flat[j][0] is s:
            j += 1
        idx = range(i, j)
        solid = [gaps[k] for k in idx if gaps[k] is not None and flat[k][1][0] != " "]
        med = statistics.median(solid) if solid else 0.0
        z = s["size"]
        if len(solid) == 1 and abs(med) > .05 * z:
            med = 0.0
        cur = None
        for k in idx:
            g = gaps[k]
            odd = g is not None and abs(g - med) > (.18 if flat[k][1][0] == " " else .07) * z
            if odd:
                out.append(dict(s, chars=[flat[k][1]], ls=g))
                cur = None
            else:
                if cur is None:
                    cur = dict(s, chars=[], gs=[])
                    out.append(cur)
                cur["chars"].append(flat[k][1])
                if g is not None:
                    cur["gs"].append(g)
        i = j
    for p in out:
        gs = p.pop("gs", None)
        if gs is not None:          # 평균을 쓰면 줄 전체 폭이 원본과 정확히 같아진다
            m = sum(gs) / len(gs) if gs else 0.0
            p["ls"] = 0.0 if abs(m) < .004 * p["size"] else m
    return out


def _slanted(sp, ang):
    """글꼴이 아니라 기울이기 변형으로 만든 이탤릭인지(모든 글자 폭이 똑같이 넓게 잡힌다)."""
    c = sp["chars"]
    g = [b[1] - a[1] - a[3] for a, b in zip(c, c[1:]) if a[0] != " "]
    return not ang % 90 and len(g) > 2 and max(g) < -.2 * sp["size"] and max(g) - min(g) < .06 * sp["size"]


def _span_run(sp, base, line_size, fam, ang):
    vis = [c for c in sp["chars"] if not c[0].isspace()]
    ls = 0 if ang % 90 else sp.get("ls", 0)
    if sp.get("slant"):
        ls = 0
    shift, z, vk = 0, sp["size"], None
    if vis and z < line_size * .85:
        dy = base - vis[0][2]
        if dy > .15 * line_size:
            shift = 1
        elif dy < -.06 * line_size:
            shift = -1
    if shift:
        vk = [round(z / line_size, 3), round(dy / line_size, 3)]
        z = line_size
    family, w, it = fam
    cf = sp["cf"]
    r = new_run("".join(c[0] for c in sp["chars"]), f=family, z=round(z, 2), w=w, i=int(it or bool(sp.get("slant"))), u=int(bool(cf & 2)),
                s=int(bool(cf & 1)), v=shift, c=f"#{sp['color'] & 0xFFFFFF:06x}", a=round(sp["alpha"], 3), ls=round(ls, 4),
                hs=sp["hs"])
    if vk:
        r["vk"] = vk
    if r["u"] and sp.get("uo"):
        r["uo"] = sp["uo"]
    return r


_TOKEN = re.compile("[A-Za-z0-9\u00c0-\u024f]+|[\uac00-\ud7a3]+|\\S")      # 한 글꼴로 그릴 낱말. 기호는 글자마다 따로 본다


class FontChooser:
    """PDF 글꼴 이름 → 편집에 쓸 글꼴(설치 글꼴 우선, 없으면 내장 글꼴)."""

    def __init__(self, doc, embedded, swap=None):
        self.doc, self.embedded = doc, embedded
        self._spaces = {}
        self.swap = {} if swap is None else swap    # 읽을 수 없는 글꼴 이름 -> 사용자가 대신 고른 글꼴
        self.unread = set()                         # PDF에도 이 PC에도 없어 읽을 수 없는 글꼴 이름
        self.asked = {}                             # 아직 대신할 글꼴을 정하지 않은 이름 -> 그 글꼴로 쓸 수 없던 글자

    def advance(self, fam, ch):
        """고른 글꼴로 그릴 때 글자의 폭(글자 크기의 배수)."""
        key = (fam[0][0], fam[1], fam[2])
        m = self._spaces.get(key)
        if m is None:
            q = QFont(list(fam[0]))
            q.setPixelSize(1000)
            q.setWeight(QFont.Weight(fam[1]))
            q.setItalic(bool(fam[2]))
            q.setHintingPreference(QFont.PreferNoHinting)
            m = self._spaces[key] = QFontMetricsF(q)
        return m.horizontalAdvance(ch) / 1000

    def space(self, families):
        """원본 글꼴 조각에 빈칸이 없으면 대신 그릴 빈칸의 폭(글자 크기의 배수), 있으면 None."""
        if len(families) < 2 or not fonts.base_of(families[0]) or self.embedded.blank(families[0]):
            return None
        f = families[1]
        if f not in self._spaces:
            q = QFont(f)
            q.setPixelSize(1000)
            q.setHintingPreference(QFont.PreferNoHinting)
            self._spaces[f] = QFontMetricsF(q).horizontalAdvance(" ") / 1000
        return self._spaces[f]

    def complete(self, box):
        """상자의 모든 글자가 원본 글꼴로, 없으면 낱말째 한 글꼴로 나오도록 글꼴을 맞춘다."""
        for p in box["paras"]:
            segs, at = [], 0
            for r in p["runs"]:
                segs.append((at, at + len(r["t"]), r["f"], r["w"], r["i"], r.get("bf") or ""))
                at += len(r["t"])
            if not any(x[5] or fonts.base_of(x[2][0]) for x in segs):
                continue
            text = "".join(r["t"] for r in p["runs"])
            runs, plan = [], self.plan(segs, text)
            for (a, b, *_), r in zip(segs, p["runs"]):
                for c, d, f, w, i, bf in plan:
                    c, d = max(a, c), min(b, d)
                    if c < d:
                        n = {**r, "t": text[c:d], "f": f, "w": w, "i": i}
                        n.pop("bf", None)
                        if bf:
                            n["bf"] = bf
                        if d < b:
                            n.pop("eol", None)
                        runs.append(n)
            if runs:
                p["runs"] = runs
            elif text == "" and p["runs"]:
                r = p["runs"][0]
                a = self.plan([(0, 1, r["f"], r["w"], r["i"], r.get("bf") or "")], " ")[0]
                r.update(f=a[2], w=a[3], i=a[4])
                r.pop("bf", None)
        return box

    def plan(self, segs, text):
        """[(시작, 끝, 글꼴들, 굵기, 기울임, 본래 글꼴)]을 글자에 맞게 다시 나눈다.

        낱말에 원본 글꼴로 그릴 수 없는 글자가 하나라도 있으면 낱말 전체를 같은 대체 글꼴로 그려, 한 낱말 안에 글꼴이 섞이지 않게 한다.
        """
        info = []
        for a, b, f, w, i, bf in segs:
            if bf:
                n, w0, i0 = bf.rsplit("|", 2)
                info.append((a, b, n, "", int(w0), int(i0), f))
            else:
                n = fonts.base_of(f[0])
                info.append((a, b, n, f[0], w, i, None) if n else (a, b, None, f, w, i, None))
        out = []

        def put(a, b, *v):
            if out and out[-1][1] == a and out[-1][2:] == v:
                out[-1] = (out[-1][0], b, *v)
            else:
                out.append((a, b, *v))
        parts = []                                  # (시작, 끝, 낱말인지)
        at = 0
        for m in _TOKEN.finditer(text):
            if m.start() > at:
                parts.append((at, m.start(), False))
            parts.append((m.start(), m.end(), True))
            at = m.end()
        if at < len(text):
            parts.append((at, len(text), False))
        k = 0
        for a, b, word in parts:
            while k < len(info) and info[k][1] <= a:
                k += 1
            mine = []
            j = k
            while j < len(info) and info[j][0] < b:
                mine.append(info[j])
                j += 1
            for s0, e0, n, first, w, i, before in mine:
                c, d = max(a, s0), min(b, e0)
                if c >= d:
                    continue
                if n is None:
                    put(c, d, first, w, i, "")
                    continue
                t = "".join(text[max(a, x[0]):min(b, x[1])] for x in mine if x[2] == n) if word else ""
                got = self.embedded.fit(self.doc, n, first, t)
                rest, bw = fonts.index.stand_in(n, self.embedded.heavy(n, w))
                if text[c:d] == "\\":            # 한글 글꼴은 역슬래시를 원화 기호로 그린다
                    rest = [f for f in rest if f in ("Arial", "Pretendard")] + rest
                if not got:
                    chosen = [self.swap[n]] if n in self.swap else next((x[6] for x in mine if x[2] == n and x[6]), None)
                    if chosen:
                        rest = list(dict.fromkeys([*chosen, *rest]))
                    elif not before:
                        self.asked.setdefault(n, set()).update(self.embedded.lacks(n, t))
                    put(c, d, fonts.index.cover(rest, t), bw, int(i or fonts.style_hint(n)[1]), f"{n}|{w}|{int(i)}")
                elif not word:                      # 빈칸은 이 조각에 없으면 대체 글꼴의 빈칸을 쓴다
                    f = got[0][2]
                    put(c, d, [f] if self.embedded.blank(f) else [f, *rest[:1]], w, i, "")
                else:
                    at = sum(min(b, x[1]) - max(a, x[0]) for x in mine if x[2] == n and x[0] < s0)
                    for u, v, f in got:
                        u, v = max(u - at, 0) + c, min(v - at, d - c) + c
                        if u < v:
                            put(u, v, [f], w, i, "")
        return out

    def pick(self, page, span, text):
        name = span["font"]
        hit = fonts.index.resolve(name)
        w, it = fonts.style_hint(name)
        if hit and not fonts.index.missing(hit[0], text):
            fam, w, it = hit
            return [fam, fonts.index.similar(name)], w, it
        emb = self.embedded.family(self.doc, page, name)
        if emb:
            return [emb[0], *fonts.index.stand_in(name)[0]], emb[1], False
        if span["flags"] & 16 and w < 600:
            w = 700
        self.unread.add(fonts.strip_tag(name))
        if fonts.strip_tag(name) in self.swap:
            return [self.swap[fonts.strip_tag(name)]], w, it or bool(span["flags"] & 2)
        return list(dict.fromkeys([fonts.index.similar(name), *fonts.index.stand_in(name)[0]])), w, it or bool(span["flags"] & 2)


def _look(x):
    """줄이나 조각의 주된 글꼴과 색(소제목과 본문을 구분하는 데 쓴다)."""
    s = max(x["spans"], key=lambda s: len(s["chars"])) if "spans" in x else x
    return fonts.strip_tag(s["font"]), s["color"]


def _room(page, g, groups):
    """오른쪽에 있는 다른 글까지 남은 폭."""
    x0, x1 = min(i["x0"] for i in g), max(i["x1"] for i in g)
    top, bot = g[0]["y"] - g[0]["size"], g[-1]["y"]
    limit = page.cropbox.width - 12 if not g[0]["ang"] else x0 + (x1 - x0) * 3
    for o in groups:
        if o is not g and o[0]["ang"] == g[0]["ang"] and o[0]["y"] - o[0]["size"] < bot and o[-1]["y"] > top:
            ox = min(i["x0"] for i in o)
            if x1 <= ox < limit:
                limit = ox - g[0]["size"] * .4
    return limit - x0


def _tall(ln):
    """줄에서 가장 큰 글자 크기(첨자는 본문 크기로 본다). 배치기가 줄 간격을 재는 기준과 같다."""
    return round(max([ln["size"]] + [s["size"] for s in ln["spans"] if s["size"] >= ln["size"] * .85]), 2)


def _bullet(text, prev, short):
    """목록의 시작인지. 앞줄이 끝까지 찼고 문장도 끝나지 않았으면 '…했/다. 그'처럼 줄이 바뀐 것일 뿐이다."""
    m = _BULLET.match(text)
    return bool(m) and (short or m.group(1)[0] in "•‣◦▪■□●○◆◇▶▷★☆※" or not prev.strip() or prev.rstrip()[-1] in ".!?:;。…")


def _box_from_group(page, g, chooser, groups=()):
    ang = g[0]["ang"]
    texts = {}
    for ln in g:
        for s in ln["spans"]:
            texts[s["font"]] = texts.get(s["font"], "") + "".join(c[0] for c in s["chars"])
    fam = {}
    for ln in g:
        for s in ln["spans"]:
            if s["font"] not in fam:
                fam[s["font"]] = chooser.pick(page, s, texts[s["font"]])
    unread = getattr(chooser, "unread", ())
    lost = sorted({n for n in map(fonts.strip_tag, texts) if n in unread and n not in chooser.swap})
    x0, x1 = min(i["x0"] for i in g), max(i["x1"] for i in g)
    size = max(i["size"] for i in g)
    width = x1 - x0
    # 문단 나누기: 다음 줄 첫 단어가 들어갈 자리가 남았으면 거기서 줄을 바꾼 것이다.
    paras, cur, broken = [], [g[0]], False
    # 한글 뒤에 줄 끝 공백이 하나라도 저장된 문서라면, 공백이 없는 줄은 낱말 중간에서 끊긴 것이다
    trailing = any(re.search("[\uac00-\ud7a3][,.]? $", _line_text(ln)) for o in (*groups, g) for ln in o)
    narrow = width < size * 7               # 표의 칸이나 항목 이름처럼 좁은 글은 줄마다 따로 본다
    for a, b in zip(g, g[1:]):
        room = x1 - a["x1"] - (a["x0"] - x0 if abs(a["x0"] - x0) > size else 0) * 0
        first = _first_word_width(b)
        hard = narrow or room > first + a["size"] * .35 or b["x0"] - x0 > size * .8 > a["x0"] - x0 + size * .3 \
            or _bullet(_line_text(b), _line_text(a), room > a["size"] * .9) or _look(a["spans"][-1]) != _look(b["spans"][0]) and _look(a) != _look(b)
        if hard:
            paras.append(cur)
            cur = [b]
        else:
            ta, tb = _line_text(a), _line_text(b)
            if ta and tb and _HANGUL.match(ta[-1]) and _HANGUL.match(tb[0]):
                room = x1 - a["x1"]
                if not trailing and (ta[-1] in _WORD_END or room > a["size"] * 1.02):
                    a["spans"][-1]["chars"].append((" ", a["x1"], a["y"], 0))
                else:
                    broken = True
            cur.append(b)
    paras.append(cur)
    mids = [(i["x0"] + i["x1"]) / 2 for i in g]
    tol = max(size * .12, 1)
    same = lambda v: max(v) - min(v) < tol
    lefts, rights = [i["x0"] for i in g], [i["x1"] for i in g]
    if len(g) > 1 and not same(lefts) and same(mids):
        align = "center"
    elif len(g) > 2 and same(rights) and len({round(v / tol / 2) for v in lefts}) > 2:
        align, paras = "right", [[ln] for ln in g]      # 끝은 가지런한데 시작이 줄마다 다르면 오른쪽 맞춤이다
    elif len(g) > 1 and same(rights) and same(lefts[1:]) and size * .4 < lefts[0] - lefts[1] < size * 3.2 and width > size * 10:
        align = "justify"                   # 첫 줄을 들여 쓴 양쪽 맞춤 문단
    elif len(g) > 1 and not same(lefts) and same(rights) and not any(len(p) > 2 for p in paras):
        align = "right"
    else:
        full = [ln["x1"] for p in paras for ln in p[:-1]]
        align = "justify" if len(full) >= 2 and max(full) - min(full) < tol else "left"
    dys = [b["y"] - a["y"] for a, b in zip(g, g[1:])]
    lh = statistics.median(dys) / size if dys else 1.4
    out = []
    prev_y = None
    line_no = 0
    for ln in g:
        for sp in ln["spans"]:
            sp["slant"] = _slanted(sp, ang)
            sp["uo"] = ln.get("uo", 0)
    for p in paras:
        plh = statistics.median([(b["y"] - a["y"]) / _tall(b) for a, b in zip(p, p[1:])]) if len(p) > 1 else lh
        runs = []
        for li, ln in enumerate(p):
            last = li == len(p) - 1
            mine = [_span_run(s, ln["y"], ln["size"], fam[s["font"]], ang) for s in _pieces(ln, align == "justify" and not last, lambda s, c=None: chooser.advance(fam[s["font"]], c) if c else chooser.space(fam[s["font"]][0]))]
            if not last:
                a, b = mine[-1]["t"][-1:], _line_text(p[li + 1])[:1]
                if a and b and not a.isspace() and not b.isspace() and not (_CJK.match(a) and _CJK.match(b)):
                    if not (a == "-" and b.islower()):
                        mine[-1]["t"] += " "
            else:
                while len(mine) > 1 and mine[-1]["t"].isspace():        # 뒤에 붙은 빈칸이 오른쪽·가운데 맞춤을 밀어낸다
                    mine.pop()
                mine[-1]["t"] = mine[-1]["t"].rstrip() or mine[-1]["t"]
            if len(g) > 1 or align != "left":
                # 줄의 마지막 글자에 표시를 남겨, 고치지 않은 줄은 원본과 같은 곳에서 같은 간격으로 끊는다
                line_no += 1
                text = "".join(r["t"] for r in mine)
                pitch = (ln["y"] - p[li - 1]["y"]) / (plh * _tall(ln)) if li else 1
                tail = dict(mine[-1], t=text[-1], eol=f"{line_no}|{pitch:.4f}|{text}")
                mine[-1]["t"] = mine[-1]["t"][:-1]
                mine = [r for r in mine if r["t"]] + [tail]
            runs += mine
        merged = []
        for r in runs:
            if merged and not merged[-1].get("eol") and abs(merged[-1]["ls"] - r["ls"]) < .004 * r["z"] and \
                    all(merged[-1].get(k) == r.get(k) for k in ("f", "z", "w", "i", "u", "s", "v", "vk", "c", "a", "hs", "eol", "uo")):
                merged[-1]["t"] += r["t"]
            else:
                merged.append(r)
        indent = left = 0.0
        if align in ("left", "justify"):
            left = min(ln["x0"] for ln in p[1:]) - x0 if len(p) > 1 else 0.0
            left = left if left > size * .2 else 0.0
            indent = p[0]["x0"] - x0 - left
            indent = indent if abs(indent) > size * .2 else 0.0
        before = p[0]["y"] - prev_y - round(plh, 3) * _tall(p[0]) if prev_y is not None else 0.0
        prev_y = p[-1]["y"]
        out.append(new_para(al=align, lh=round(plh, 3), before=round(before, 2), indent=round(indent, 2), left=round(left, 2),
                            runs=merged))
    y = g[0]["y"] - ASC * _tall(g[0])
    h = g[-1]["y"] + DSC * g[-1]["size"] - y
    slack = max(size * .06, .4) if align != "justify" else .3
    if align == "center":
        x0, width = x0 - slack, width + 2 * slack
    elif align == "right":
        x0, width = x0 - 2 * slack, width + 2 * slack
    else:
        width += slack
        if len(g) == 1:                 # 한 줄짜리는 조금 늘려도 줄이 바뀌지 않게
            width += size * .3
    ox, oy = _rot((x0, y), math.radians(ang))
    box = new_box(ox, oy, width, h, angle=ang if ang <= 180 else ang - 360, word=0 if broken else 1, paras=out)
    if align == "left" and all(len(p) == 1 for p in paras):     # 줄이 넘어간 적 없는 글은 옆 글 앞까지 늘어날 수 있다
        box["grow"] = round(max(width, _room(page, g, groups)), 1)
    box["src"] = [[ln["x0"], ln["y"] - .5 * ln["size"], ln["x1"], ln["y"] - .1 * ln["size"], ang] for ln in g]
    box["lines"] = [list(r) for ln in g for r in ln.get("rules", ())]
    if lost:
        box["lost"] = lost
    return box


def box_rect(box):
    """상자를 감싸는 축 정렬 사각형."""
    a = math.radians(box["angle"])
    pts = []
    for dx, dy in ((0, 0), (box["w"], 0), (box["w"], box["h"]), (0, box["h"])):
        rx, ry = _rot((dx, dy), a)
        pts.append((box["x"] + rx, box["y"] + ry))
    xs, ys = zip(*pts)
    return pymupdf.Rect(min(xs), min(ys), max(xs), max(ys))


# ───────────────────────── 저장해 둔 상자 모델 ─────────────────────────
_KEY = "PEBoxes"


def load_models(doc, page):
    t, v = doc.xref_get_key(page.xref, _KEY)
    if t != "string":
        return []
    try:
        return json.loads(v)
    except ValueError:
        return []


def save_models(doc, page, models):
    if models:
        raw = json.dumps(models, ensure_ascii=False, separators=(",", ":"))
        doc.xref_set_key(page.xref, _KEY, "<FEFF" + raw.encode("utf-16-be").hex() + ">")
    elif doc.xref_get_key(page.xref, _KEY)[0] != "null":
        doc.xref_set_key(page.xref, _KEY, "null")


_TWINS = str.maketrans({"\\": "₩", "・": "·", "‧": "·", "∙": "·", "‐": "-", "‑": "-", "\u00ad": "-", "Ω": "Ω", "µ": "μ"})


def _same(s):
    """글꼴 안에서 모양을 함께 쓰는 글자(\\와 ₩ 등)는 PDF에서 서로 바뀌어 읽힐 수 있어 같은 것으로 본다."""
    return _squash(s).translate(_TWINS)


def _claim(page, m, lines):
    """저장해 둔 상자 m이 그린 줄과 나머지 줄. 다른 글과 겹쳐 있어도 쓰인 글꼴의 이름표로 구분한다. 내용이 달라졌으면 (빈 목록, 그대로)."""
    r, tags = box_rect(m) + (-2, -2, 2, 2), set(m.get("pf", ()))
    whole = _same(box_text(m))
    mine, rest = [], []
    for ln in lines:
        a = math.radians(ln["ang"])
        if not (r & _group_rect([ln])).is_valid or abs((ln["ang"] - m["angle"] + 180) % 360 - 180) > 1:
            rest.append(ln)
            continue
        ours, others = [], []                   # 옆 단의 글과 한 줄로 읽힌 경우가 있어 글자마다 나눈다
        for s in ln["spans"]:
            for c in s["chars"]:
                t = (not tags or s["font"] in tags) and pymupdf.Point(_rot((c[1] + c[3] / 2, c[2] - .3 * s["size"]), a)) in r
                to = ours if t else others
                if not to or to[-1][0] is not s:
                    to.append((s, []))
                to[-1][1].append(c)
        ours, others = ([{**s, "chars": cs} for s, cs in x] for x in (ours, others))
        part = _part(ln, ours)
        if part["spans"] and _same(_line_text(part)) in whole:
            mine.append(part)
            rest.append(_part(ln, others))
        else:
            rest.append(ln)
    got, want = Counter(_same("".join(map(_line_text, mine)))), Counter(whole)
    if mine and (got == want or not got - want and r not in page.rect):     # 종이 밖으로 나간 글자는 읽히지 않는다
        return mine, [ln for ln in rest if ln["spans"]]
    return [], lines


def _part(ln, spans):
    vis = [c for s in spans for c in s["chars"] if not c[0].isspace()]
    if not vis:
        return {**ln, "spans": []}
    return {**ln, "spans": spans, "size": max(spans, key=lambda s: len(s["chars"]))["size"], "x0": min(c[1] for c in vis), "x1": max(c[1] + c[3] for c in vis)}


def page_boxes(doc, page, chooser, only=None):
    """페이지의 텍스트 상자 목록. only(점 또는 사각형)를 주면 그 부분만 자세히 만든다."""
    lines, own = _read_lines(page), []
    for m in load_models(doc, page):
        inside, lines = _claim(page, m, lines)
        if inside:
            own.append({**m, "own": 1, "src": [[ln["x0"], ln["y"] - .5 * ln["size"], ln["x1"], ln["y"] - .1 * ln["size"], ln["ang"]] for ln in inside]})
    groups = _group(_merge_same_line(*_cells(page, lines)))
    out = [chooser.complete(m) for m in own if only is None or _touch(box_rect(m), only)]
    for g in groups:
        if only is not None and not _touch(_group_rect(g), only):
            continue
        out.append(chooser.complete(_box_from_group(page, g, chooser, groups)))
    return out


_RTL = re.compile("[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff\U00010800-\U00010fff\U0001e800-\U0001efff]")


def is_rtl(box):
    """오른쪽에서 왼쪽으로 쓰는 글이 들어 있는지. 글자 순서를 되살릴 수 없어 고치면 글이 망가진다."""
    return bool(_RTL.search(box_text(box)))


def _group_rect(g):
    r = pymupdf.Rect(min(i["x0"] for i in g), g[0]["y"] - ASC * g[0]["size"], max(i["x1"] for i in g),
                     g[-1]["y"] + DSC * g[-1]["size"])
    a = math.radians(g[0]["ang"])
    pts = [_rot(p, a) for p in (r.tl, r.tr, r.br, r.bl)]
    xs, ys = zip(*pts)
    return pymupdf.Rect(min(xs), min(ys), max(xs), max(ys))


def _touch(r, what):
    if len(what) == 2:
        return pymupdf.Point(what) in (r + (-1.5, -1.5, 1.5, 1.5))
    return r.intersects(pymupdf.Rect(what))


def outline_rects(page):
    """편집 모드에서 마우스를 올렸을 때 보여 줄 문단 영역만 빠르게 구한다."""
    return [_group_rect(g) for g in _group(_merge_same_line(*_cells(page, _read_lines(page))))]


# ───────────────────────── PDF 고치기 ─────────────────────────
def remove_boxes(doc, page, boxes):
    """여러 상자의 글자를 제거한다. 지워졌는지는 끝에 한 번만 확인한다."""
    src = [s for b in boxes for s in remove_box(doc, page, b, False) or ()]
    if src:
        with aside(doc, page):
            _sweep(page, src)


def _sweep(page, src):
    """높이 정보가 잘못된 글꼴은 글자 가운데를 짚어도 지워지지 않는다. 남은 글자는 글자 칸 전체로 다시 지운다."""
    left = _left_over(page, src)
    if left:
        for r in left:
            page.add_redact_annot(r, cross_out=False)
        page.apply_redactions(images=0, graphics=0, text=pymupdf.PDF_REDACT_TEXT_REMOVE)


def remove_box(doc, page, box, check=True):
    """상자의 원래 글자를 PDF 내용에서 실제로 제거한다."""
    if box.get("own"):
        models = [m for m in load_models(doc, page) if m["id"] != box["id"]]
        done = _remove_marked(doc, page, box["id"])
        save_models(doc, page, models)
        if done:
            return
    src = box.get("src")
    if not src:
        return
    loosen(doc, page)
    with aside(doc, page):
        for x0, y0, x1, y1, ang in src:
            a = math.radians(ang)
            pts = [pymupdf.Point(_rot(p, a)) for p in ((x0 + .2, y0), (x1 - .2, y0), (x0 + .2, y1), (x1 - .2, y1))]
            page.add_redact_annot(pymupdf.Quad(*pts), cross_out=False)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_NONE, graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
                              text=pymupdf.PDF_REDACT_TEXT_REMOVE)
        if check:
            _sweep(page, src)
        if box.get("lines"):                # 밑줄·취소선은 선으로 그려져 있으므로 따로 지운다
            for x0, x1, y in box["lines"]:
                page.add_redact_annot(pymupdf.Rect(x0 - 1.5, y - 1.8, x1 + 1.5, y + 1.8), cross_out=False)
            page.apply_redactions(images=0, graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED, text=pymupdf.PDF_REDACT_TEXT_NONE)
    return src


def _left_over(page, src):
    """지웠어야 하는데 남은 글자들의 자리."""
    out = []
    rows = [s for s in src if not s[4]]
    if not rows:
        return out
    clip = pymupdf.Rect(min(s[0] for s in rows) - 2, min(s[1] for s in rows) - 20, max(s[2] for s in rows) + 2, max(s[3] for s in rows) + 20)
    for b in _body(page):
        if not clip.intersects(b["bbox"]):
            continue
        for ln in b.get("lines", ()):
            for sp in ln["spans"]:
                for c in sp["chars"]:
                    x, y = c["origin"]
                    up = sp["size"] * .2
                    if not c["c"].isspace() and any(x0 - .1 <= x < x1 - .2 and y0 < y - max(up, (y1 - y0) * .1) < y1 + (y1 - y0) * (up < .5)
                                                    for x0, y0, x1, y1, _ in rows):
                        a = pymupdf.Rect(c["bbox"])
                        out.append(pymupdf.Rect(a.x0 + a.width * .3, a.y0, a.x1 - a.width * .3, max(a.y1, y)))
    return out


def _remove_marked(doc, page, bid):
    pat = re.compile(rb"/PEBox\s*<<\s*/ID\s*/b" + bid.encode() + rb"\s*>>\s*BDC.*?\bEMC\b", re.S)
    for x in page.get_contents():
        s = doc.xref_stream(x)
        if s and bid.encode() in s:
            n, k = pat.subn(b"", s)
            if k:
                doc.update_stream(x, n)
                return True
    return False


def _font_dict_owner(doc, page):
    """페이지 자원의 Font 사전이 있는 (xref, 경로)를 돌려준다."""
    x, path = page.xref, "Resources"
    t, v = doc.xref_get_key(x, "Resources")
    if t == "null":                     # 상위 노드에서 물려받은 자원을 페이지로 복사
        p = x
        while t == "null":
            pt, pv = doc.xref_get_key(p, "Parent")
            if pt != "xref":
                break
            p = int(pv.split()[0])
            t, v = doc.xref_get_key(p, "Resources")
        doc.xref_set_key(page.xref, "Resources", v if t != "null" else "<<>>")
        t, v = doc.xref_get_key(page.xref, "Resources")
    if t == "xref":
        x, path = int(v.split()[0]), ""
    return x, path


def _res_set(doc, page, cat, name, value):
    x, path = _font_dict_owner(doc, page)
    key = f"{path}/{cat}" if path else cat
    t, v = doc.xref_get_key(x, key)
    if t == "xref":
        doc.xref_set_key(int(v.split()[0]), name, value)
    else:
        if t == "null":
            doc.xref_set_key(x, key, "<<>>")
        doc.xref_set_key(x, f"{key}/{name}", value)


def _fmt(*v):
    return " ".join(f"{round(x, 4):g}" if abs(x) < 1e5 else f"{x:.2f}" for x in v)


def box_operators(doc, page, box, pool, qdoc=None):
    """상자를 PDF 그리기 명령으로 바꾼다."""
    qdoc = qdoc or build_document(box)
    lay = qdoc._layout
    a = math.radians(box["angle"])
    c, s = math.cos(a), math.sin(a)
    # 상자(단위 K) → 페이지 → PDF 사용자 좌표
    m = pymupdf.Matrix(1 / K, 1 / K) * pymupdf.Matrix(c, s, -s, c, box["x"], box["y"]) * ~page.transformation_matrix
    unit = 1 / K
    items, used = [], {}
    for block, li, base in lay.lines:
        bl = block.layout()
        ln = bl.lineAt(li)
        st, en = ln.textStart(), ln.textStart() + ln.textLength()
        text = block.text()
        it = block.begin()
        while not it.atEnd():
            fr = it.fragment()
            it += 1
            fa = max(fr.position() - block.position(), st)
            fb = min(fr.position() - block.position() + fr.length(), en)
            if fa >= fb:
                continue
            f = fr.charFormat()
            col = f.foreground().color() if f.hasProperty(QTextFormat.ForegroundBrush) else QColor("black")
            z = float(f.property(P_SIZE) or 11)
            k, up = shift_of(f)
            size, dy = z * k, -up * z * K
            glyphs = []
            flags = QTextLayout.RetrieveGlyphIndexes | QTextLayout.RetrieveGlyphPositions | \
                QTextLayout.RetrieveStringIndexes | QTextLayout.RetrieveString
            found = bl.glyphRuns(fa, fb - fa, flags)
            order = sorted({i for gr in found for i in gr.stringIndexes()}) + [None]
            nxt = {v: order[k + 1] for k, v in enumerate(order[:-1])}
            for gr in found:
                raw = gr.rawFont()
                gids, pos, idx = gr.glyphIndexes(), gr.positions(), gr.stringIndexes()
                try:
                    pf = pool.get(raw)
                except (KeyError, IndexError):
                    continue
                chars = {pf.glyph(raw, ch): ch for ch in set(text[fa:fb])}
                src = gr.sourceString() or text
                for k, g in enumerate(gids):
                    u = chars.get(g)
                    if u is None and idx:       # 합자처럼 글자 하나와 바로 대응하지 않는 글리프
                        e = nxt[idx[k]]
                        u = src[idx[k]:e if e is not None else idx[k] + 1]
                    pf.add(g, (u or "").replace("\u2028", ""))
                used[pf.res] = pf
                glyphs += [(pf, g, p.x(), p.y()) for g, p in zip(gids, pos)]
            if len(found) > 1:                  # 대체 글꼴이 섞여도 읽는 순서대로 기록
                glyphs.sort(key=lambda v: v[2])
            x0 = ln.cursorToX(fa)
            x1 = ln.cursorToX(fb)
            x0, x1 = (v[0] if isinstance(v, tuple) else v for v in (x0, x1))
            if fb == en:
                x1 = min(x1, ln.position().x() + ln.naturalTextWidth()) if text[fa:fb].strip() else x1
            items.append((glyphs, col, size, dy, f.fontStretch() or 100, f.fontItalic(), bool(f.property(P_BOLD)),
                          (f.property(P_UO) or .13) if f.fontUnderline() else 0, f.fontStrikeOut(), base, x0, x1, z))
    for pf in used.values():
        pf.prepare()
    out = [f"/PEBox<</ID/b{box['id']}>>BDC q"]
    gs = {}
    for glyphs, col, size, dy, hs, italic, bold, ul, so, base, x0, x1, z in items:
        rgb = _fmt(col.redF(), col.greenF(), col.blueF())
        al = round(col.alphaF(), 3)
        out.append("q")
        if al < 1:
            nm = gs[al] = f"PEa{int(al * 1000)}"
            out.append(f"/{nm} gs")
        out.append(f"{rgb} rg")
        fs = size
        lines = []
        j = 0
        while j < len(glyphs):
            pf, _, gx, gy = glyphs[j]
            slant = .21 if italic and not pf_is_italic(pf) else 0
            tj, buf, x = [], "", gx
            while j < len(glyphs) and glyphs[j][0] is pf and abs(glyphs[j][3] - gy) < .5:
                _, gid, want, _ = glyphs[j]
                d = (want - x) * unit
                if abs(d) > .003:
                    tj.append(f"<{buf}>" if buf else "")
                    tj.append(_fmt(-d * 1000 / (fs * hs / 100)))
                    buf = ""
                    x = want
                buf += f"{pf.codes(gid):04X}"
                x += pf.advance(gid) / 1000 * fs * hs / 100 * K
                j += 1
            tj.append(f"<{buf}>")
            # 글자 좌표(y 위쪽) → 상자 좌표(y 아래쪽)
            tm = pymupdf.Matrix(K, 0, slant * K, -K, gx, base + dy) * m
            lines.append(f"/{pf.res} {_fmt(fs)} Tf {_fmt(hs)} Tz {_fmt(*tm)} Tm [{''.join(tj)}]TJ")
        if lines:
            tr = f"2 Tr {_fmt(size * .035)} w {rgb} RG 1 j " if bold else ""
            out.append("BT " + tr + "\n".join(lines) + " ET")
        for on, off, th in ((ul, ul, .055), (so, -.28, .055)):
            if on and x1 > x0:
                y = base + dy + off * size * K
                pts = [pymupdf.Point(p) * m for p in ((x0, y), (x1, y), (x1, y + th * size * K), (x0, y + th * size * K))]
                out.append(f"{_fmt(*pts[0])} m {_fmt(*pts[1])} l {_fmt(*pts[2])} l {_fmt(*pts[3])} l h f")
        out.append("Q")
    out.append("Q EMC")
    return "\n".join(out), used, gs, lay


def pf_is_italic(pf):
    if not hasattr(pf, "_it"):
        o = pf.t.get("OS/2", b"")
        pf._it = bool(len(o) > 63 and o[63] & 1) or bool(pf.t["head"][45] & 2)
    return pf._it


def append_content(doc, page, ops):
    """기존 그래픽 상태에 영향받지 않도록 감싼 뒤 내용을 덧붙인다."""
    if not page.is_wrapped:
        page.wrap_contents()
    pymupdf.TOOLS._insert_contents(page, ("\n" + ops + "\n").encode("latin-1"), True)


def write_box(doc, page, box, pool, qdoc=None, flush=True):
    """상자를 페이지에 쓴다. 다시 편집할 수 있도록 모델도 함께 저장한다.

    여러 상자를 이어서 쓸 때는 flush=False로 두고 마지막에 pool.flush()를 한 번만 부른다.
    """
    if not _squash(box_text(box)):
        return None
    box = {k: v for k, v in box.items() if k not in ("src", "own", "lines", "lost")}
    box["id"] = uuid.uuid4().hex[:12]
    qdoc = qdoc or build_document(box)
    box["w"] = round(qdoc._layout.width / K, 3)
    ops, used, gs, lay = box_operators(doc, page, box, pool, qdoc)
    box["h"] = round(max(box["h"], lay.content_h / K) if box["valign"] != "top" else lay.content_h / K, 3)
    box["pf"] = [pf.name for pf in used.values()]
    for pf in used.values():
        if flush:
            pf.flush()
        _res_set(doc, page, "Font", pf.res, f"{pf.xref} 0 R")
    for al, nm in gs.items():
        _res_set(doc, page, "ExtGState", nm, f"<</Type/ExtGState/ca {al}/CA {al}>>")
    append_content(doc, page, ops)
    save_models(doc, page, load_models(doc, page) + [box])
    return box


class unrotated:
    """편집하는 동안 페이지 회전을 잠시 0으로 둔다."""

    def __init__(self, page):
        self.page = page
        self.rot = page.rotation

    def __enter__(self):
        if self.rot:
            self.page.set_rotation(0)
        return self.page

    def __exit__(self, *a):
        if self.rot:
            self.page.set_rotation(self.rot)
