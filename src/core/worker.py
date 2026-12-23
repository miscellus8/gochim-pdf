"""오래 걸리는 작업을 별도 프로세스에서 처리한다. 끝나면 프로세스가 사라져 메모리가 바로 반환된다."""
import json
import os
import sys
import traceback

import pymupdf


def _open(job, key="file", env="PE_PW"):
    d = pymupdf.open(job[key])
    if d.is_encrypted or d.metadata.get("encryption"):
        d.authenticate(os.environ.get(env, ""))
    return d


def _convert(job, prog):
    from . import convert
    d = _open(job)
    pages, fmt = job["pages"], job["format"]
    if fmt in ("jpg", "png", "webp"):
        return convert.to_images(d, pages, job["target"], job["stem"], fmt, job["dpi"], job["quality"], prog)
    return getattr(convert, f"to_{fmt}")(d, pages, job["target"], prog)


def _compress(job, prog):
    from .compress import compress
    return compress(job["file"], job["target"], os.environ.get("PE_PW", ""), progress=prog, **job["options"])


def _ocr(job, prog):
    from .ocr import Ocr, recognize_page
    d, e, out = _open(job), Ocr(job["mode"]), {}
    for n, p in enumerate(job["pages"]):
        out[str(p)] = recognize_page(e, d[p])
        prog(n + 1, len(job["pages"]))
    return out


def _compare(job, prog):
    from .compare import compare
    return compare(job["file"], job["other"], os.environ.get("PE_PW", ""), os.environ.get("PE_PW2", ""), prog)


def _merge(job, prog):
    from .pages import merge
    merge([tuple(f) for f in json.loads(os.environ.get("PE_FILES") or "null") or job["files"]], job["target"], prog)
    return [job["target"]]


def _split(job, prog):
    from .pages import split
    return split(_open(job), job["groups"], job["target"], job["stem"], job.get("names"), prog)


_JOBS = {"convert": _convert, "compress": _compress, "ocr": _ocr, "compare": _compare, "merge": _merge, "split": _split}


def main(path):
    if sys.platform == "win32":             # 다른 작업을 방해하지 않도록 우선순위를 낮춘다
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
    with open(path, encoding="utf-8") as f:
        job = json.load(f)
    with open(path + ".out", "a", encoding="utf-8", newline="\n") as out:
        def say(**kw):
            out.write(json.dumps(kw, ensure_ascii=False) + "\n")
            out.flush()
        try:
            res = _JOBS[job["job"]](job, lambda i, n: say(p=[i, n]))
            say(done=res)
        except MemoryError:
            say(error="메모리가 부족합니다. 페이지 수나 해상도를 줄여 다시 시도해 주세요.")
        except PermissionError as e:
            say(error=f"파일에 쓸 수 없습니다. 다른 프로그램에서 열려 있는지 확인해 주세요.\n{e.filename or ''}")
        except Exception as e:
            say(error=str(e) or type(e).__name__, trace=traceback.format_exc())
