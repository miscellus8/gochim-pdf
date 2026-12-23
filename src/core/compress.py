"""용량 줄이기."""
import os

import pymupdf

PRESETS = {"low": {"dpi": 200, "quality": 85}, "normal": {"dpi": 150, "quality": 72}, "high": {"dpi": 96, "quality": 50}}


def compress(src, target, password="", dpi=150, quality=72, images=True, metadata=True, fonts=True, dedupe=True, progress=None):
    step = progress or (lambda *_: None)
    d = pymupdf.open(src)
    if d.metadata.get("encryption"):
        d.authenticate(password)
    before = os.path.getsize(src)
    step(1, 5)
    if images:
        d.rewrite_images(dpi_threshold=int(dpi * 1.15), dpi_target=dpi, quality=quality, bitonal=False)
    step(2, 5)
    if metadata:
        d.del_xml_metadata()
        d.set_metadata({k: v for k, v in d.metadata.items() if k in ("title", "author") and v})
        for p in d:
            for k in ("Thumb", "PieceInfo", "PEBoxes"):
                if d.xref_get_key(p.xref, k)[0] != "null":
                    d.xref_set_key(p.xref, k, "null")
    step(3, 5)
    if fonts:
        try:
            d.subset_fonts()
        except Exception:       # 줄일 수 없는 글꼴이 있으면 원래 글꼴을 유지
            pass
    step(4, 5)
    d.save(target, garbage=4 if dedupe else 2, deflate=True, deflate_images=True, deflate_fonts=True, use_objstms=1,
           encryption=pymupdf.PDF_ENCRYPT_KEEP)
    d.close()
    after = os.path.getsize(target)
    kept = after >= before
    if kept:                    # 이미 최적화된 문서는 원본이 더 작을 수 있다
        import shutil
        shutil.copyfile(src, target)
        after = before
    step(5, 5)
    return {"before": before, "after": after, "kept": kept}
