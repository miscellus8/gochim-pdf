"""깃허브 릴리즈에서 새 버전을 찾아 내려받고, 프로그램 폴더를 새것으로 바꾼다.

바꾸는 순서: 새 버전을 프로그램 폴더 옆 '.update'에 푼다 → 새 버전의 exe를 --swap으로 실행하고 지금 프로그램을 끝낸다
→ 새 exe가 예전 파일을 옆으로 치우고 새 파일을 복사한다(실패하면 예전 파일을 되돌린다) → 프로그램을 다시 연다.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

from .paths import APP_NAME, REPO, REPO_ID, VERSION

EXE = f"{APP_NAME}.exe"
API = "https://api.github.com"


class UpdateError(Exception):
    pass


def numbers(tag):
    """'1.2.0', 'v1.2' → (1, 2, 0). 베타처럼 글자가 붙은 버전이면 None."""
    m = re.fullmatch(r"[vV]?(\d+(?:\.\d+){0,3})", (tag or "").strip())
    if not m:
        return None
    n = [int(x) for x in m.group(1).split(".")]
    return tuple(n + [0] * (4 - len(n)))


def _get(url, timeout=8):
    from urllib.request import Request, urlopen
    return urlopen(Request(url, headers={"User-Agent": "GochimPDF", "Accept": "application/vnd.github+json"}), timeout=timeout)


def _base():
    """시험할 때만 이 PC 안의 가짜 서버를 쓴다."""
    u = os.environ.get("GOCHIM_TEST_API", "")
    return u if u.startswith("http://127.0.0.1:") else API


def latest():
    """지금보다 새로운 정식 릴리즈 {version, notes, url, size, sha, page}. 없으면 None. 연결이 안 되면 OSError."""
    from urllib.error import HTTPError
    try:
        with _get(f"{_base()}/repositories/{REPO_ID}/releases?per_page=30") as r:
            found = json.load(r)
    except HTTPError as e:
        if e.code == 404:
            return None
        raise
    best = None
    for x in found:
        n = numbers(x.get("tag_name"))
        if not n or x.get("prerelease") or x.get("draft") or n <= numbers(VERSION):
            continue
        a = next((a for a in x.get("assets", ()) if a["name"].lower().endswith(".zip")), None)
        if a and (best is None or n > best[0]):
            best = n, x, a
    if not best:
        return None
    _, x, a = best
    sha = (a.get("digest") or "").removeprefix("sha256:")
    return {"version": x["tag_name"].strip().lstrip("vV"), "notes": (x.get("body") or "").strip(), "url": a["browser_download_url"], "size": a.get("size") or 0,
            "sha": sha, "page": x.get("html_url") or f"https://github.com/{REPO}/releases"}


def home():
    """프로그램이 든 폴더. 빌드한 exe가 아니면 None."""
    return Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else None


def stage_dir(root):
    return root.parent / f"{root.name}.update"


def writable(root):
    try:
        t = root.parent / f".gochim{os.getpid()}"
        t.mkdir()
        t.rmdir()
        (root / f".gochim{os.getpid()}").mkdir()
        (root / f".gochim{os.getpid()}").rmdir()
        return True
    except OSError:
        return False


def fetch(info, root, progress=None, stop=lambda: False):
    """내려받아 확인하고 푼 뒤, 새 프로그램 폴더를 돌려준다. 중간에 멈추면 None."""
    stage = stage_dir(root)
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir()
    pack = stage / "new.zip"
    try:
        h, got = hashlib.sha256(), 0
        with _get(info["url"], 30) as r, open(pack, "wb") as f:
            total = info["size"] or int(r.headers.get("Content-Length") or 0)
            while True:
                if stop():
                    shutil.rmtree(stage, ignore_errors=True)
                    return None
                b = r.read(262144)
                if not b:
                    break
                f.write(b)
                h.update(b)
                got += len(b)
                if progress:
                    progress(got, total)
        if info["size"] and got != info["size"] or info["sha"] and h.hexdigest() != info["sha"].lower():
            raise UpdateError("내려받은 파일이 온전하지 않습니다. 잠시 뒤 다시 시도해 주세요.")
        if progress:
            progress(0, 0)
        try:
            with zipfile.ZipFile(pack) as z:
                z.extractall(stage / "app")         # 폴더 밖을 가리키는 이름은 zipfile이 걸러 준다
        except zipfile.BadZipFile:
            raise UpdateError("릴리즈의 압축 파일을 열 수 없습니다.") from None
        pack.unlink()
        new = next((p.parent for p in sorted((stage / "app").rglob(EXE), key=lambda p: len(p.parts))), None)
        if not new or not (new / "_internal").is_dir():
            raise UpdateError(f"릴리즈 파일 안에 {EXE}가 없습니다.")
        return new
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise


def launch_swap(new, root, files=()):
    """새 버전에게 폴더 교체를 맡긴다. 이 함수를 부른 뒤 프로그램을 끝내야 한다."""
    subprocess.Popen([str(new / EXE), "--swap", str(root), str(os.getpid()), *map(str, files)], cwd=str(new), close_fds=True)


def _wait(pid, sec=60):
    import ctypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = ctypes.c_void_p
    h = k.OpenProcess(0x100000, False, pid)
    if h:
        k.WaitForSingleObject(ctypes.c_void_p(h), sec * 1000)
        k.CloseHandle(ctypes.c_void_p(h))


def _retry(fn, sec=20):
    """백신이나 탐색기가 잠깐 잡고 있는 파일을 기다린다."""
    end = time.time() + sec
    while True:
        try:
            return fn()
        except OSError:
            if time.time() > end:
                raise
            time.sleep(.3)


def swap(root, pid, files=()):
    """(새 버전의 exe에서) 예전 프로그램이 끝나기를 기다렸다가 파일을 바꾸고 다시 연다. 성공하면 True."""
    root, new = Path(root), home()
    _wait(pid)
    names = [p.name for p in new.iterdir()]
    old = stage_dir(root) / "old"
    old.mkdir(exist_ok=True)
    moved, ok = [], False
    try:
        for n in names:
            if (root / n).exists():
                _retry(lambda n=n: os.rename(root / n, old / n))
                moved.append(n)
        for n in names:
            s, t = new / n, root / n
            shutil.copytree(s, t) if s.is_dir() else shutil.copy2(s, t)
        ok = True
    except OSError:
        for n in names:                             # 되돌리기
            if n in moved:
                t = root / n
                shutil.rmtree(t, ignore_errors=True) if t.is_dir() else t.unlink(missing_ok=True)
                _retry(lambda n=n: os.rename(old / n, root / n))
    subprocess.Popen([str(root / EXE), "--updated" if ok else "--update-failed", *files], cwd=str(root), close_fds=True)
    return ok


def tidy():
    """교체가 끝난 뒤 남은 폴더를 지운다. 새 exe가 아직 끝나는 중이면 잠시 기다린다."""
    root = home()
    if root:
        d = stage_dir(root)
        for _ in range(40):
            if not d.exists():
                return
            shutil.rmtree(d, ignore_errors=True)
            time.sleep(.5)
