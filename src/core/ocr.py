"""PP-OCR 모델로 글자를 인식한다. 필요한 부분만 numpy로 직접 구현해 가볍게 쓴다."""
import os

import numpy as np
import pymupdf

from .paths import ASSETS

_MODELS = ASSETS / "models"
THREADS = max(1, min(4, (os.cpu_count() or 4) // 2))


def _session(name):
    import onnxruntime as ort
    o = ort.SessionOptions()
    o.intra_op_num_threads = THREADS
    o.inter_op_num_threads = 1
    o.enable_cpu_mem_arena = False
    o.log_severity_level = 3
    return ort.InferenceSession(str(_MODELS / name), o, providers=["CPUExecutionProvider"])


def label_boxes(mask):
    """이어진 영역마다 (x0, y0, x1, y1). 가로 구간을 합치는 방식이라 빠르다."""
    h, _ = mask.shape
    pad = np.zeros((h, 1), bool)
    d = np.diff(np.hstack([pad, mask, pad]).astype(np.int8), axis=1)
    ys, xs = np.nonzero(d == 1)
    xe = np.nonzero(d == -1)[1]
    parent = list(range(len(ys)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    start = np.searchsorted(ys, np.arange(h + 1))
    xs_l, xe_l = xs.tolist(), xe.tolist()
    for y in range(1, h):
        a, a1, b, b1 = start[y - 1], start[y], start[y], start[y + 1]
        while a < a1 and b < b1:
            if xs_l[a] < xe_l[b] and xs_l[b] < xe_l[a]:
                ra, rb = root(a), root(b)
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
            if xe_l[a] < xe_l[b]:
                a += 1
            else:
                b += 1
    boxes = {}
    for i, y in enumerate(ys.tolist()):
        r = root(i)
        b = boxes.get(r)
        if b is None:
            boxes[r] = [xs_l[i], y, xe_l[i], y + 1]
        else:
            b[0], b[2], b[3] = min(b[0], xs_l[i]), max(b[2], xe_l[i]), y + 1
    return list(boxes.values())


class Recognizer:
    def __init__(self, name):
        self.s = _session(name)
        self.input = self.s.get_inputs()[0].name
        self.chars = [""] + self.s.get_modelmeta().custom_metadata_map["character"].splitlines() + [" "]

    def run(self, crops):
        """[(글자, 신뢰도, 글자별 상대 위치)]"""
        from PIL import Image
        order = sorted(range(len(crops)), key=lambda i: crops[i].width / crops[i].height)
        out = [None] * len(crops)
        for k in range(0, len(order), 6):
            part = order[k:k + 6]
            ws = [max(16, min(3200, int(np.ceil(48 * crops[i].width / crops[i].height)))) for i in part]
            top = max(max(ws), 320)
            top += -top % 8
            x = np.zeros((len(part), 3, 48, top), np.float32)
            for n, (i, w) in enumerate(zip(part, ws)):
                a = np.asarray(crops[i].resize((w, 48), Image.BILINEAR), np.float32)[:, :, ::-1]
                x[n, :, :, :w] = (a.transpose(2, 0, 1) / 255 - .5) / .5
            p = self.s.run(None, {self.input: x})[0]
            for n, (i, w) in enumerate(zip(part, ws)):
                ids, conf = p[n].argmax(1), p[n].max(1)
                keep = (ids != 0) & np.concatenate([[True], ids[1:] != ids[:-1]])
                t = np.nonzero(keep)[0]
                txt = [self.chars[j] if j < len(self.chars) else "" for j in ids[t]]
                out[i] = ("".join(txt), float(conf[t].mean()) if len(t) else 0.0, (t / p.shape[1] * top / w).tolist(), txt)
        return out


def _spaces(txt, pos, ratio):
    """모델이 놓친 띄어쓰기를 글자 사이 간격으로 보충한다."""
    if len(txt) < 4:
        return "".join(txt)
    w = [1.0 if ord(c[:1] or " ") > 0x2E80 else .55 for c in txt]
    gaps = [(pos[i + 1] - pos[i]) * ratio / ((w[i] + w[i + 1]) / 2) for i in range(len(txt) - 1)]
    solid = [g for g, a, b in zip(gaps, txt, txt[1:]) if a != " " and b != " "]
    if not solid:
        return "".join(txt)
    med = float(np.median(solid))
    out = [txt[0]]
    for g, a, b in zip(gaps, txt, txt[1:]):
        han = ord(a[:1] or " ") > 0x2E80 or ord(b[:1] or " ") > 0x2E80
        if a != " " and b != " " and g > med * 1.55 and (han or a in ",.:;)") and b not in ",.):;%":
            out.append(" ")
        out.append(b)
    return "".join(out)


class Ocr:
    """mode: 'ko'(한국어·영어) / 'multi'(한·영·중·일·라틴 문자를 줄마다 판별)"""

    def __init__(self, mode="ko"):
        self.det = _session("PP-OCRv6_det_small.onnx")
        self.det_in = self.det.get_inputs()[0].name
        self.ko = Recognizer("korean_PP-OCRv5_rec_mobile.onnx")
        self.multi = Recognizer("PP-OCRv6_rec_small.onnx") if mode == "multi" else None

    def detect(self, im):
        from PIL import Image
        w, h = im.size
        s = min(1.0, 1600 / max(w, h))
        if min(w, h) * s < 736:
            s = min(736 / min(w, h), 2000 / max(w, h))
        dw, dh = max(32, round(w * s / 32) * 32), max(32, round(h * s / 32) * 32)
        a = np.asarray(im.resize((dw, dh), Image.BILINEAR), np.float32)[:, :, ::-1]
        x = ((a / 255 - .5) / .5).transpose(2, 0, 1)[None]
        prob = self.det.run(None, {self.det_in: x})[0][0, 0]
        m = prob > .3
        m[1:] |= m[:-1].copy()
        m[:, 1:] |= m[:, :-1].copy()
        out = []
        for x0, y0, x1, y1 in label_boxes(m):
            bw, bh = x1 - x0, y1 - y0
            if bw < 4 or bh < 4:
                continue
            area = prob[y0:y1, x0:x1]
            hot = area > .3
            if area[hot].mean() < .5:
                continue
            d = bw * bh * 1.6 / (2 * (bw + bh))
            out.append((max(0, (x0 - d) * w / dw), max(0, (y0 - d) * h / dh), min(w, (x1 + d) * w / dw), min(h, (y1 + d) * h / dh)))
        return sorted(out, key=lambda b: (round(b[1] / 8), b[0]))

    def read(self, im):
        """PIL 이미지 → [{t, conf, box}]"""
        im = im.convert("RGB")
        boxes = self.detect(im)
        crops, info = [], []
        for b in boxes:
            c = im.crop(tuple(int(round(v)) for v in b))
            if c.height > c.width * 1.8 and c.height > 40:
                c = c.rotate(90, expand=True)
            if c.width < 3 or c.height < 3:
                continue
            crops.append(c)
            info.append(b)
        res = self.ko.run(crops) if crops else []
        if self.multi and crops:
            for i, (a, b) in enumerate(zip(list(res), self.multi.run(crops))):
                hangul = sum("\uac00" <= ch <= "\ud7a3" for ch in a[0])
                if hangul >= max(1, .2 * len(a[0])) and a[1] > .8:
                    continue
                if b[1] > a[1] or (b[1] > .75 and any("\u3040" <= ch <= "\u9fff" or "\u00c0" <= ch <= "\u024f" for ch in b[0])):
                    res[i] = b
        out = []
        for b, c, r in zip(info, crops, res):
            t = _spaces(r[3], r[2], c.width / c.height).strip()
            w, h = b[2] - b[0], b[3] - b[1]
            if h > im.height * .09 and w < h * 2.2:     # 사진·도형을 글자로 잘못 본 영역
                continue
            if t and r[1] > .5:
                out.append({"t": t, "conf": round(r[1], 3), "box": [round(v, 1) for v in b]})
        return out


def page_image(page, long_side=3000):
    from PIL import Image
    z = min(300 / 72, long_side / max(page.rect.width, page.rect.height))
    px = page.get_pixmap(matrix=pymupdf.Matrix(z, z), annots=False)
    return Image.frombytes("RGB", (px.width, px.height), px.samples), z


def _colors(im, box):
    """줄 영역의 바탕색과 글자색."""
    a = np.asarray(im.crop(tuple(int(v) for v in box))).reshape(-1, 3).astype(np.int32)
    lum = a.sum(1)
    hi, lo = np.percentile(lum, 75), np.percentile(lum, 4)
    med = np.median(lum)
    if med > (hi + lo) / 2 or hi - lo < 60:
        bg, fg = a[lum >= np.percentile(lum, 50)], a[lum <= lo]
    else:
        bg, fg = a[lum <= np.percentile(lum, 50)], a[lum >= np.percentile(lum, 97)]
    c = lambda v: [int(x) for x in np.median(v, 0)]
    return c(bg), c(fg)


def recognize_page(engine, page):
    """좌표는 화면에 보이는 방향의 pt."""
    im, z = page_image(page)
    lines = engine.read(im)
    for ln in lines:
        ln["bg"], ln["fg"] = _colors(im, ln["box"])
        ln["box"] = [round(v / z, 2) for v in ln["box"]]
    return lines


# ── 보이지 않는 글자 층(검색·복사용) ──

def _glyphless_font(doc):
    """모든 문자를 폭 0.5의 빈 글리프로 그리는 아주 작은 글꼴."""
    import io

    from fontTools.fontBuilder import FontBuilder
    from fontTools.ttLib.tables._g_l_y_f import Glyph
    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder([".notdef"])
    fb.setupCharacterMap({})
    fb.setupGlyf({".notdef": Glyph()})
    fb.setupHorizontalMetrics({".notdef": (500, 0)})
    fb.setupHorizontalHeader(ascent=880, descent=-120)
    fb.setupNameTable({"familyName": "OcrLayer", "styleName": "Regular", "psName": "OcrLayer"})
    fb.setupOS2()
    fb.setupPost()
    b = io.BytesIO()
    fb.save(b)
    x = [doc.get_new_xref() for _ in range(6)]
    font, desc, fd, file, tu, gid = x
    for i in (file, tu, gid):
        doc.update_object(i, "<<>>")
    doc.update_stream(file, b.getvalue(), new=1)
    doc.update_stream(gid, b"\0" * 131072, new=1)
    doc.update_stream(tu, b"/CIDInit/ProcSet findresource begin 12 dict begin begincmap/CIDSystemInfo<</Registry(Adobe)/Ordering(UCS)"
                      b"/Supplement 0>>def/CMapName/Adobe-Identity-UCS def/CMapType 2 def 1 begincodespacerange<0000><FFFF>"
                      b"endcodespacerange 1 beginbfrange<0000><FFFF><0000>endbfrange endcmap CMapName currentdict/CMap "
                      b"defineresource pop end end", new=1)
    doc.update_object(fd, f"<</Type/FontDescriptor/FontName/OcrLayer/Flags 5/FontBBox[0 0 500 880]/ItalicAngle 0/Ascent 880"
                      f"/Descent -120/CapHeight 880/StemV 80/FontFile2 {file} 0 R>>")
    doc.update_object(desc, f"<</Type/Font/Subtype/CIDFontType2/BaseFont/OcrLayer/CIDToGIDMap {gid} 0 R/DW 500/FontDescriptor "
                      f"{fd} 0 R/CIDSystemInfo<</Registry(Adobe)/Ordering(Identity)/Supplement 0>>>>")
    doc.update_object(font, f"<</Type/Font/Subtype/Type0/BaseFont/OcrLayer/Encoding/Identity-H/DescendantFonts[{desc} 0 R]"
                      f"/ToUnicode {tu} 0 R>>")
    return font


def write_layer(doc, results):
    """results: {페이지: [줄]} — 스캔 이미지는 그대로 두고 검색 가능한 글자 층을 올린다."""
    from .textmodel import _fmt, _res_set, append_content, unrotated
    font = _glyphless_font(doc)
    for pno, lines in results.items():
        page = doc[pno]
        der = page.derotation_matrix
        with unrotated(page):
            t = ~page.transformation_matrix
            ops = ["/PEOcr BMC q BT 3 Tr"]
            for ln in lines:
                x0, y0, x1, y1 = ln["box"]
                txt = "".join(c for c in ln["t"] if ord(c) < 0x10000)
                if not txt:
                    continue
                fs = (y1 - y0) * .8
                hz = (x1 - x0) / (len(txt) * .5 * fs) * 100
                m = pymupdf.Matrix(1, 0, 0, -1, x0, y1 - (y1 - y0) * .22) * der * t
                ops.append(f"/PEocr {_fmt(fs)} Tf {_fmt(hz)} Tz {_fmt(*m)} Tm <{txt.encode('utf-16-be').hex()}> Tj")
            ops.append("ET Q EMC")
            _res_set(doc, page, "Font", "PEocr", f"{font} 0 R")
            append_content(doc, page, "\n".join(ops))


def has_text(page):
    return len(page.get_text("text").strip()) > 20
