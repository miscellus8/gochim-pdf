"""QRawFont의 글리프를 필요한 만큼만 PDF에 내장하는 모듈."""
import io
import random
import string
import struct
import sys
from array import array

import pymupdf

from .cff import Cff, Unsupported

_TAGS = ("head", "hhea", "maxp", "hmtx", "loca", "glyf", "cvt ", "fpgm", "prep", "CFF ", "OS/2", "name", "fvar",
         "gvar", "avar", "HVAR", "MVAR", "STAT", "cvar", "post", "cmap")


def _arr(code, data):
    a = array(code)
    a.frombytes(data[:len(data) // a.itemsize * a.itemsize])
    if sys.byteorder == "little":
        a.byteswap()
    return a


def _bytes(a):
    a = array(a.typecode, a)
    if sys.byteorder == "little":
        a.byteswap()
    return a.tobytes()


def build_sfnt(tables, version=b"\0\1\0\0"):
    items = sorted((t.encode() if isinstance(t, str) else t, d) for t, d in tables.items() if d)
    n = len(items)
    sr = 1
    es = 0
    while sr * 2 <= n:
        sr *= 2
        es += 1
    out = [version + struct.pack(">HHHH", n, sr * 16, es, n * 16 - sr * 16)]
    off = 12 + 16 * n
    body = []
    for tag, d in items:
        pad = d + b"\0" * (-len(d) % 4)
        chk = sum(_arr("I", pad)) & 0xFFFFFFFF
        out.append(tag + struct.pack(">LLL", chk, off, len(d)))
        body.append(pad)
        off += len(pad)
    return b"".join(out + body)


def _subset_glyf(t, gids):
    """글리프 번호를 유지한 채 쓰인 글리프만 남긴다."""
    long_fmt = struct.unpack(">h", t["head"][50:52])[0]
    loca = _arr("I" if long_fmt else "H", t["loca"])
    mul = 1 if long_fmt else 2
    glyf = t["glyf"]
    todo, keep = [0, *gids], {}
    while todo:
        g = todo.pop()
        if g in keep or g + 1 >= len(loca):
            continue
        d = glyf[loca[g] * mul:loca[g + 1] * mul]
        keep[g] = d
        if len(d) > 10 and struct.unpack(">h", d[:2])[0] < 0:
            p = 10
            while True:
                fl, sub = struct.unpack(">HH", d[p:p + 4])
                todo.append(sub)
                p += 4 + (4 if fl & 1 else 2) + (2 if fl & 8 else 4 if fl & 0x40 else 8 if fl & 0x80 else 0)
                if not fl & 0x20:
                    break
    top = max(keep) + 1
    nl = array("I", [0]) * (top + 1)
    parts, pos = [], 0
    for g in range(top):
        nl[g] = pos
        d = keep.get(g)
        if d:
            d += b"\0" * (-len(d) % 4)
            parts.append(d)
            pos += len(d)
    nl[top] = pos
    adv, lsb = _advances(t), _bearings(t)
    hm = array("H", [0]) * (2 * top)
    for g in keep:
        hm[2 * g] = adv(g)
        hm[2 * g + 1] = lsb(g)              # 비워 두면 글자마다 왼쪽 여백만큼 왼쪽으로 밀려 그려진다
    head = bytearray(t["head"])
    head[50:52] = b"\0\1"
    hhea = t["hhea"][:34] + struct.pack(">H", top)
    maxp = t["maxp"][:4] + struct.pack(">H", top) + t["maxp"][6:]
    new = {"head": bytes(head), "hhea": hhea, "maxp": maxp, "hmtx": _bytes(hm), "loca": _bytes(nl), "glyf": b"".join(parts)}
    for k in ("cvt ", "fpgm", "prep"):
        if t.get(k):
            new[k] = t[k]
    return build_sfnt(new)


def _advances(t):
    n = struct.unpack(">H", t["hhea"][34:36])[0]
    hm = _arr("H", t["hmtx"][:4 * n])
    return lambda g: hm[2 * min(g, n - 1)] if n else 0


def _bearings(t):
    """글리프 왼쪽 여백(부호 있는 16비트를 그대로)."""
    n = struct.unpack(">H", t["hhea"][34:36])[0]
    raw = t["hmtx"]
    hm = _arr("H", raw[:len(raw) // 2 * 2])

    def get(g):
        i = 2 * g + 1 if g < n else n + g
        return hm[i] if i < len(hm) else 0
    return get


def _ps_name(name):
    if not name:
        return ""
    cnt, so = struct.unpack(">HH", name[2:6])
    for i in range(cnt):
        pid, _, _, nid, ln, o = struct.unpack(">6H", name[6 + 12 * i:18 + 12 * i])
        if nid == 6:
            raw = name[so + o:so + o + ln]
            s = raw.decode("utf-16-be" if pid in (0, 3) else "latin-1", "ignore")
            s = "".join(c for c in s if "!" <= c <= "~" and c not in "()<>[]{}/%#")
            if s:
                return s
    return ""


class PdfFont:
    """문서 하나에 내장되는 글꼴 하나. 글자가 늘어나면 같은 객체를 갱신한다."""

    def __init__(self, doc, raw):
        self.doc = doc
        t = {tag: bytes(raw.fontTable(tag).data()) for tag in _TAGS}
        self.t = {k: v for k, v in t.items() if v}
        if not ("glyf" in self.t and "loca" in self.t or "CFF " in self.t):
            raise KeyError("윤곽선이 없는 글꼴")      # 그림으로만 된 이모지 글꼴은 PDF 글자로 넣을 수 없다
        self.weight = int(raw.weight().value if hasattr(raw.weight(), "value") else raw.weight())
        self.upm = struct.unpack(">H", self.t["head"][18:20])[0] or 1000
        self.variable = "fvar" in self.t
        self.cff = "CFF " in self.t
        self.uni = {}
        self.codes = lambda gid: gid        # 글리프 번호 → PDF에 적는 코드
        self.lean = None
        if self.cff and not self.variable:
            try:
                self.lean = Cff(self.t["CFF "])
                self.codes = self.lean.code
            except (Unsupported, KeyError, IndexError, struct.error):
                self._names()
        self._gid = {}
        self.adv = {}
        self._adv = _advances(self.t)
        tag = "".join(random.choices(string.ascii_uppercase, k=6))
        self.name = f"{tag}+{_ps_name(self.t.get('name', b'')) or raw.familyName().replace(' ', '') or 'Font'}"
        self.res = f"PE{tag}"
        self.xref, self.x_desc, self.x_fd, self.x_file, self.x_tu = (doc.get_new_xref() for _ in range(5))
        for x in (self.x_file, self.x_tu):
            doc.update_object(x, "<<>>")
        self.dirty = False
        if self.variable:
            self._mk = self._ft_font()

    def _ft_font(self):
        from fontTools.ttLib import TTFont
        return TTFont(io.BytesIO(build_sfnt(self.t, b"OTTO" if self.cff else b"\0\1\0\0")), lazy=True)

    def glyph(self, raw, ch):
        g = self._gid.get(ch)
        if g is None:
            r = raw.glyphIndexesForString(ch)
            g = self._gid[ch] = r[0] if r else 0
        return g or -1

    def add(self, gid, text):
        if gid not in self.uni or (not self.uni[gid] and text):
            self.uni[gid] = text
            self.dirty = True
            self.adv.setdefault(gid, self._adv(gid) * 1000 / self.upm)

    def _ft_subset(self):
        from fontTools import subset
        f = self._ft_font()
        order = f.getGlyphOrder()
        o = subset.Options(retain_gids=True, notdef_outline=True, layout_features=[], name_IDs=[], hinting=not self.variable,
                           glyph_names=False, drop_tables=["DSIG"] if self.variable else ["name", "post", "STAT", "DSIG", "OS/2"], legacy_cmap=False)
        s = subset.Subsetter(o)
        s.populate(glyphs=[order[g] for g in self.uni if g < len(order)])
        s.subset(f)
        if self.variable:
            from fontTools.varLib import instancer
            buf = io.BytesIO()
            f.save(buf)
            f = type(f)(io.BytesIO(buf.getvalue()))
            loc = {a.axisTag: (max(a.minValue, min(a.maxValue, self.weight)) if a.axisTag == "wght" else a.defaultValue)
                   for a in f["fvar"].axes}
            f = instancer.instantiateVariableFont(f, loc)
        new = f.getGlyphOrder()
        hm = f["hmtx"].metrics
        for g in self.uni:
            if g < len(new):
                self.adv[g] = hm[new[g]][0] * 1000 / self.upm
        return f, new

    def advance(self, gid):
        if self.variable:
            self.flush()
        return self.adv[gid]

    def _names(self):
        """CID 방식 CFF는 글리프 번호와 코드가 다르므로 표를 만든다."""
        top = self._ft_font()["CFF "].cff[0]
        if hasattr(top, "ROS"):
            code = {g: int(n[3:]) for g, n in enumerate(top.charset) if n.startswith("cid")}
            self.codes = lambda gid: code.get(gid, gid)

    def prepare(self):
        """글자 폭을 쓰기 전에 알아야 하는 가변 글꼴은 먼저 만들어 둔다."""
        if self.variable:
            self.flush()

    def flush(self):
        if not self.dirty:
            return
        self.dirty = False
        doc = self.doc
        lean = None
        if self.cff and not self.variable:
            if len(self.t["CFF "]) < 400_000:       # 이미 필요한 글자만 든 글꼴은 그대로 넣는다
                lean = self.t["CFF "]
            elif self.lean:
                try:
                    lean = self.lean.subset(self.uni, self.name)
                except (Unsupported, IndexError, struct.error):
                    pass
        pymupdf.TOOLS.store_shrink(100)     # 이미 화면에 쓰인 글꼴이면 새 글자가 보이도록 캐시를 비운다
        if lean:
            data, key, sub = lean, "FontFile3", "CIDFontType0"
            doc.update_object(self.x_file, "<</Subtype/CIDFontType0C>>")
        elif self.cff or self.variable:
            f, _ = self._ft_subset()
            if "CFF " in f:
                f.recalcBBoxes = False
                data = f["CFF "].compile(f)
                key, sub = "FontFile3", "CIDFontType0"
                doc.update_object(self.x_file, "<</Subtype/CIDFontType0C>>")
            else:
                buf = io.BytesIO()
                f.save(buf)
                data, key, sub = buf.getvalue(), "FontFile2", "CIDFontType2"
        else:
            data, key, sub = _subset_glyf(self.t, self.uni), "FontFile2", "CIDFontType2"
        doc.update_stream(self.x_file, data, new=1)
        if key == "FontFile2":
            doc.xref_set_key(self.x_file, "Length1", str(len(data)))
        h = self.t["head"]
        box = [round(v * 1000 / self.upm) for v in struct.unpack(">4h", h[36:44])]
        asc, desc = (round(v * 1000 / self.upm) for v in struct.unpack(">hh", self.t["hhea"][4:8]))
        nm = self.name
        doc.update_object(self.x_fd, f"<</Type/FontDescriptor/FontName/{nm}/Flags 4/FontBBox[{' '.join(map(str, box))}]"
                          f"/ItalicAngle 0/Ascent {asc}/Descent {desc}/CapHeight {round(asc * .8)}/StemV {50 + self.weight // 10}"
                          f"/{key} {self.x_file} 0 R>>")
        w = " ".join(f"{self.codes(g)}[{self.adv[g]:.4g}]" for g in sorted(self.uni))
        c2g = "/CIDToGIDMap/Identity" if sub == "CIDFontType2" else ""
        doc.update_object(self.x_desc, f"<</Type/Font/Subtype/{sub}/BaseFont/{nm}/CIDSystemInfo<</Registry(Adobe)"
                          f"/Ordering(Identity)/Supplement 0>>/FontDescriptor {self.x_fd} 0 R/DW 1000/W[{w}]{c2g}>>")
        doc.update_object(self.xref, f"<</Type/Font/Subtype/Type0/BaseFont/{nm}/Encoding/Identity-H"
                          f"/DescendantFonts[{self.x_desc} 0 R]/ToUnicode {self.x_tu} 0 R>>")
        rows = [f"<{self.codes(g):04X}><{u.encode('utf-16-be').hex().upper()}>" for g, u in sorted(self.uni.items()) if u]
        parts = [f"{len(c)} beginbfchar\n" + "\n".join(c) + "\nendbfchar" for c in
                 (rows[i:i + 100] for i in range(0, len(rows), 100))]
        doc.update_stream(self.x_tu, ("/CIDInit/ProcSet findresource begin 12 dict begin begincmap/CIDSystemInfo<</Registry"
                          "(Adobe)/Ordering(UCS)/Supplement 0>>def/CMapName/Adobe-Identity-UCS def/CMapType 2 def\n"
                          "1 begincodespacerange<0000><FFFF>endcodespacerange\n" + "\n".join(parts) +
                          "\nendcmap CMapName currentdict/CMap defineresource pop end end").encode(), new=1)


class FontPool:
    """열린 문서에 넣은 글꼴 모음(문서를 다시 열면 비운다)."""

    def __init__(self, doc):
        self.doc = doc
        self._fonts = {}

    def get(self, raw):
        w = raw.weight()
        key = (raw.familyName(), raw.styleName(), int(w.value if hasattr(w, "value") else w), str(raw.style()))
        f = self._fonts.get(key)
        if f is None:
            f = self._fonts[key] = PdfFont(self.doc, raw)
        return f

    def flush(self):
        for f in self._fonts.values():
            f.flush()
