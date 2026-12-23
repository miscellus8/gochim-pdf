"""열린 문서 하나: 원본 보존, 편집 이력, 자동 저장, 저장, 권한을 관리한다."""
import json
import os
import shutil
import threading
import time
import uuid
from pathlib import Path

import pymupdf

from . import fonts, textmodel
from .pdffont import FontPool
from .paths import TEMP

MAX_STATES = 60
MAX_BYTES = 1_500_000_000               # 이력에 쓸 디스크 용량. 빈 공간이 넉넉하면 그 1/10까지(최대 6GB) 쓴다

PERMS = {
    "print": pymupdf.PDF_PERM_PRINT | pymupdf.PDF_PERM_PRINT_HQ,
    "copy": pymupdf.PDF_PERM_COPY,
    "modify": pymupdf.PDF_PERM_MODIFY,
    "annotate": pymupdf.PDF_PERM_ANNOTATE,
    "form": pymupdf.PDF_PERM_FORM,
    "assemble": pymupdf.PDF_PERM_ASSEMBLE,
}
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff")


class PasswordNeeded(Exception):
    pass


_mine = set()                           # 이 프로그램이 쓰고 있는 작업 폴더


def _alive(d):
    """이 작업 폴더를 쓰는 프로그램이 아직 켜져 있는지. 켜져 있으면 lock 파일을 잡고 있다."""
    if d in _mine:
        return True
    f = d / "lock"
    try:
        if os.name != "nt":
            pid = int(f.read_text() or 0)
            if pid and pid != os.getpid():
                os.kill(pid, 0)
                return True
            return False
        os.remove(f)
        return False
    except PermissionError:
        return True
    except (OSError, ValueError):
        return False


def unfinished():
    """갑자기 꺼져서 저장하지 못한 문서 [{dir, name, path, time, locked}]. 되살릴 것이 없는 작업 폴더는 지운다."""
    out = []
    for d in TEMP.iterdir() if TEMP.is_dir() else ():
        if not d.is_dir():
            _rm(d)
            continue
        if _alive(d):
            continue
        try:
            j = json.loads((d / "journal.json").read_text("utf-8"))
            if j["saved"] == j["index"] and not (d / "draft.json").exists():
                raise ValueError
            out.append({"dir": d, "name": j["name"], "path": j["path"], "time": max((d / n).stat().st_mtime for n in ("journal.json", "draft.json") if (d / n).exists()),
                        "locked": j["locked"]})
        except (OSError, ValueError, KeyError):
            discard(d)
    return sorted(out, key=lambda x: x["time"])


def discard(d):
    shutil.rmtree(d, ignore_errors=True)


class State:
    __slots__ = ("file", "label", "time", "size", "password", "page")

    def __init__(self, file, label, password="", page=None):
        self.file, self.label, self.time, self.password = file, label, time.time(), password
        self.page = page                # 직전 상태와 달라진 쪽(여러 쪽이거나 모르면 None)
        self.size = os.path.getsize(file)


class Session:
    def __init__(self, path=None, password=None, data=None, name=None):
        self.path = str(Path(path).resolve()) if path else None
        self.name = name or (Path(path).name if path else "제목 없음.pdf")
        self.dir = TEMP / f"{os.getpid()}_{uuid.uuid4().hex[:8]}"
        self.dir.mkdir(parents=True)
        self.password = password or ""
        self.doc = None
        self.revision = 0               # 문서가 바뀔 때마다 늘어나는 번호
        self._base, self._stamps = 0, {}
        self.embedded, self.swap = fonts.EmbeddedFonts(), {}       # swap: 없는 글꼴 대신 사용자가 고른 글꼴
        self._hold()
        first = self.dir / "0.pdf"
        try:
            if data is not None:
                first.write_bytes(data)
            elif path and path.lower().endswith(IMAGE_EXT):
                from .convert import images_to_pdf
                images_to_pdf([path], str(first))
                self.name, self.path = Path(path).stem + ".pdf", None
            elif path:
                shutil.copyfile(path, first)
            else:
                d = pymupdf.open()
                d.new_page(width=595.28, height=841.89)
                d.save(str(first))
            self._open(first)
        except BaseException:
            self.close()
            raise
        self.states = [State(str(first), "원본" if path else "새 문서", self.password)]
        self.index = 0
        self.saved = 0 if self.path else -1

    # ── 자동 저장과 복구 ──
    def _hold(self):
        """작업 폴더를 쓰는 중임을 표시한다. 프로그램이 갑자기 꺼지면 표시가 풀려, 다음에 켤 때 되살릴 수 있다."""
        _mine.add(self.dir)
        self._lock = open(self.dir / "lock", "w")
        self._lock.write(str(os.getpid()))
        self._lock.flush()
        self._turn, self._seq, self._wrote, self._draft = threading.Lock(), 0, 0, False

    def _note(self, fresh=None):
        """이력을 journal.json에 적는다. 화면이 멈추지 않게 뒤에서 쓰고, 새로 만든 파일 fresh가 디스크에 닿은 뒤에 적는다."""
        self._seq += 1
        j = {"path": self.path, "name": self.name, "index": self.index, "saved": self.saved, "locked": bool(self.password),
             "states": [[os.path.basename(st.file), st.label, st.time, st.page] for st in self.states]}
        threading.Thread(target=self._write_note, args=(self._seq, json.dumps(j, ensure_ascii=False), fresh), daemon=True).start()

    def _write_note(self, seq, text, fresh):
        if fresh:
            try:                                # 디스크에 확실히 쓴다. 백신이 새 파일을 검사하는 시간도 여기서 미리 치른다
                with open(fresh, "r+b") as f:
                    f.read(1)
                    os.fsync(f.fileno())
            except OSError:
                pass
        with self._turn:
            if self._lock and seq > self._wrote:
                self._wrote = seq
                _put(self.dir / "journal.json", text)

    def keep_draft(self, page, before, now):
        """아직 마치지 않은 글상자를 적어 둔다. now가 None이면 지운다."""
        if now is None:
            if self._draft:
                self._draft = False
                _rm(self.dir / "draft.json")
            return
        self._draft = True
        if not (self.dir / "journal.json").exists():
            self._note()
        text = json.dumps({"page": page, "before": before, "now": now}, ensure_ascii=False)
        _put(self.dir / "draft.json", text)

    @classmethod
    def recover(cls, folder, password=""):
        """작업 폴더에 남은 이력으로 문서를 되살린다."""
        j = json.loads((folder / "journal.json").read_text("utf-8"))
        s = cls.__new__(cls)
        s.path, s.name, s.dir, s.password, s.doc = j["path"], j["name"], folder, password or "", None
        s.revision, s._base, s._stamps = 0, 0, {}
        s.embedded, s.swap = fonts.EmbeddedFonts(), {}
        s.states, s.index, s.saved = [], j["index"], j["saved"]
        for k, (f, label, t, page) in enumerate(j["states"]):
            f = folder / f
            if not f.is_file():                 # 빠진 상태가 있으면 그 앞뒤로 번호를 맞춘다
                s.index -= k <= j["index"]
                s.saved = -1 if k == j["saved"] else s.saved - (k < j["saved"])
                continue
            st = State(str(f), label, s.password, page)
            st.time = t
            s.states.append(st)
        while s.index >= 0:
            try:
                s._open(s.states[s.index].file)
                if s.doc.page_count:
                    break
            except PasswordNeeded:
                raise
            except Exception:                   # 쓰다 만 파일이면 그 앞 상태로 돌아간다
                pass
            del s.states[s.index:]
            s.index -= 1
        if s.index < 0:
            raise ValueError("되살릴 수 있는 내용이 없습니다.")
        s._hold()
        if s.path and not os.path.exists(s.path):
            s.path, s.saved = None, -1
        try:
            d = json.loads((folder / "draft.json").read_text("utf-8"))
            pg = s.doc[d["page"]]
            with textmodel.unrotated(pg):
                if d["before"]:
                    textmodel.remove_box(s.doc, pg, d["before"])
                textmodel.write_box(s.doc, pg, s.chooser.complete(d["now"]), s.pool)
            s.commit("쓰던 글 복구", d["page"])
        except (OSError, ValueError):
            pass
        except Exception:
            s.revert()
        _rm(folder / "draft.json")
        s._note()
        return s

    # ── 바뀐 쪽 추적 ──
    def touch(self, pages=None):
        """pages만 바뀌었음을 적어 둔다(None이면 전부). 바뀌지 않은 쪽은 화면을 다시 그리지 않는다."""
        self.revision += 1
        if pages is None:
            self._base = self.revision
            self._stamps.clear()
        else:
            self._stamps.update(dict.fromkeys(pages, self.revision))

    def stamp(self, page):
        """이 쪽이 마지막으로 바뀐 때의 번호."""
        return self._stamps.get(page, self._base)

    # ── 열기·이력 ──
    def _open(self, file, pages=None):
        doc = pymupdf.open(str(file))
        if not doc.is_pdf:
            doc.close()
            raise ValueError("PDF 문서가 아닙니다.")
        if not doc.needs_pass and not doc.page_count:
            doc.close()
            raise ValueError("파일이 손상되어 페이지를 읽을 수 없습니다.")
        if doc.needs_pass or doc.is_encrypted or doc.metadata.get("encryption"):
            level = doc.authenticate(self.password)
            if not level and doc.needs_pass:
                doc.close()
                raise PasswordNeeded()
            self.level = level
        else:
            self.level = 4
        if self.doc:
            self.doc.close()
        self.doc = doc
        self.pool = FontPool(doc)
        self.embedded.reopen()
        self.chooser = textmodel.FontChooser(doc, self.embedded, self.swap)
        self.touch(pages)

    def commit(self, label, page=None):
        """현재 문서 상태를 이력에 남긴다. 한 쪽만 고쳤으면 page에 그 쪽을 준다."""
        for st in self.states[self.index + 1:]:
            _rm(st.file)
        if self.saved > self.index:
            self.saved = -1
        del self.states[self.index + 1:]
        file = str(self.dir / f"{uuid.uuid4().hex[:10]}.pdf")
        _write(self.doc, file)
        self.states.append(State(file, label, self.password, page))
        self.index += 1
        self.touch(None if page is None else (page,))
        used = sum(s.size for s in self.states)
        room = MAX_BYTES if used <= MAX_BYTES else max(MAX_BYTES, min(6_000_000_000, (shutil.disk_usage(self.dir).free + used) // 10))
        while len(self.states) > 3 and (len(self.states) > MAX_STATES or sum(s.size for s in self.states) > room):
            old = self.states.pop(1)            # 원본(0번)은 항상 남긴다
            _rm(old.file)
            if self.states[1].page != old.page:
                self.states[1].page = None
            self.index -= 1
            if self.saved == 1:
                self.saved = -1
            elif self.saved > 1:
                self.saved -= 1
        self._note(file)

    def commit_file(self, file, label):
        """다른 과정에서 만들어진 PDF 파일을 새 상태로 받아들인다."""
        self._open(file)
        self.commit(label)
        _rm(file)

    def goto(self, i):
        if 0 <= i < len(self.states):
            a, b = sorted((i, self.index))
            pages = {st.page for st in self.states[a + 1:b + 1]}
            self.password = self.states[i].password
            self._open(self.states[i].file, None if None in pages else pages)
            self.index = i
            self._note()

    def revert(self, page=None):
        """기록하지 않은 변경을 버리고 마지막 상태로 되돌린다."""
        self._open(self.states[self.index].file, None if page is None else (page,))

    @property
    def can_undo(self):
        return self.index > 0

    @property
    def can_redo(self):
        return self.index < len(self.states) - 1

    @property
    def dirty(self):
        return self.saved != self.index

    @property
    def state_file(self):
        return self.states[self.index].file

    # ── 권한 ──
    @property
    def full_access(self):
        return self.level >= 4

    def allowed(self, what):
        return self.full_access or bool(self.doc.permissions & PERMS[what])

    def unlock(self, password):
        """권한 암호로 모든 제한을 푼다."""
        level = self.doc.authenticate(password)
        if level >= 4:
            self.level = level
            self.password = self.states[self.index].password = password
            return True
        self.doc.authenticate(self.password)
        return False

    @property
    def encrypted(self):
        return bool(self.doc.metadata.get("encryption"))

    def set_security(self, user="", owner="", perms=None):
        """암호·권한을 바꾼 상태를 이력에 추가한다. 둘 다 비우면 보호를 모두 푼다."""
        file = str(self.dir / f"{uuid.uuid4().hex[:10]}.tmp")
        if user or owner:
            bits = pymupdf.PDF_PERM_ACCESSIBILITY
            for k, bit in PERMS.items():
                if (perms or {}).get(k, True):
                    bits |= bit
            args = {"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": user, "owner_pw": owner or user, "permissions": bits}
        else:
            args = {"encryption": pymupdf.PDF_ENCRYPT_NONE}
        self.write_copy(file, garbage=0, **args)
        self.password = owner or user
        self.commit_file(file, "암호·권한 설정" if user or owner else "암호·제한 해제")

    # ── 저장 ──
    def write_copy(self, target, **extra):
        d = pymupdf.open(self.state_file)
        try:
            if d.is_encrypted or d.metadata.get("encryption"):
                d.authenticate(self.password)
            many = d.xref_length() > 2500       # 똑같은 개체 합치기(3)는 개체 수의 제곱으로 느려져 큰 문서에서는 화면이 멈춘다
            args = {"garbage": 2 if many else 3, "deflate": True, "use_objstms": 1, "encryption": pymupdf.PDF_ENCRYPT_KEEP, **extra}
            _write(d, target, **args)
        finally:
            d.close()

    def save(self, target=None):
        target = str(target or self.path)
        tmp = f"{target}.{uuid.uuid4().hex[:6]}.tmp"
        try:
            self.write_copy(tmp)
            os.replace(tmp, target)
        finally:
            _rm(tmp)
        self.path, self.name = str(Path(target).resolve()), Path(target).name
        self.saved = self.index
        self._note()

    def close(self):
        if self.doc:
            self.doc.close()
            self.doc = None
        self.embedded.close()
        with self._turn:
            self._lock.close()
            self._lock = None
        shutil.rmtree(self.dir, ignore_errors=True)
        _mine.discard(self.dir)


def _write(doc, file, **args):
    """저장한다. 원본에 깨진 객체가 있어 실패하면 그 부분만 걸러 내고 다시 저장한다."""
    args.setdefault("encryption", pymupdf.PDF_ENCRYPT_KEEP)
    try:
        doc.save(file, **args)
    except OSError:
        raise
    except Exception:
        _rm(file)
        doc.save(file, garbage=args.get("garbage") or 1, encryption=args["encryption"])


def _put(file, text):
    """쓰다가 꺼져도 예전 내용이 남도록 새로 쓴 뒤 바꿔 넣는다."""
    t = str(file) + ".new"
    try:
        with open(t, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(t, file)
    except OSError:
        pass


def _rm(p):
    try:
        os.remove(p)
    except OSError:
        pass
