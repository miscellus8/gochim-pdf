"""Alt를 누르고 있는 동안 단추마다 단축키를 보여 준다."""
from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import QApplication, QWidget


class _Badges(QWidget):
    def __init__(self, win):
        super().__init__(win)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.tags = []
        self.hide()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(self.font())
        for r, t in self.tags:
            p.setPen(QColor(255, 255, 255, 60))
            p.setBrush(QColor("#1d1d1f"))
            p.drawRoundedRect(QRectF(r).adjusted(.5, .5, -.5, -.5), 6, 6)
            p.setPen(QColor("white"))
            p.drawText(r, Qt.AlignCenter, t)


class KeyHints(QObject):
    """targets(): [(위젯, 단축키 글)]. 짧게 눌렀다 떼면 원래대로 메뉴가 선택되고, 누르고 있으면 단축키가 나타난다."""

    def __init__(self, win, targets):
        super().__init__(win)
        self.win, self.targets = win, targets
        self.layer = _Badges(win)
        f = QFont(QApplication.font())
        f.setPixelSize(12)
        f.setWeight(QFont.DemiBold)
        self.layer.setFont(f)
        self.wait = QTimer(self, singleShot=True, interval=130)
        self.wait.timeout.connect(self._show)
        win.winId()                             # 창 손잡이를 만들어 둔다
        win.windowHandle().installEventFilter(self)

    def _show(self):
        w = self.win
        if QApplication.activePopupWidget() or QApplication.activeModalWidget():
            return
        QApplication.sendEvent(self.layer, QEvent(QEvent.ActivationChange))    # 단축키를 본 뒤에는 Alt를 떼도 메뉴가 선택되지 않게 한다
        fm, tags = QFontMetrics(self.layer.font()), []
        for b, t in self.targets():
            if not b.isVisible() or b.visibleRegion().isEmpty():
                continue
            bw = fm.horizontalAdvance(t) + 14
            c = b.mapTo(w, QPoint(b.width() // 2, 0))
            low = c.y() > w.height() * .7       # 아래쪽 막대의 단추는 위에 붙인다
            r = QRect(c.x() - bw // 2, c.y() - 15 if low else c.y() + b.height() - 13, bw, 21)
            r.moveLeft(max(3, min(r.left(), w.width() - bw - 3)))
            step = -22 if low else 22
            while any(r.adjusted(-2, 0, 2, 0).intersects(o) for o, _ in tags):     # 좁은 창에서 옆 단추와 겹치면 안쪽으로 옮긴다
                r.translate(0, step)
            tags.append((r, t))
        self.layer.tags = tags
        self.layer.setGeometry(w.rect())
        self.layer.show()
        self.layer.raise_()

    def hide(self):
        self.wait.stop()
        self.layer.hide()

    def eventFilter(self, o, e):
        t = e.type()
        if t == QEvent.KeyPress and e.key() == Qt.Key_Alt:
            if not e.isAutoRepeat() and not self.layer.isVisible() and not e.modifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
                self.wait.start()
        elif t in (QEvent.KeyPress, QEvent.MouseButtonPress, QEvent.Wheel, QEvent.FocusOut) or t == QEvent.KeyRelease and e.key() == Qt.Key_Alt and not e.isAutoRepeat():
            self.hide()
        return False
