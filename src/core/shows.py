"""본문 일부를 지우기 전에 내용 스트림의 글 출력 명령을 다듬는다."""
import re
from contextlib import contextmanager

import pymupdf

_STR = rb"\((?:\\.|[^\\()]++|\((?:\\.|[^\\()]++|\((?:\\.|[^\\()]++)*+\))*+\))*+\)|<[0-9A-Fa-f\s]*+>"
_ITEM = re.compile(rb"(" + _STR + rb")|([-+.\d]++)", re.S)
_TJ = re.compile(rb"%[^\r\n]*+|\bBI\b.*?\bID\b.*?\sEI\b|\[((?:\s*+(?:" + _STR + rb"|[-+.\d]++))*+)\s*+\]\s*+TJ\b|" + _STR, re.S)


def split_shows(data):
    """[(가나) -100 (다라)] TJ를 (가나) Tj [-100] TJ (다라) Tj로 풀어 쓴다. 뜻은 같다.

    MuPDF 1.28은 TJ 안의 글을 중간부터 지울 때 지운 첫 글자의 폭을 빠뜨려, 뒤에 남은 글이 한 글자만큼 당겨진다.
    """
    def one(m):
        if m.group(1) is None:
            return m.group()
        out = []
        for t, n in _ITEM.findall(m.group(1)):
            out.append(t + b"Tj" if t else b"[" + n + b"]TJ")
        return b" ".join(out)
    return _TJ.sub(one, data)


def loosen(doc, page):
    """이 쪽과 이 쪽이 쓰는 양식 개체에 split_shows를 적용한다."""
    for x in {*page.get_contents(), *(f[0] for f in page.get_xobjects())}:
        old = doc.xref_stream(x)
        if old and b"TJ" in old:
            new = split_shows(old)
            if new != old:
                doc.update_stream(x, new)


@contextmanager
def aside(doc, page):
    """다른 프로그램이 남긴 '제거 예정' 표시가 우리 작업에 휩쓸려 적용되지 않게 잠시 다른 종류로 바꿔 둔다."""
    keep = [a.xref for a in page.annots(types=[pymupdf.PDF_ANNOT_REDACT])]
    for x in keep:
        doc.xref_set_key(x, "Subtype", "/Square")
    try:
        yield
    finally:
        for x in keep:
            doc.xref_set_key(x, "Subtype", "/Redact")
