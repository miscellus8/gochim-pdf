"""프로그램 정보: 버전과 업데이트 확인, 라이선스 요약과 전문, 오픈소스 고지."""
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from core.paths import APP_NAME, ASSETS, REPO, VERSION

from . import theme
from .updater import Checker, offer
from .widgets import Sheet, label, row, rule

SUMMARY = ("누구나 자유롭게 쓰고, 고치고, 다른 사람에게 나눠 줄 수 있습니다.",
           "나눠 주거나, 고친 프로그램을 네트워크로 쓰게 할 때는 소스 코드를 같은 라이선스로 함께 제공해야 합니다.",
           "저작권 표시와 라이선스 글을 지우면 안 됩니다.",
           "보증 없이 있는 그대로 제공하며, 사용해서 생긴 손해를 제작자가 책임지지 않습니다.")
# (이름, 라이선스, 저작권자, 전문 파일)
NOTICES = (("PyMuPDF · MuPDF", "AGPL-3.0", "Artifex Software, Inc.", "AGPL-3.0"), ("Qt · PySide6", "LGPL-3.0", "The Qt Company Ltd.", "LGPL-3.0"),
           ("PP-OCR 글자 인식 모델", "Apache-2.0", "PaddlePaddle Authors", "Apache-2.0"), ("ONNX Runtime", "MIT", "Microsoft Corporation", "ONNX Runtime"),
           ("Pretendard 글꼴", "OFL-1.1", "Kil Hyung-jin", "Pretendard"), ("Python", "PSF-2.0", "Python Software Foundation", "Python"),
           ("NumPy", "BSD-3-Clause", "NumPy Developers", "NumPy"), ("Pillow", "MIT-CMU", "Jeffrey A. Clark 외", "Pillow"), ("lxml", "BSD-3-Clause", "Infoseek, lxml 개발자", "lxml"),
           ("fontTools", "MIT", "Just van Rossum 외", "fontTools"), ("python-docx · python-pptx", "MIT", "Steve Canny", "python-docx-pptx"), ("openpyxl", "MIT", "openpyxl", "openpyxl"))


class About(Sheet):
    def __init__(self, win):
        super().__init__(win, "프로그램 정보", ok="닫기", cancel=None, head=False, width=660)
        self.win, self.info, self.busy = win, None, False
        logo = label("")
        logo.setPixmap(theme.app_icon().pixmap(48, 48))
        name = QVBoxLayout()
        name.setSpacing(2)
        name.addStretch(1)
        name.addWidget(label(APP_NAME, "title"))
        name.addWidget(label(f"버전 {VERSION}", "sub"))
        name.addStretch(1)
        self.btn = QPushButton("업데이트 확인")
        self.btn.setAutoDefault(False)
        self.btn.clicked.connect(self._press)
        self.state = label("")
        self.add(logo, name, 14, self.btn, self.state, None, spacing=14)
        self.body.addWidget(rule())
        self.brief = QWidget()                  # 전문을 펼칠 자리가 모자라면 잠시 접는다
        v = QVBoxLayout(self.brief)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        v.addWidget(label("라이선스: GNU AGPL v3.0", "head"))
        t = "".join(f'<li style="margin-bottom:3px">{x}</li>' for x in SUMMARY)
        v.addWidget(label(f'<ul style="margin:0; margin-left:-22px">{t}</ul>', None, True))
        src = f"github.com/{REPO}"
        s = label(f'소스 코드: <a href="https://{src}" style="color:{theme.C["accent"]}; text-decoration:none">{src}</a>')
        s.setOpenExternalLinks(True)
        v.addWidget(s)
        v.addSpacing(4)
        v.addWidget(label("오픈소스 고지", "head"))
        v.addWidget(label("이 프로그램은 다음 오픈소스를 사용합니다. 요약은 이해를 돕기 위한 것이며, 전문이 우선합니다.", "sub", True))
        v.addWidget(label("  ·  ".join(f"{n.replace(' ', chr(160))}\u00a0({k.replace('-', chr(8209))})" for n, k, *_ in NOTICES), "sub", True))
        self.body.addWidget(self.brief)
        self.more = QPushButton("라이선스 전문 펼치기")
        self.more.setAutoDefault(False)
        self.more.setCheckable(True)
        self.more.toggled.connect(self._unfold)
        self.pick = QComboBox()
        self.pick.addItem(f"{APP_NAME} (AGPL-3.0)", (APP_NAME, "miscellus8", "AGPL-3.0"))
        for n, k, who, f in NOTICES:
            self.pick.addItem(f"{n} ({k})", (n, who, f))
        self.pick.currentIndexChanged.connect(self._load)
        self.pick.hide()
        self.body.addLayout(row(self.more, self.pick, None, spacing=10))
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setAccessibleName("라이선스 전문")
        self.text.hide()
        self.body.addWidget(self.text)
        self.checker = Checker(win)             # 확인하는 사이 창을 닫아도 되게 주 화면에 매단다
        self.checker.found.connect(self._got)

    def _tall(self):
        """지금 폭에서 줄이 바뀐 글까지 모두 보이는 높이."""
        out = self.layout()
        out.invalidate()
        out.activate()
        return out.totalHeightForWidth(self.width()) if out.hasHeightForWidth() else out.totalSizeHint().height()

    def _fit(self):
        if self.scroll:                     # 이미 화면에 꽉 찬 창은 내용만 스크롤한다
            return
        h = self._tall()
        self.setMinimumHeight(0)
        self.resize(self.width(), h)
        self.setMinimumHeight(h)

    def showEvent(self, e):
        super().showEvent(e)
        self._fit()

    # ── 전문 ──
    def _load(self):
        n, who, f = self.pick.currentData()
        self.text.setPlainText(f"{n}\nCopyright (C) {who}\n\n" + (ASSETS / "licenses" / f"{f}.txt").read_text("utf-8"))

    def _unfold(self, on):
        self.more.setText("접기" if on else "라이선스 전문 펼치기")
        if on:
            self._load()
        self.setUpdatesEnabled(False)
        self.pick.setVisible(on)
        self.text.setVisible(on)
        self.brief.setVisible(True)
        if on:
            room = self.screen().availableGeometry().height() - 60
            self.text.setFixedHeight(260)
            if self._tall() > room:                         # 작은 화면에서는 요약을 접고 전문만 보여 준다
                self.brief.hide()
                self.text.setFixedHeight(max(120, min(260, room - self._tall() + 260)))
        self._fit()
        self.setUpdatesEnabled(True)
        a, r = self.screen().availableGeometry(), self.frameGeometry()
        self.move(max(a.left(), min(r.left(), a.right() - r.width())), max(a.top(), min(r.top(), a.bottom() - r.height())))

    # ── 업데이트 ──
    def _say(self, text, color):
        self.state.setText(text)
        self.state.setStyleSheet(f"color: {theme.C[color]};")

    def _press(self):
        if self.info:                           # 새 버전을 찾은 뒤에는 같은 단추로 바로 업데이트한다
            self.accept()
            return QTimer.singleShot(0, self.win, lambda i=self.info: offer(self.win, i))
        if self.busy:                           # 단추를 끄면 초점이 다음 단추로 넘어가 테두리가 깜박이므로 누름만 무시한다
            return
        self.busy = True
        self._say("확인하는 중…", "sub")
        self.checker.start()

    def _got(self, r):
        self.busy = False
        if isinstance(r, dict):
            self.info = r
            self.btn.setText("업데이트")
            self._say("업데이트가 있습니다.", "danger")
        elif r is None:
            self._say("최신버전입니다.", "good")
        else:
            self._say("확인하지 못했습니다.", "sub")
            self.state.setToolTip("인터넷 연결을 확인해 주세요.")
