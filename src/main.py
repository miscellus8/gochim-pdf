"""고침 PDF 시작점."""
import os
import sys
import threading


def _worker():
    if len(sys.argv) > 2 and sys.argv[1] == "--worker":
        from core.worker import main
        main(sys.argv[2])
        return True
    return False


def _swap():
    """업데이트: 새로 받은 exe가 예전 프로그램 폴더를 바꿔 넣는다."""
    if len(sys.argv) > 3 and sys.argv[1] == "--swap":
        from core.update import swap
        swap(sys.argv[2], int(sys.argv[3]), sys.argv[4:])
        return True
    return False


def _crash_log(kind, err, tb):
    import traceback

    from core.paths import data_file
    text = "".join(traceback.format_exception(kind, err, tb))
    with open(data_file("error.log"), "a", encoding="utf-8") as f:
        f.write(text + "\n")
    if sys.stderr:
        sys.stderr.write(text)


def main():
    from PySide6.QtCore import QTimer
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication
    files = [os.path.abspath(a) for a in sys.argv[1:] if not a.startswith("-")]
    name = "GochimPDF_" + (os.environ.get("USERNAME") or os.environ.get("USER") or "user")
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(150):              # 이미 실행 중이면 그 창에서 연다
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)
        sock.write(("\n".join(files) or "-").encode("utf-8"))
        sock.waitForBytesWritten(1000)
        return 0
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GochimPDF.App")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("고침 PDF")
    sys.excepthook = _crash_log

    from core import assoc, update
    from core.paths import VERSION, settings
    from ui import theme
    from ui.mainwindow import MainWindow
    from ui.widgets import SoftTips, tell
    theme.load_fonts()
    theme.korean(app)
    theme.apply(app, settings.get("theme", "auto"))
    win = MainWindow()
    app.styleHints().colorSchemeChanged.connect(lambda _: win.set_theme("auto") if settings.get("theme", "auto") == "auto" else None)
    win.show()
    SoftTips(app)                               # 창을 만든 뒤에 달아야 시작이 빠르다

    server = QLocalServer()
    QLocalServer.removeServer(name)
    server.listen(name)

    def incoming():
        c = server.nextPendingConnection()
        c.waitForReadyRead(1000)
        got = bytes(c.readAll().data()).decode("utf-8", "ignore")
        win.setWindowState(win.windowState() & ~win.windowState().WindowMinimized)
        win.show()
        win.raise_()
        win.activateWindow()
        for f in got.split("\n"):
            if f and f != "-":
                win.open_file(f)
    server.newConnection.connect(incoming)
    if assoc.available():
        assoc.forget_old()
        if settings.get("assoc", True) and not assoc.registered():
            assoc.register()                    # 처음 실행했거나 프로그램 폴더를 옮긴 경우
    for f in files:
        win.open_file(f)
    if "--updated" in sys.argv:
        win.say(f"{VERSION} 버전으로 업데이트했습니다.")
    elif "--update-failed" in sys.argv:
        QTimer.singleShot(300, lambda: tell(win, "업데이트하지 못했습니다", "다른 프로그램이 파일을 쓰고 있어 예전 버전으로 되돌렸습니다. 잠시 뒤 다시 시도해 주세요."))
    threading.Thread(target=update.tidy, daemon=True).start()
    QTimer.singleShot(700, win.greet)
    return app.exec()


if __name__ == "__main__":
    if not _worker() and not _swap():
        sys.exit(main())
