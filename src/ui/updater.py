"""새 버전 알림과 내려받기 창."""
import threading

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QProgressBar

from core import update
from core.paths import VERSION

from .dialogs import size_text
from .widgets import Sheet, choose, label, tell


class Checker(QObject):
    """화면이 멈추지 않게 뒤에서 릴리즈를 확인한다."""
    found = Signal(object)              # 새 버전 정보, 없으면 None, 확인하지 못했으면 오류

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            r = update.latest()
        except Exception as e:          # 인터넷이 끊겼거나 응답이 이상한 경우
            r = e
        try:
            self.found.emit(r)
        except RuntimeError:            # 그 사이 프로그램이 닫힘
            pass


class Fetch(Sheet):
    """내려받아 푸는 동안 보여 주는 창."""
    step = Signal(object, object)
    over = Signal(object)

    def __init__(self, parent, info, root):
        super().__init__(parent, f"{info['version']} 버전을 내려받는 중", ok="취소", cancel=None)
        self.ok.setObjectName("")
        self.text = label("준비 중…", "body")
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 0)
        self.body.addWidget(self.text)
        self.body.addWidget(self.bar)
        self.new = self.error = None
        self.stop = False
        self.step.connect(self._step)
        self.over.connect(self._over)
        self.thread_ = threading.Thread(target=self._run, args=(info, root), daemon=True)
        QTimer.singleShot(0, self.thread_.start)

    def _run(self, info, root):
        try:
            r = update.fetch(info, root, lambda a, b: self.step.emit(a, b), lambda: self.stop)
        except Exception as e:
            r = e
        self.over.emit(r)

    def _step(self, a, b):
        if not b:
            self.bar.setRange(0, 0)
            self.text.setText("압축을 푸는 중…")
            self.ok.setEnabled(False)
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(a * 1000 / b))
            self.text.setText(f"{size_text(a)} / {size_text(b)}")

    def _over(self, r):
        self.error, self.new = (r, None) if isinstance(r, Exception) else (None, r)
        self.done(1 if self.new else 0)

    def _try(self):
        self.reject()

    def reject(self):
        self.stop = True                # 실제로 멈추면 _over가 창을 닫는다
        self.ok.setEnabled(False)
        self.text.setText("취소하는 중…")


def offer(win, info):
    """업데이트할지 묻고, '예'면 내려받아 교체한 뒤 프로그램을 다시 연다."""
    notes = "\n".join(info["notes"].splitlines()[:12])[:600]
    c = choose(win, "업데이트 하시겠습니까?", f"새 버전 {info['version']}이 나왔습니다. 지금 버전은 {VERSION}입니다.\n'예'를 누르면 내려받아 바꾼 뒤 프로그램을 다시 엽니다.",
               [("아니요", 0, ""), ("예", 1, "primary")], detail=notes)
    if c != 1:
        return
    root = update.home()
    if not root or not update.writable(root):
        tell(win, "자동으로 업데이트할 수 없습니다", "프로그램 폴더에 쓸 수 없는 위치입니다. 확인을 누르면 내려받기 페이지를 엽니다.")
        return QDesktopServices.openUrl(QUrl(info["page"]))
    d = Fetch(win, info, root)
    d.exec()
    if d.error:
        return tell(win, "업데이트하지 못했습니다", str(d.error) if isinstance(d.error, update.UpdateError) else "인터넷 연결을 확인한 뒤 다시 시도해 주세요.",
                    "" if isinstance(d.error, update.UpdateError) else str(d.error))
    if not d.new:
        return
    files = [v.s.path for v in win.views if v.s.path]
    if not win.close():                 # 저장할지 물었을 때 취소했다
        return win.say("업데이트를 미뤘습니다. 다음에 켤 때 다시 물어봅니다.")
    update.launch_swap(d.new, root, files)
    QApplication.quit()
