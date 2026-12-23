"""별도 프로세스 작업 실행과 진행 표시."""
import json
import os
import sys
import uuid

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer
from PySide6.QtWidgets import QProgressBar

from core.paths import ROOT, TEMP

from .widgets import Sheet, label, tell


def program():
    if getattr(sys, "frozen", False):
        return sys.executable, []
    return sys.executable, [str(ROOT / "main.py")]


class JobDialog(Sheet):
    def __init__(self, parent, title, job, env):
        super().__init__(parent, title, ok="취소", cancel=None)
        self.setWindowTitle(title)
        self.ok.setObjectName("")
        self.text = label("준비 중…", "body")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 0)
        self.body.addWidget(self.text)
        self.body.addWidget(self.bar)
        self.result = self.error = None
        TEMP.mkdir(parents=True, exist_ok=True)
        self.file = str(TEMP / f"job_{uuid.uuid4().hex[:8]}.json")
        with open(self.file, "w", encoding="utf-8") as f:
            json.dump(job, f, ensure_ascii=False)
        self.pos = 0
        self.proc = QProcess(self)
        e = QProcessEnvironment.systemEnvironment()
        for k, v in env.items():
            e.insert(k, v)
        self.proc.setProcessEnvironment(e)
        exe, args = program()
        self.proc.start(exe, [*args, "--worker", self.file])
        self.timer = QTimer(self, interval=120)
        self.timer.timeout.connect(self._poll)
        self.timer.start()

    def _poll(self):
        over = self.proc.state() == QProcess.NotRunning
        try:
            with open(self.file + ".out", "rb") as f:       # 바이트로 읽어야 읽은 위치가 어긋나지 않는다
                f.seek(self.pos)
                data = f.read()
                cut = data.rfind(b"\n") + 1
                self.pos += cut
        except OSError:
            data, cut = b"", 0
        for ln in data[:cut].split(b"\n")[:-1]:
            m = json.loads(ln)
            if "p" in m:
                i, n = m["p"]
                self.bar.setRange(0, n)
                self.bar.setValue(i)
                self.text.setText(f"{i} / {n} 처리 중…")
            elif "done" in m:
                self.result = m["done"]
                return self._end(True)
            elif "error" in m:
                self.error = m["error"]
                return self._end(False)
        if over and not cut:
            self.error = "작업 프로세스가 예기치 않게 종료되었습니다."
            self._end(False)

    def _end(self, ok):
        self.timer.stop()
        self.proc.waitForFinished(3000)
        for f in (self.file, self.file + ".out"):
            try:
                os.remove(f)
            except OSError:
                pass
        self.done(1 if ok else 0)

    def _try(self):
        self.reject()

    def reject(self):
        self.timer.stop()
        if self.proc.state() != QProcess.NotRunning:
            self.proc.kill()
        self.error = None
        self._end(False)


def run(parent, title, job, **env):
    """작업을 실행하고 결과를 돌려준다. 취소하거나 실패하면 None."""
    d = JobDialog(parent, title, job, {k: v for k, v in env.items() if v})
    if d.exec():
        return d.result
    if d.error:
        tell(parent, "작업을 마치지 못했습니다", d.error)
    return None



