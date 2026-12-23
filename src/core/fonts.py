"""글꼴 이름 찾기(시스템)와 PDF 내장 글꼴 되살리기."""
import math
import hashlib
import io
import logging
import os
import re
import struct
import zlib
from pathlib import Path

from PySide6.QtCore import QByteArray
from PySide6.QtGui import QFont, QFontDatabase, QFontMetrics, QGuiApplication, QRawFont

from .paths import load_json, save_json

logging.getLogger("fontTools").setLevel(logging.ERROR)

# PDF 표준 글꼴은 파일에 넣지 않는 것이 규칙이라, 윈도우에 있는 같은 규격의 글꼴로 그린다
_ALIASES = {
    "helvetica": "arial", "helveticabold": "arialboldmt", "helveticaoblique": "arialitalicmt",
    "helveticaboldoblique": "arialbolditalicmt", "timesroman": "timesnewromanpsmt",
    "timesbold": "timesnewromanpsboldmt", "timesitalic": "timesnewromanpsitalicmt",
    "timesbolditalic": "timesnewromanpsbolditalicmt", "courier": "couriernewpsmt",
    "courierbold": "couriernewpsboldmt", "courieroblique": "couriernewpsitalicmt",
}
EXT = ("ttf", "otf", "cff", "cid", "pfa")
_SERIF = re.compile(r"batang|mj(?![a-z])|mjo|myeong|myungjo|명조|바탕|serif(?!.*sans)|times|roman|garamond|georgia|cambria|song|ming|mincho|궁서|^cm(r|ti|bx|mi|sl)", re.I)
_LATIN = re.compile(r"helvet|arial|univers|frutiger|swiss|myriad|segoe|roboto|calibri|verdana|tahoma", re.I)
_MONO = re.compile(r"mono|courier|consol|code|gulimche|dotumche|batangche", re.I)


def strip_tag(name):
    return re.sub(r"^[A-Z]{6}\+", "", name or "")


def ps_name(name):
    """PDF 글꼴 이름을 영문·숫자만 있는 고유한 이름으로 바꾼다(한글 이름끼리 겹치지 않게 한다)."""
    n = strip_tag(name)
    p = re.sub(r"[^!-~]|[()<>\[\]{}/%#]", "", n)
    return p if p and p == n else f"{p or 'Font'}-{zlib.crc32(n.encode()):08x}"


def base_of(family):
    """내장 글꼴 이름 "이름 (원본 3)"에서 PDF 글꼴 이름을 돌려준다. 내장 글꼴이 아니면 None."""
    m = re.fullmatch(r"(.+) \(원본 \d+\)", family or "")
    return m and m.group(1)


def norm(name):
    return re.sub(r"[\s\-_,.]", "", strip_tag(name)).lower()


def _font_dirs():
    win = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    user = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Windows/Fonts"
    return [d for d in (win, user, Path("/usr/share/fonts")) if d.is_dir()]


def _read_face(f, off):
    """sfnt 한 벌의 이름·굵기·기울임만 읽는다(글리프는 읽지 않음)."""
    f.seek(off)
    head = f.read(12)
    if head[:4] not in (b"\0\1\0\0", b"OTTO", b"true"):
        return None
    n = struct.unpack(">H", head[4:6])[0]
    tabs = {}
    rec = f.read(16 * n)
    for i in range(n):
        tag, _, o, ln = struct.unpack(">4sLLL", rec[16 * i:16 * i + 16])
        tabs[tag] = (o, ln)
    if b"name" not in tabs:
        return None
    f.seek(tabs[b"name"][0])
    data = f.read(tabs[b"name"][1])
    cnt, so = struct.unpack(">HH", data[2:6])
    names = {}
    ko = {}
    for i in range(cnt):
        pid, _, lang, nid, ln, o = struct.unpack(">6H", data[6 + 12 * i:18 + 12 * i])
        if nid not in (1, 4, 6, 16):
            continue
        raw = data[so + o:so + o + ln]
        try:
            s = raw.decode("utf-16-be" if pid in (0, 3) else "latin-1").strip("\0 ")
        except UnicodeDecodeError:
            continue
        if not s:
            continue
        if pid == 3 and lang == 0x412:
            ko[nid] = s
        names.setdefault(nid, [])
        if s not in names[nid]:
            names[nid].append(s)
    weight, italic = 400, False
    if b"OS/2" in tabs:
        f.seek(tabs[b"OS/2"][0])
        os2 = f.read(64)
        weight = struct.unpack(">H", os2[4:6])[0]
        italic = bool(struct.unpack(">H", os2[62:64])[0] & 1)
    fams = names.get(16, []) + names.get(1, [])
    same = [[names[k], ko.get(k)] for k in (16, 1) if k in names]        # 언어만 다른 같은 글꼴 이름끼리 묶는다
    return {"ps": names.get(6, []) + names.get(4, []), "fam": fams, "same": same,
            "w": weight, "i": italic, "var": b"fvar" in tabs}


class FontIndex:
    """설치된 글꼴의 PostScript 이름 → (Qt 글꼴 이름, 굵기, 기울임)."""

    def __init__(self):
        self._map = None
        self.korean = {}
        self._same = {}
        self._families = None
        self._raw = {}
        self._stand = {}

    @property
    def families(self):
        if self._families is None:
            self._families = {f for f in QFontDatabase.families() if not f.startswith("@")}
        return self._families

    def _load(self):
        if self._map is not None:
            return
        files = []
        for d in _font_dirs():
            for root, _, names in os.walk(d):
                files += [os.path.join(root, n) for n in names if n.lower().endswith((".ttf", ".otf", ".ttc"))]
        sig = [len(files), max((int(os.path.getmtime(p)) for p in files), default=0), 3]
        cache = load_json("fonts.json", {})
        if cache.get("sig") != sig:
            faces = []
            for p in files:
                try:
                    with open(p, "rb") as f:
                        offs = [0]
                        if f.read(4) == b"ttcf":
                            f.seek(8)
                            k = struct.unpack(">L", f.read(4))[0]
                            offs = struct.unpack(f">{k}L", f.read(4 * k))
                        for o in offs:
                            face = _read_face(f, o)
                            if face:
                                faces.append(face)
                except (OSError, struct.error):
                    continue
            cache = {"sig": sig, "faces": faces}
            save_json("fonts.json", cache)
        self._map = {}
        for face in cache["faces"]:
            fam = next((x for x in face["fam"] if x in self.families), None)
            if not fam:
                continue
            for names, ko in face["same"]:              # 윈도우는 한 글꼴을 'Gulim'과 '굴림'처럼 언어별로 따로 알려 준다
                here = sorted((x for x in names if x in self.families), key=lambda x: not x.isascii())
                if here:
                    self._same.update((x, here[0]) for x in here[1:] if x != here[0])
                    if ko and ko != here[0]:
                        self.korean[here[0]] = ko
            hit = (fam, face["w"], face["i"])
            for n in face["ps"]:
                self._map.setdefault(norm(n), hit)
            if 350 <= face["w"] <= 500 and not face["i"]:
                for n in face["fam"]:
                    self._map.setdefault(norm(n), hit)

    def one(self, family):
        """언어별 이름이 여럿인 글꼴을 한 이름으로 모은다('굴림' → 'Gulim')."""
        self._load()
        return self._same.get(family, family)

    def display(self, family):
        family = self.one(family)
        return self.korean.get(family, family)

    def resolve(self, name):
        """PDF 글꼴 이름과 같은 글꼴이 설치되어 있으면 (이름, 굵기, 기울임)을 돌려준다."""
        self._load()
        key = norm(name)
        key = _ALIASES.get(key, key)
        if key in self._map:
            return self._map[key]
        w, it = style_hint(name)
        base = re.sub(r"(extra|ultra|semi|demi)?(bold|light)|italic|oblique|regular|medium|black|heavy|thin|psmt|mt$", "", key)
        hit = self._map.get(base)
        return (hit[0], w, it) if hit else None

    def _face(self, family):
        raw = self._raw.get(family)
        if raw is None:
            raw = self._raw[family] = QRawFont.fromFont(QFont(family))
        return raw

    def draws(self, family, ch):
        """supportsCharacter는 한글 등에서 틀린 답을 주므로 글리프 번호로 확인한다."""
        g = self._face(family).glyphIndexesForString(ch)
        return bool(g and g[0])

    def cover(self, families, text):
        """text를 모두 그릴 수 있는 첫 글꼴만 고른다. 목록을 다 넘기면 Qt가 모든 글꼴을 읽어 느려진다."""
        for f in families:
            if all(self.draws(f, c) for c in text):
                return [f]
        return families

    def missing(self, family, text):
        """그 글꼴에 없는 글자가 있는지(기호 글꼴의 전용 문자 확인용)."""
        return any(not self.draws(family, c) for c in set(text) if "\ue000" <= c <= "\uf8ff")

    def stand_in(self, name, weight=400):
        """원본 글꼴에 없는 글자를 대신 그릴 글꼴 목록과 굵기. 한글·영문·기호가 모두 나오도록 여러 개를 준다."""
        key = (strip_tag(name), weight)
        if key not in self._stand:
            self._stand[key] = self._stand_in(*key)
        return self._stand[key]

    def _stand_in(self, name, weight):
        serif = bool(_SERIF.search(name))
        first = [self.similar(name)] if serif or _MONO.search(name) else ["Arial"] if _LATIN.search(name) else []
        fams = [f for f in dict.fromkeys((*first, "Pretendard", "Malgun Gothic", "Noto Sans CJK KR", "Segoe UI Symbol", "Segoe UI Emoji"))
                if QFontDatabase.hasFamily(f)]
        return fams or [self.similar(name)], min(weight, 700)

    def similar(self, name):
        """같은 글꼴이 없을 때 모양이 비슷한 설치 글꼴."""
        n = strip_tag(name)
        want = (["Batang", "바탕", "Noto Serif CJK KR"] if _SERIF.search(n) else
                ["Consolas", "D2Coding", "Noto Sans Mono CJK KR"] if _MONO.search(n) else [])
        for f in want + ["Malgun Gothic", "맑은 고딕", "Noto Sans CJK KR"]:
            if f in self.families:
                return f
        return "Arial"


def style_hint(name):
    n = strip_tag(name).lower()
    w = 400
    for pat, val in (("thin|hairline", 100), ("extralight|ultralight", 200), ("light", 300), ("medium", 500),
                     ("semibold|demi", 600), ("extrabold|ultrabold", 800), ("black|heavy", 900), ("bold", 700)):
        if re.search(pat, n):
            w = val
            break
    return w, bool(re.search("italic|oblique|기울", n))


index = FontIndex()


def _from_type1(buf):
    """LaTeX 문서에 흔한 Type 1 글꼴을 OpenType으로 바꾼다."""
    import tempfile

    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.t2CharStringPen import T2CharStringPen
    from fontTools.t1Lib import T1Font
    fd, path = tempfile.mkstemp(".t1")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(buf)
            if b"cleartomark" not in buf:       # PDF에서는 끝부분이 생략되기도 한다
                f.write(b"\n" + (b"0" * 64 + b"\n") * 8 + b"cleartomark\n")
        t1 = T1Font(path, kind="OTHER")
        t1.parse()
    finally:
        os.remove(path)
    glyphs = t1.getGlyphSet()
    order = list(t1.font["CharStrings"])
    if ".notdef" in order:                      # FreeType은 .notdef를 0번과 맞바꾼다
        k = order.index(".notdef")
        order[0], order[k] = order[k], order[0]
    strings, metrics = {}, {}
    for g in order:
        gl = glyphs[g]
        probe = T2CharStringPen(0, glyphs)
        gl.draw(probe)
        w = round(gl.width or 0)
        pen = T2CharStringPen(w, glyphs)
        gl.draw(pen)
        strings[g] = pen.getCharString()
        metrics[g] = (w, 0)
    fb = FontBuilder(1000, isTTF=False)
    fb.setupGlyphOrder(order)
    fb.setupCFF("Embedded", {}, strings, {})
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=880, descent=-120)
    fb.setupMaxp()
    return fb.font, fb, order


def _cmap_table(table):
    """{유니코드: 글리프} → cmap 표(형식 4와 12)."""
    segs = []
    for u, g in sorted(table.items()):
        if segs and segs[-1][1] == u - 1 and segs[-1][2] + (u - segs[-1][0]) == g:
            segs[-1][1] = u
        else:
            segs.append([u, u, g])
    low = [x for x in segs if x[1] < 0xFFFF] + [[0xFFFF, 0xFFFF, 0]]
    n = len(low)
    r = 1
    while r * 2 <= n:
        r *= 2
    arr = lambda v: struct.pack(f">{n}H", *[x & 0xFFFF for x in v])
    body = arr([x[1] for x in low]) + b"\0\0" + arr([x[0] for x in low]) + arr([x[2] - x[0] if x[0] != 0xFFFF else 1 for x in low]) + arr([0] * n)
    f4 = struct.pack(">7H", 4, 14 + len(body), 0, 2 * n, 2 * r, r.bit_length() - 1, 2 * (n - r)) + body
    f12 = struct.pack(">HHLLL", 12, 0, 16 + 12 * len(segs), 0, len(segs)) + b"".join(struct.pack(">LLL", *x) for x in segs)
    return struct.pack(">HHHHLHHL", 0, 2, 3, 1, 20, 3, 10, 20 + len(f4)) + f4 + f12


def _name_table(names):
    recs, data = [], b""
    for nid, text in sorted(names.items()):
        raw = text.encode("utf-16-be")
        recs.append(struct.pack(">6H", 3, 1, 0x409, nid, len(raw), len(data)))
        data += raw
    return struct.pack(">HHH", 0, len(recs), 6 + 12 * len(recs)) + b"".join(recs) + data


def _wrap(tables, version, table, upm, name, family, weight):
    """글꼴 데이터에 문자표·이름 등 빠진 표를 직접 만들어 붙인다(다시 압축하지 않아 빠르다)."""
    from .pdffont import build_sfnt
    bold = weight >= 600
    ps = ps_name(name)
    style = "Bold" if bold else "Regular"
    chars = [u for u in table if u < 0x10000] or [32]
    asc, desc = round(upm * .88), round(upm * .12)
    t = dict(tables)
    t["cmap"] = _cmap_table(table)
    t["name"] = _name_table({1: family, 2: style, 3: family, 4: family, 6: ps, 16: family, 17: style})
    t["post"] = struct.pack(">LLhhLLLLL", 0x30000, 0, -100, 50, 0, 0, 0, 0, 0)
    t["OS/2"] = struct.pack(">HhHHHhhhhhhhhhhh10sLLLL4sHHHhhhHHLLhhHHH", 4, upm // 2, weight, 5, 0, upm // 2, upm // 2, 0, 0, upm // 2, upm // 2, 0,
                            upm // 3, upm // 20, upm // 4, 0, bytes(10), 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, 0xFFFFFFFF, b"PEDT", 0x20 if bold else 0x40,
                            min(chars), max(chars), asc, -desc, 0, round(upm * .95), round(upm * .25), 1, 0, upm // 2, round(upm * .7), 0, 32, 2)
    head = bytearray(t["head"])
    head[44:46] = b"\0\1" if bold else b"\0\0"
    t["head"] = bytes(head)
    return build_sfnt(t, version)


def _rebuild(name, ext, buf, cmap, family, weight, widths=None):
    """PDF에 들어 있던 글꼴 조각에 문자표를 붙여 다시 쓸 수 있는 글꼴로 만든다.

    cmap은 {유니코드: 번호}. 번호는 CID 방식 CFF면 CID, 그 밖에는 글리프 번호다. widths는 {CID: 폭}, 기본 폭은 키 None.
    """
    from fontTools.pens.basePen import NullPen
    from fontTools.ttLib import TTFont, newTable

    given = widths if ext == "pfa" else None
    if ext == "pfa":
        font, _, order = _from_type1(buf)
        out = io.BytesIO()
        font["cmap"] = _empty_cmap()
        font.save(out)
        buf = out.getvalue()
    sfnt = buf[:4] in (b"\0\1\0\0", b"OTTO", b"true")
    if sfnt:
        font = TTFont(io.BytesIO(buf), lazy=True)
        keep = ("head", "hhea", "maxp", "hmtx", "loca", "glyf", "cvt ", "fpgm", "prep", "CFF ")
        t = {k: font.reader[k] for k in keep if k in font.reader}
        upm, count = font["head"].unitsPerEm, font["maxp"].numGlyphs
        if "CFF " in t and count < 2000 and ext != "pfa":
            names = font.getGlyphOrder()
        else:
            names = ()
        version = b"OTTO" if "CFF " in t else b"\0\1\0\0"
        cid = False
        if given and count > 2:                 # 글꼴 안의 폭이 모두 같게 적혀 있으면 PDF에 적힌 폭을 쓴다
            old = [font["hmtx"].metrics[g][0] for g in font.getGlyphOrder()]
            if len(set(old[1:])) == 1:
                t["hmtx"] = b"".join(struct.pack(">HH", max(0, round(given.get(i, w * 1000 / upm) * upm / 1000)), 0) for i, w in enumerate(old))
                t["hhea"] = t["hhea"][:34] + struct.pack(">H", count)
    else:
        font = TTFont(sfntVersion="OTTO")
        cff = newTable("CFF ")
        cff.decompile(buf, font)
        top = cff.cff[0]
        names = top.charset
        count = len(names)
        upm = round(1 / (getattr(top, "FontMatrix", None) or [0.001])[0]) or 1000
        cid = hasattr(top, "ROS")
        if cid:                                 # CID → 글리프 번호
            nums = [int(g[3:]) if g.startswith("cid") else 0 for g in names]
            where = {c: i for i, c in enumerate(nums)}
            cmap = {u: where[c] for u, c in cmap.items() if c in where}
        if cid and widths:
            k = upm / 1000
            adv = [max(0, round(widths.get(c, widths.get(None, 1000)) * k)) for c in nums]
        else:
            adv = []
            for g in names:
                cs = top.CharStrings[g]
                cs.draw(NullPen())
                adv.append(max(0, round(getattr(cs, "width", 0) or 0)))
        asc, desc = round(upm * .88), round(upm * .12)
        t = {"CFF ": buf, "hmtx": b"".join(struct.pack(">Hh", w, 0) for w in adv),
             "maxp": struct.pack(">LH", 0x5000, count),
             "hhea": struct.pack(">LhhhHhhhhhhhhhhhH", 0x10000, asc, -desc, 0, max(adv), 0, 0, upm, 1, 0, 0, 0, 0, 0, 0, 0, count),
             "head": struct.pack(">LLLLHHQQhhhhHHhhh", 0x10000, 0x10000, 0, 0x5F0F3CF5, 3, upm, 0, 0, 0, -desc, upm, asc, 0, 8, 2, 0, 0)}
        version = b"OTTO"
    if not cid and names and ext != "ttf":      # 글리프 이름이 있는 글꼴은 이름으로 보충
        from fontTools.agl import toUnicode
        for i, g in enumerate(names):
            u = toUnicode(g)
            if len(u) == 1:
                cmap.setdefault(ord(u), i)
    table = {u: g for u, g in cmap.items() if 0 < g < count and 31 < u < 0x110000}
    if "glyf" in t and "loca" in t:             # 문자표에는 있어도 윤곽선이 빠진 글자는 없는 글자로 본다
        long_ = struct.unpack(">h", t["head"][50:52])[0]
        n = len(t["loca"]) // (4 if long_ else 2)
        loca = struct.unpack(f">{n}{'L' if long_ else 'H'}", t["loca"][:n * (4 if long_ else 2)])
        table = {u: g for u, g in table.items() if g + 1 < n and loca[g + 1] > loca[g] or chr(u).isspace()}
    if not table:
        return None, ()
    return _wrap(t, version, table, upm, name, family, weight), set(table)


def _empty_cmap():
    from fontTools.ttLib import newTable
    c = newTable("cmap")
    c.tableVersion, c.tables = 0, []
    return c


def _simple_widths(doc, xref, cmap):
    """단순 글꼴의 {글리프 번호: 폭}."""
    kind, v = doc.xref_get_key(xref, "Widths")
    if kind == "xref":
        v = doc.xref_object(int(v.split()[0]), compressed=True)
    if kind not in ("xref", "array"):
        return None
    ws = [float(x) for x in re.findall(r"[-\d.]+", v)]
    first = int(doc.xref_get_key(xref, "FirstChar")[1] or 0)
    uni = _to_unicode(doc, xref)
    return {cmap[u]: ws[c - first] for c, u in uni.items() if u in cmap and 0 <= c - first < len(ws)} or None


def _cid_widths(doc, xref):
    """CID 글꼴의 글자 폭 {CID: 폭, None: 기본 폭}."""
    x = _descendant(doc, xref)
    if not x:
        return None
    t, v = doc.xref_get_key(x, "DW")
    out = {None: float(v) if t in ("int", "float") else 1000.0}
    t, v = doc.xref_get_key(x, "W")
    if t == "xref":
        v = doc.xref_object(int(v.split()[0]), compressed=True)
    elif t != "array":
        return out
    tok = re.findall(r"\[|\]|-?\d*\.?\d+", v.strip()[1:-1])
    i = 0
    while i + 1 < len(tok):
        c = int(float(tok[i]))
        if tok[i + 1] == "[":
            i += 2
            while i < len(tok) and tok[i] != "]":
                out[c] = float(tok[i])
                c += 1
                i += 1
            i += 1
        elif i + 2 < len(tok):
            for k in range(c, int(float(tok[i + 1])) + 1):
                out[k] = float(tok[i + 2])
            i += 3
        else:
            break
    return out


def _to_unicode(doc, xref):
    """글꼴의 ToUnicode 표를 {코드: 유니코드}로 읽는다."""
    t, v = doc.xref_get_key(xref, "ToUnicode")
    data = doc.xref_stream(int(v.split()[0])) if t == "xref" else None
    if not data:
        return {}
    out = {}

    def one(h):
        h = re.sub(rb"\s", b"", h)
        u = bytes.fromhex(h.decode()).decode("utf-16-be", "ignore") if len(h) % 4 == 0 else ""
        return ord(u) if len(u) == 1 else None
    for blk in re.findall(rb"beginbfchar(.*?)endbfchar", data, re.S):
        for c, u in re.findall(rb"<([0-9A-Fa-f\s]+)>\s*<([0-9A-Fa-f\s]*)>", blk):
            out[int(c, 16)] = one(u)
    for blk in re.findall(rb"beginbfrange(.*?)endbfrange", data, re.S):
        for lo, hi, arr, u in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(?:\[(.*?)\]|<([0-9A-Fa-f\s]+)>)", blk, re.S):
            a, b = int(lo, 16), min(int(hi, 16), int(lo, 16) + 65535)
            if arr:
                for i, h in enumerate(re.findall(rb"<([0-9A-Fa-f\s]+)>", arr)):
                    out[a + i] = one(h)
            else:
                s = one(u)
                if s is not None:
                    out.update({a + i: s + i for i in range(b - a + 1)})
    return {c: u for c, u in out.items() if u}


def _descendant(doc, xref):
    """Type0 글꼴이 실제로 쓰는 하위 글꼴의 xref(없으면 0). 배열이 따로 저장된 경우도 처리한다."""
    v = doc.xref_get_key(xref, "DescendantFonts")[1] or ""
    m = re.search(r"(\d+) 0 R", v)
    if m and not v.lstrip().startswith("["):
        obj = doc.xref_object(int(m.group(1)), compressed=True)
        if obj.lstrip().startswith("["):
            m = re.search(r"(\d+) 0 R", obj)
    return int(m.group(1)) if m else 0


def _outlines(buf):
    """트루타입 글꼴의 {글리프 번호: 폭(글자 크기의 배수)}. 윤곽선이 있는 것만. 다른 형식이면 None."""
    if buf[:4] not in (b"\0\1\0\0", b"true"):
        return None
    try:
        n = struct.unpack(">H", buf[4:6])[0]
        t = {buf[12 + 16 * i:16 + 16 * i]: struct.unpack(">LL", buf[20 + 16 * i:28 + 16 * i]) for i in range(n)}
        cut = lambda k: buf[t[k][0]:sum(t[k])]
        head, loca, hm = cut(b"head"), cut(b"loca"), cut(b"hmtx")
        long_, upm, m = head[51], struct.unpack(">H", head[18:20])[0], struct.unpack(">H", cut(b"hhea")[34:36])[0]
        size = 4 if long_ else 2
        k = len(loca) // size
        at = struct.unpack(f">{k}{'L' if long_ else 'H'}", loca[:k * size])
        adv = struct.unpack(f">{2 * m}H", hm[:4 * m])[::2]
        return {g: adv[min(g, m - 1)] / upm for g in range(k - 1) if at[g + 1] > at[g]}
    except (KeyError, IndexError, struct.error):
        return None


def _fits(chars, widths, size):
    """글이 이 글꼴로 그려진 것인지: 번호마다 윤곽선이 있고, 글자 간격이 폭과 맞는지."""
    seen = good = 0
    for a, b in zip(chars, chars[1:]):
        if a[1] <= 0 or chr(max(a[0], 0)).isspace():
            continue
        seen += 1
        step = math.hypot(b[2][0] - a[2][0], b[2][1] - a[2][1]) / (size or 1)
        good += a[1] in widths and abs(step - widths[a[1]]) < .035
    if not seen:
        return all(c[1] in widths for c in chars if not chr(max(c[0], 0)).isspace())
    return good >= seen * .75


def _pdf_name(v):
    """'/Pretendard#20Bold' → 'Pretendard Bold'"""
    return re.sub(r"#([0-9A-Fa-f]{2})", lambda m: chr(int(m[1], 16)), v.lstrip("/"))


def _names(doc, xref, base):
    """이 글꼴이 불릴 수 있는 이름: BaseFont(겉과 속)와 글꼴 설명의 FontName."""
    d = _descendant(doc, xref) or xref
    out = {base, _pdf_name(doc.xref_get_key(d, "BaseFont")[1])}
    t, v = doc.xref_get_key(d, "FontDescriptor")
    if t == "xref":
        out.add(_pdf_name(doc.xref_get_key(int(v.split()[0]), "FontName")[1]))
    return out


def _cid_map(doc, xref):
    """Identity 방식 글꼴의 {유니코드: CID 또는 글리프 번호}. 문자표가 없으면 빈 사전."""
    if doc.xref_get_key(xref, "Encoding") not in (("name", "/Identity-H"), ("name", "/Identity-V")):
        return {}
    uni = _to_unicode(doc, xref)
    if not uni:
        return {}
    x = _descendant(doc, xref)
    gid = None
    if x:
        t, v = doc.xref_get_key(x, "CIDToGIDMap")
        if t == "xref":
            gid = doc.xref_stream(int(v.split()[0]))
    out = {}
    for c, u in uni.items():
        g = c if gid is None else int.from_bytes(gid[2 * c:2 * c + 2], "big")
        if g:
            out.setdefault(u, g)
    return out


def _simple_map(doc, xref, buf):
    """한 바이트 문자표를 쓰는 TrueType 글꼴(워드·리브레오피스의 영문 등)의 {유니코드: 글리프 번호}."""
    from fontTools.ttLib import TTFont
    font = TTFont(io.BytesIO(buf), lazy=True)
    if "cmap" not in font:
        return {}
    uni = _to_unicode(doc, xref)
    if not uni and "WinAnsi" in doc.xref_object(xref, compressed=True):
        uni = {c: ord(u) for c in range(33, 256) if (u := bytes([c]).decode("cp1252", "ignore"))}
    order = {g: i for i, g in enumerate(font.getGlyphOrder())}
    tabs = {(t.platformID, t.platEncID): t.cmap for t in font["cmap"].tables}
    sym, mac, win = tabs.get((3, 0), {}), tabs.get((1, 0), {}), tabs.get((3, 1), {})
    out = {}
    for c, u in uni.items():
        g = win.get(u) or sym.get(0xF000 + c) or sym.get(c) or mac.get(c)
        if g and order.get(g):
            out[u] = order[g]
    return out


class EmbeddedFonts:
    """문서에 내장된 글꼴을 편집용으로 불러오고, 문서를 닫을 때 해제한다."""

    def __init__(self):
        self._done = {}      # xref -> (family, 문자 집합, 굵기)
        self._kept = {}      # 글꼴 내용 -> _load 결과(문서를 다시 열어도 같은 글꼴은 그대로 쓴다)
        self._list = {}      # xref -> 문자표에 적힌 글자
        self._real = {}      # 이름 -> 실제 굵기
        self._same = None    # _where()의 결과
        self._ids = []
        self._n = 0

    def weight(self, doc, xref, name):
        """글꼴 설명에 적힌 굵기. 이름에 숫자만 있는 글꼴(예: Std34)도 알아낸다."""
        w = style_hint(name)[0]
        x = _descendant(doc, xref) or xref
        t, v = doc.xref_get_key(x, "FontDescriptor")
        if t == "xref" and w == 400:
            fd = int(v.split()[0])
            t, v = doc.xref_get_key(fd, "FontWeight")
            if t in ("int", "float") and float(v) != 400:       # 400은 굵기를 모를 때도 적히므로 획 두께로 다시 본다
                return max(100, min(900, int(float(v))))
            t, v = doc.xref_get_key(fd, "StemV")
            if t in ("int", "float"):
                return next((k for top, k in ((60, 300), (95, 400), (117, 500), (135, 600), (165, 700)) if float(v) <= top), 800)
        return w

    def heavy(self, name, weight):
        """대체 글꼴에 쓸 실제 굵기(내장 글꼴은 보통·굵게 두 가지로만 등록하므로 따로 기억한다)."""
        return self._real.get(ps_name(name), weight) if weight in (400, 700) else weight

    def _load(self, doc, xref, name, ext, pages=()):
        old = self._done.get(xref)
        if old:
            return old
        res = (None, set(), 400)
        try:
            w = self.weight(doc, xref, name)
            self._real.setdefault(ps_name(name), w)
            cmap = _cid_map(doc, xref)
            buf = doc.extract_font(xref)[3]
            for u, g in self._trace(doc, pages, xref, name, _outlines(buf)).items():     # 문자표에 빠진 글자는 실제 쓰인 곳에서 보충
                cmap.setdefault(u, g)
            if 0xAD in cmap:
                cmap.setdefault(0x2D, cmap[0xAD])       # 줄표를 '보이지 않는 줄표'로 적어 둔 문서
            if ext == "ttf" and not _descendant(doc, xref):
                cmap = {**_simple_map(doc, xref, buf), **cmap}
            key = buf and hashlib.sha1(buf + repr((ps_name(name), w, sorted(cmap.items()))).encode()).digest()
            if key in self._kept:
                res = self._kept[key]
            elif buf:
                self._n += 1
                data, have = _rebuild(name, ext, buf, cmap, f"{strip_tag(name)} (원본 {self._n})", 700 if w >= 600 else 400,
                                      _cid_widths(doc, xref) or _simple_widths(doc, xref, cmap))
                fid = QFontDatabase.addApplicationFontFromData(QByteArray(data)) if data else -1
                if fid >= 0:
                    self._ids.append(fid)
                    res = self._kept[key] = (QFontDatabase.applicationFontFamilies(fid)[0], have, 700 if w >= 600 else 400)
        except Exception:       # 손상된 글꼴은 비슷한 글꼴로 대신한다
            pass
        self._done[xref] = res
        return res

    @staticmethod
    def _trace(doc, pages, xref, name, widths=None):
        """페이지에 그려진 글자에서 {유니코드: 번호}를 모은다."""
        cmap = {}
        names = _names(doc, xref, name)
        for p in pages:
            twin = any(f[0] != xref and strip_tag(f[3]) == strip_tag(name) for f in doc.get_page_fonts(p))
            for span in doc[p].get_texttrace():
                if span["font"] not in names:
                    continue
                cs = span["chars"]
                if twin and not (widths and _fits(cs, widths, span["size"])):
                    continue                    # 이름이 같은 다른 글꼴의 글이면 엉뚱한 글자로 이어지므로 폭까지 맞는지 본다
                for ch, after in zip(cs, (*cs[1:], None)):
                    if after and after[1] < 0:      # fi 같은 합자는 낱글자가 아니므로 제외
                        continue
                    if ch[1] > 0 and ch[0] not in (0xFFFD, 0):
                        cmap.setdefault(ch[0], ch[1])
        return cmap

    def family(self, doc, page, name):
        """(글꼴 이름 목록, 굵기). 같은 글꼴의 다른 조각도 뒤에 붙여 새로 입력할 수 있는 글자를 늘린다."""
        same = [f for f in page.get_fonts(full=True) if f[1] in EXT and strip_tag(f[3]) == strip_tag(name)]
        if not same and strip_tag(name):        # 'Pretendard Bold'와 'Pretendard-Bold'처럼 문서 안에서 이름이 서로 다르게 적힌 글꼴
            same = [f for f in page.get_fonts(full=True) if f[1] in EXT and strip_tag(name) in map(strip_tag, _names(doc, f[0], f[3]))]
        if not same:
            return None
        if not strip_tag(name) and len(same) > 1:
            return None                         # 이름 없는 글꼴이 여럿이면 어느 것인지 알 수 없다. 엉뚱한 글자로 쓰느니 사용자에게 묻는다
        # 인디자인 문서는 글꼴 이름과 설명에 적힌 꼬리표가 서로 다를 수 있다
        f = next((f for f in same if f[3] == name), None) or next((f for f in same if name in _names(doc, f[0], f[3])), same[0])
        near = [p for p in self._where(doc).get(ps_name(f[3]), {}).get(f[0], (0, 0, ()))[2] if p != page.number]
        near.sort(key=lambda p: abs(p - page.number))
        fam, _, w = self._load(doc, f[0], f[3], f[1], [page.number, *near[:4]])
        return (fam, w) if fam else None

    def has(self, families, ch):
        return any(ord(ch) in v[1] for v in self._done.values() if v[0] in families)

    def warm(self, doc, page):
        """이 쪽에 쓰인 글꼴을 미리 불러온다. 새로 등록한 글꼴이 있으면 화면 글꼴도 다시 읽어 둔다."""
        n = len(self._ids)
        for name in {f[3] for f in page.get_fonts() if f[1] in EXT}:
            if not index.resolve(name):
                self.family(doc, page, name)
        if len(self._ids) > n:
            QFontMetrics(QFont(QGuiApplication.font())).horizontalAdvance("가A")

    def _where(self, doc):
        """글꼴이 쓰인 곳: 이름 -> {xref: (이름, 형식, [페이지])}"""
        if self._same is None:
            self._same = {}
            for p in range(doc.page_count):
                for f in doc.get_page_fonts(p):
                    if f[1] in EXT:
                        self._same.setdefault(ps_name(f[3]), {}).setdefault(f[0], (f[3], f[1], []))[2].append(p)
        return self._same

    def fit(self, doc, name, first, text):
        """text의 글자마다 그릴 글꼴 조각 [(시작, 끝, 글꼴)]. 문서 어디에도 없는 글자가 있으면 None.

        PDF에는 쓰인 글자만 쪽마다 나뉘어 들어 있으므로, 모자라면 다른 쪽의 조각까지 찾아본다. 어느 조각이든 모양은 같다.
        여러 글꼴을 한꺼번에 넘기면 Qt가 엉뚱한 시스템 글꼴을 고를 때가 있어 글자마다 하나만 정한다.
        """
        need = {ord(c) for c in text if not c.isspace()}
        out = {}                                # 글자 -> 글꼴

        def take(fam, chars):
            hit = need & chars
            out.update(dict.fromkeys(hit, fam))
            need.difference_update(hit)
        live = {v[0]: v[1] for v in self._done.values() if v[0]}
        base = first if first in live else None
        if base:
            take(base, live[base])
        if need or not base:
            for x, (n, e, ps) in list(self._where(doc).get(ps_name(name), {}).items())[:80]:
                if base and x not in self._done:        # 글꼴을 풀기 전에 필요한 글자가 있는지 문자표로 먼저 본다
                    if x not in self._list:
                        self._list[x] = set(_to_unicode(doc, x).values())
                    if self._list[x] and not need & self._list[x]:
                        continue
                fam, chars, _ = self._load(doc, x, n, e, ps[:4])
                if fam:
                    base = base or fam
                    take(fam, chars)
                    if not need:
                        break
        if need or not base:
            return None
        runs = []
        for i, c in enumerate(text):
            f = out.get(ord(c), runs[-1][2] if runs else base)
            if runs and runs[-1][2] == f:
                runs[-1][1] = i + 1
            else:
                runs.append([i, i + 1, f])
        return runs or [[0, 0, base]]

    def lacks(self, name, text):
        """text 가운데 문서에 든 이 글꼴에 없는 글자."""
        have = set()
        for x, (n, e, ps) in list(self._where_seen(name).items()):
            have |= self._done[x][1] if x in self._done else set()
        return {c for c in text if not c.isspace() and ord(c) not in have}

    def _where_seen(self, name):
        return (self._same or {}).get(ps_name(name), {})

    def blank(self, family):
        """이 조각에 빈칸이 들어 있는지."""
        return any(32 in v[1] for v in self._done.values() if v[0] == family)

    def reopen(self):
        """문서를 다시 열어 객체 번호가 바뀌었을 때. 글꼴을 뺐다 넣으면 화면 글꼴까지 다시 읽게 되므로 등록은 유지한다."""
        self._done.clear()
        self._list.clear()
        self._same = None

    def close(self):
        for i in self._ids:
            QFontDatabase.removeApplicationFont(i)
        self._ids.clear()
        self._kept.clear()
        self.reopen()
