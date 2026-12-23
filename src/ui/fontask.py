"""PDF의 글꼴을 읽을 수 없을 때, 비슷한 글꼴로 몰래 바꾸지 않고 사용자에게 알리고 직접 고르게 한다."""
import time

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox

from core import fonts
from core.paths import settings

from .options import FontBox
from .widgets import Sheet, label

MUTE = 5 * 60


def muted():
    """경고를 띄울지: show(항상 표시), 5min(5분간 무시), never(항상 무시)."""
    v = settings.get("font_warn", 0)            # -1이면 항상 무시, 아니면 무시가 끝나는 시각
    return "never" if v == -1 else "5min" if 0 < v - time.time() <= MUTE else "show"


def mute(how):
    settings.set("font_warn", {"never": -1, "5min": time.time() + MUTE}.get(how, 0))


def _default(chars=()):
    """대체 글꼴의 기본값인 굴림. 이 PC에 없거나, chars를 쓸 수 없으면 쓸 수 있는 글꼴."""
    have = [f for f in ("Gulim", "굴림", "Malgun Gothic", "맑은 고딕", "Noto Sans CJK KR") if f in fonts.index.families]
    return fonts.index.one(next((f for f in have if all(fonts.index.draws(f, c) for c in chars)), have[0] if have else fonts.index.similar("")))


def _quiet(chars):
    """경고 없이 쓸 글꼴: 마지막에 고른 대체 글꼴, 그 글꼴에도 없는 글자면 그릴 수 있는 글꼴."""
    f = settings.get("font_swap", "")
    return f if f in fonts.index.families and all(fonts.index.draws(f, c) for c in chars) else _default(chars)


class FontAsk(Sheet):
    def __init__(self, parent, name, chars):
        super().__init__(parent, "글꼴에 없는 글자입니다" if chars else "이 PC에 없는 글꼴입니다",
                         f"'{name or '이름 없는 글꼴'}' 글꼴은 이 PC에 설치되어 있지 않습니다.\n글꼴을 설치한 뒤 문서를 다시 열거나, 대신 쓸 글꼴을 골라 주세요.",
                         ok="이 글꼴로 넣기" if chars else "이 글꼴로 편집", cancel="입력 취소" if chars else "편집 취소")
        self.sample = label("".join(sorted(chars))[:40] if chars else "가나다 ABC 123", "detail")
        self.sample.setAlignment(Qt.AlignCenter)
        self.sample.setFixedHeight(88)
        self.chars = chars or ()
        self.box = FontBox()
        self.box.picked.connect(self._pick)
        self.body.addWidget(self.sample)
        self.field("대체 글꼴", self.box)
        self.five, self.never = QCheckBox("5분간 이 경고 무시하기"), QCheckBox("항상 이 경고 무시하기")
        for a, b in ((self.five, self.never), (self.never, self.five)):     # 둘 중 하나만 켜진다
            a.toggled.connect(lambda on, b=b: on and b.setChecked(False))
            self.body.addWidget(a)
        f = _default()
        self.box.show_font(f)
        self._pick(f)

    def _pick(self, f):
        self.family = f
        self.sample.setStyleSheet(f'font-family: "{f}"; font-size: 24px;')
        no = "".join(c for c in sorted(self.chars) if not fonts.index.draws(f, c))
        self.fail(f"이 글꼴에도 없는 글자가 있습니다: {no[:20]}" if no else "")

    def accept(self):
        settings.set("font_swap", self.family)
        if self.five.isChecked() or self.never.isChecked():
            mute("5min" if self.five.isChecked() else "never")
        super().accept()


def settle(parent, swap, need):
    """need: {글꼴 이름: 쓸 수 없는 글자(없으면 글꼴 자체를 못 읽음)}. 모두 정하면 True, 취소하면 False."""
    for name, chars in need.items():
        if name in swap:
            continue
        if muted() != "show":
            swap[name] = _quiet(chars or ())
            continue
        d = FontAsk(parent, name, chars)
        if not d.exec():
            return False
        swap[name] = d.family
    return True


def gather(chooser, boxes=()):
    """글상자들을 고치기 전에 정해야 할 글꼴 {이름: 글자들 또는 None}. 모아 둔 것은 비운다."""
    need = {n: set(c) for n, c in chooser.asked.items()}
    need.update({n: None for b in boxes for n in b.get("lost", ()) if n not in chooser.swap})
    chooser.asked.clear()
    return need
